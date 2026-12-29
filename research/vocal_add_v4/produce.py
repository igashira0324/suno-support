"""歌と伴奏を、売り物の曲に近い仕上がりで混ぜる。利用者の手元の Suno の 2 曲と比べて足りなかった 4 つを足す (CPU、1 曲 15 秒ほど)。band_join.py が使う。

  1. 歌い終わりの響き (いまの版は、止まって 0.35 秒後に −36 dB。Suno の曲は −11〜−24 dB)
  2. 歌の左右の広がり (いまの版は −14 dB、Suno の曲は −8 dB)
  3. 高い音の明るさ (5〜16 kHz が 4〜8 dB 足りない)
  4. 歌を大きくしすぎない (いまの版は伴奏より +3.6 dB、Suno の曲は −1〜+1 dB)。そのかわり、歌の帯だけ伴奏を下げ、圧縮で小声を持ち上げる

    server/venv produce.py <曲> <混ぜた版 (song_v6 など)> --out prod_1 [--lead-cut 5] [--level 1.0] …      元の伴奏のまま、仕上げだけをやり直して聴き比べるとき
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3"
sys.path[:0] = [str(HERE), str(V3), str(HERE.parents[1] / "server")]
SR = 48000
# 手元の Suno の 2 曲の、曲全体の音の配分 (dB、合計を 0 とする) の平均。オクターブごと 40 Hz〜16 kHz
AIM = np.array([-10.6, -9.7, -9.1, -7.5, -6.5, -9.1, -10.3, -15.2, -19.7])
BACK = np.array([-8.1, -6.9, -8.0, -7.8, -8.9, -11.1, -12.3, -15.4, -18.4])                 # 伴奏だけ (歌を抜いたあと) の配分の平均
WIDTH = -1.5                                                                              # 伴奏の、左右の広がり ÷ まん中 (dB)
CENTER = np.array([57, 113, 226, 452, 894, 1768, 3536, 7071, 12649.0])


def loud(x: np.ndarray, floor: float = 0.05) -> float:
    top = np.abs(x).max(0)
    return float(np.sqrt((x[:, top > floor * max(1e-9, top.max())] ** 2).mean()))


def room(seconds: float, bright: float, seed: int) -> np.ndarray:
    """なめらかに消える響きの型 (左右で別の音)。高い音ほど早く消える。seconds = 60 dB 下がるまで、bright = 8 kHz での長さの割合。"""
    from scipy.signal import butter, sosfilt
    rng, n = np.random.default_rng(seed), int(seconds * 1.1 * SR)
    t, out = np.arange(n) / SR, np.zeros((2, n), np.float64)
    edges = [180, 500, 1200, 2600, 5000, 9500]
    for k, (lo, hi) in enumerate(zip(edges, edges[1:])):
        sos = butter(2, [lo, hi], "band", fs=SR, output="sos")
        length = seconds * (1 - (1 - bright) * k / (len(edges) - 2))
        body = np.exp(-6.91 * t / length) * (1 - np.exp(-t / 0.012))                     # 立ち上がりを 12 ms ならして、はじける音を避ける
        for ch in (0, 1):
            out[ch] += sosfilt(sos, rng.standard_normal(n)) * body * (1.0, 1.0, 0.9, 0.7, 0.45)[k]
    return (out / np.sqrt((out ** 2).sum(1).mean())).astype(np.float32)


def wet_of(x: np.ndarray, seconds: float, bright: float, late: float, seed: int) -> np.ndarray:
    """x の響きだけ (大きさは決めていない)。足し算が成り立つので、パートごとに作って足しても、まとめて作っても同じ。"""
    from scipy.signal import fftconvolve
    ir, n = room(seconds, bright, seed), x.shape[1]
    wet = np.stack([fftconvolve(x.mean(0), ir[ch])[:n] for ch in (0, 1)])
    return np.pad(wet, ((0, 0), (int(late * SR), 0)))[:, :n]


def reverb(x: np.ndarray, seconds: float, bright: float, late: float, amount: float, seed: int = 3) -> np.ndarray:
    """amount = 元の声に対する響きの大きさ (倍率)。"""
    wet = wet_of(x, seconds, bright, late, seed)
    return (wet * amount * loud(x) / max(1e-9, loud(wet))).astype(np.float32)


def detuned(x: np.ndarray, cents: float, late: float, span: float = 0.012, blend: float = 0.08) -> np.ndarray:
    """ほんの少しだけ高さを変えた写し。遅れを少しずつ動かし、span 秒ぶん動いたら、blend 秒かけて元の遅れに戻す (0.3 秒で終わる)。"""
    n, slide = len(x), 2 ** (cents / 1200) - 1                                            # 1 秒あたりに動かす遅れ (秒)
    period = int(span / abs(slide) * SR)
    fade, out, at = int(blend * SR), np.zeros(n, np.float32), np.arange(n)
    for start in range(0, n, period):
        k = at[start:min(n, start + period + fade)]
        moved = late + (span - (k - start) / SR * slide if slide > 0 else -(k - start) / SR * slide)
        spot = k - moved * SR                                                              # x を、なめらかな線とみて読む (np.interp と同じ値で、何倍も速い)
        i = np.floor(spot).astype(np.int64)
        r = spot - i
        y = np.where(spot < 0, 0.0, x[np.clip(i, 0, n - 1)] * (1 - r) + x[np.clip(i + 1, 0, n - 1)] * r).astype(np.float32)
        w = np.ones(len(k), np.float32)
        if start:
            w[:fade] = np.linspace(0, 1, fade)[:len(w)]
        if len(k) > period:
            w[period:] = np.linspace(1, 0, fade)[:len(k) - period]
        out[k] += y * w
    return out


def widen(x: np.ndarray, db: float) -> np.ndarray:
    """左右に、ほんの少し高さと時刻をずらした写しを置く (録音で歌を太くする定番の手)。真ん中の声はそのまま。"""
    mono = x.mean(0)
    left, right = detuned(mono, -8, 0.013), detuned(mono, 8, 0.019)
    side = (left - right) / 2                                                            # 広がりの成分だけを足すので、モノラルで聞いても声が濁らない
    return np.stack([side, -side]).astype(np.float32) * np.float32(10 ** (db / 20) * loud(x) / max(1e-9, loud(np.stack([side, side]))))


def bands(x: np.ndarray) -> np.ndarray:
    size, hop = 4096, 4800
    at = np.arange(0, x.shape[1] - size, hop)
    f, w = np.fft.rfftfreq(size, 1 / SR), np.hanning(size).astype(np.float32)
    P = np.zeros(size // 2 + 1)
    for ch in x:
        P += (np.abs(np.fft.rfft(ch[at[:, None] + np.arange(size)] * w, axis=1)) ** 2).mean(0)
    got = np.array([P[(f >= c / 2 ** .5) & (f < c * 2 ** .5)].sum() for c in CENTER])
    return 10 * np.log10(got / got.sum())


def tilt(x: np.ndarray, aim: np.ndarray, share: float, most: float) -> tuple:
    """曲全体の音の配分を、aim に share だけ近づける (各帯 ±most dB まで、なだらかに)。"""
    from scipy.signal import fftconvolve, firwin2
    gap = np.clip((aim - bands(x)) * share, -most, most)
    gap = np.convolve(np.pad(gap, 1, "edge"), [0.25, 0.5, 0.25], "valid")
    f = np.r_[0, CENTER, SR / 2]
    g = 10 ** (np.r_[gap[0], gap, gap[-1]] / 20)
    grid = np.geomspace(20, SR / 2, 200)
    grid[-1] = SR / 2
    fir = firwin2(4097, np.r_[0, grid], np.r_[g[0], np.interp(np.log2(grid), np.log2(np.maximum(f, 10)), g)], fs=SR)
    return np.stack([fftconvolve(ch, fir, "same") for ch in x]).astype(np.float32), [round(float(v), 1) for v in gap]


def shape(backing: np.ndarray, most: float, spread: float) -> tuple:
    """伴奏だけの音の配分を、Suno の曲の伴奏に近づけ (±most dB まで)、狭ければ左右の広がりを足す (spread dB まで。200 Hz より上だけ)。"""
    from pedalboard import HighpassFilter, Pedalboard
    out, gap = tilt(backing, BACK, 0.75, most)
    mid, side = (out[0] + out[1]) / 2, (out[0] - out[1]) / 2
    now = 10 * np.log10((side ** 2).mean() / (mid ** 2).mean())
    lift = float(np.clip(WIDTH - now, 0, spread))
    side = side + Pedalboard([HighpassFilter(200)])(side[None], SR)[0] * np.float32(10 ** (lift / 20) - 1)
    out = np.stack([mid + side, mid - side]).astype(np.float32)
    return out * np.float32(np.sqrt((backing ** 2).mean() / (out ** 2).mean())), {"tone": gap, "wider": round(lift, 1)}


def glue(x: np.ndarray, most: float = 2.5) -> tuple:
    """曲全体を、ゆっくり 1〜2 dB だけまとめる。"""
    from vocal_chain import envelope, squeeze
    e = envelope(x, 0.03, 0.2)
    y, cut = squeeze(x, x, float(np.percentile(e, 60)), 1.6, 0.03, 0.2, most=most)
    return y, round(float(np.percentile(cut, 95)), 1)


def produce(lead: np.ndarray, others: np.ndarray, backing: np.ndarray, tempo: float, level: float = 1.0, density: float = 0.7, plate: float = 0.22, hall: float = 0.16,
            echo: float = 0.12, wide: float = -13.0, room_db: float = 3.0, tone: float = 4.0, spread: float = 1.5, share: float = 0.6, lufs: float = -14.0, bright: float = 4.0) -> tuple:
    """lead = 主役 (響きなし)、others = コーラス (主役と同じ大きさの基準で混ぜたもの)、backing = 伴奏。返すのは (混ぜた曲, [歌, 伴奏], 記録)。"""
    from mix_utils import place_voice
    from mixdown import finish, make_room
    from vocal_chain import chain
    note, before = {}, loud(lead)
    lead, back, note["chain"] = chain(lead, tempo, density=density, echo=echo, bright=bright)
    backing, note["backing"] = shape(backing, tone, spread)
    placed, _ = place_voice(lead, backing, SR, level)
    gain = np.float32(loud(placed) / before)
    back = back * np.float32(loud(placed) / max(1e-9, loud(lead)))
    crowd = others * gain
    long = float(np.clip(240 / tempo * 1.1, 1.3, 2.4))                                    # 響きの長さは、曲の 1 小節に合わせる
    wet = reverb(placed + 0.8 * crowd, long * 0.7, 0.55, 0.022, plate, 3) + reverb(placed + 1.2 * crowd, long * 1.25, 0.4, 0.045, hall, 7)
    voices = placed + crowd + back + wet + (widen(placed, wide) if wide > -40 else 0)
    bed = make_room(backing, voices, room_db) if room_db > 0 else backing
    mix, note["glue_db"] = glue(voices + bed)
    mix, note["tilt_db"] = tilt(mix, AIM, share, 2.0)                                     # 歌の高い所を持ち上げすぎると、声が硬く聞こえる
    out, _, got = finish(mix, [], lufs)
    note["lufs"] = round(got, 1)
    return out, [voices, bed], note


def voices_of(task: str, was: dict, plan: dict, more: tuple = ()) -> tuple:
    """(主役の声, [(名前, 左右に置いたコーラス)], more に渡したファイルの音)。was = mix.json。どれも元の曲の時刻のまま。"""
    from mixdown import fit_length, load, places, score_of, voice_file
    harmony = was.get("harmony") or []
    names = [spec.split(":")[0] for spec in harmony]
    with ThreadPoolExecutor(3) as pool:
        lead, *rest = pool.map(load, [voice_file(task, x) for x in [was["voice"], *names]] + list(more))
    sung, extra = rest[:len(names)], rest[len(names):]
    n, base, out = lead.shape[1], loud(lead), []
    for k, spec in enumerate(harmony, 1):
        name, db, pan, where = (spec + ":").split(":")[:4]
        here = places(where, plan["sections"], score_of(task, name) if where else {}, n)
        h = fit_length(sung[k - 1], n).mean(0) * (here > 0.01)
        on = np.abs(h) > 10 ** (-45 / 20) * np.abs(h).max()
        h = h * here * base / max(1e-9, np.sqrt((h[on] ** 2).mean())) * 10 ** (float(db) / 20)
        h = np.pad(h, (int(0.007 * k * SR), 0))[:n]
        angle = (float(np.clip(float(pan) * 1.5, -1, 1)) + 1) * np.pi / 4                  # コーラスは、いまより外側へ
        out.append((name, np.stack([h * np.cos(angle), h * np.sin(angle)]).astype(np.float32) * np.float32(np.sqrt(2))))
    return lead, out, extra


def save(out: Path, mix: np.ndarray, parts: list, note: dict) -> None:
    import soundfile as sf
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda job: sf.write(out / f"{job[0]}.wav", job[1].T, SR, subtype="PCM_24"), (("render", mix), ("dry_vocals", parts[0]), ("dry_instrumental", parts[1]))))
    (out / "produce.json").write_text(json.dumps(note, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    from follow_lead import lead_of
    from mixdown import fit_length, only_lead, score_of, thin_piano
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("base", help="もとにする混ぜ方 (mix.json のある版)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lead-cut", type=float, default=5.0, help="歌っているあいだ、伴奏の主旋律の楽器だけを下げる (dB)")
    ap.add_argument("--level", type=float, default=1.0)
    ap.add_argument("--plate", type=float, default=0.22)
    ap.add_argument("--hall", type=float, default=0.16)
    ap.add_argument("--echo", type=float, default=0.12)
    ap.add_argument("--wide", type=float, default=-13.0)
    ap.add_argument("--density", type=float, default=0.7)
    ap.add_argument("--share", type=float, default=0.6)
    a = ap.parse_args()
    was = json.loads((HERE / "work" / a.task / a.base / "mix.json").read_text(encoding="utf-8"))
    plan = json.loads((V3 / "work" / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    song = json.loads((HERE / "work" / a.task / "_lead" / "song.json").read_text(encoding="utf-8"))
    lead, chorus, (backing, stem) = voices_of(a.task, was, plan, (plan["instrumental"], song["stem"]))
    n = backing.shape[1]
    lead, score = fit_length(lead, n), score_of(a.task, was["voice"])
    if a.lead_cut > 0:
        spans = [(x["start"], x["end"]) for s in score["sections"] for x in s["notes"]]
        backing = thin_piano(backing, only_lead(fit_length(stem, n), lead_of(a.task)), spans, a.lead_cut)
    others = sum((fit_length(h, n) for _, h in chorus), np.zeros_like(lead))
    mix, parts, note = produce(lead, others, backing, plan["tempo"], a.level, a.density, a.plate, a.hall, a.echo, a.wide, share=a.share)
    save(HERE / "work" / a.task / a.out, mix, parts, {**vars(a), **note})
    print(a.out, json.dumps(note, ensure_ascii=False))


if __name__ == "__main__":
    main()
