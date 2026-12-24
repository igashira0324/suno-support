"""歌った声に、あとから歌い回し (singing_style.py の設計図) を加える。CPU だけ、1 曲 30 秒ほど。

    server/venv ornament.py ov_xxxxxxxx 版の名前 --out 名前 [--amount 1.0] [--loud 0.4] [--seed 1] [--whisper 100 402] [--air 0]

音程は、再生の速さをごくわずかに揺らして動かす (レコードを指で押さえるのと同じ)。音を作り直さないので、声の質感が変わらない。
ずれた時間 (最大で 0.04 秒ほど) は、声の無い静かな所でつなぎ直して戻す。
もともと十分に揺れている音・しゃくっている音には足さない。
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import List, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
V3 = HERE.parent / "vocal_add_v3" / "work"
STEP = 0.005                                     # 曲線を作る細かさ (秒)


def midi_of(hz: np.ndarray) -> np.ndarray:
    return np.where(hz > 0, 69 + 12 * np.log2(np.maximum(hz, 1) / 440), np.nan)


def voice_end(live: np.ndarray, rate: float) -> int:
    """音の範囲の「声が出ているか」から、その音の声が終わる所 (コマ)。次の子音で切れたあとに少しだけ見える、次の音の出だしは数えない。"""
    edge = np.flatnonzero(np.diff(np.r_[0, live, 0]))
    runs = []
    for a, b in zip(edge[::2], edge[1::2]):
        if runs and a - runs[-1][1] < 0.02 * rate:                             # 一瞬だけ音程が取れなかった所は、続いているとみなす
            runs[-1][1] = int(b)
        else:
            runs.append([int(a), int(b)])
    while len(runs) > 1 and runs[-1][1] - runs[-1][0] < 0.08 * rate:
        runs.pop()
    return runs[-1][1] if runs else len(live)


def as_sung(score: dict, f0: np.ndarray, rate: float) -> dict:
    """楽譜の音の始まりを、実際に歌い始めた時刻に直す (±0.12 秒まで)。声が実際に終わる時刻を sung に入れる (飾りは、声のある所に収める)。"""
    out, p = copy.deepcopy(score), midi_of(f0)
    rows = [n for s in out["sections"] for n in s["notes"]]
    for i, n in enumerate(rows):
        before = rows[i - 1] if i else None
        a, b = int((n["start"] - 0.12) * rate), int((n["start"] + 0.14) * rate)
        x = p[max(0, a):b]
        found = None
        if before is None or n["start"] - before["end"] > 0.10:
            live = ~np.isnan(x)
            k = [j for j in range(len(x) - 4) if live[j:j + 5].all() and not live[max(0, j - 2):j].any()]
            found = k[-1] if k else None
        elif abs(n["pitch"] - before["pitch"]) >= 1:
            way, mid = np.sign(n["pitch"] - before["pitch"]), (n["pitch"] + before["pitch"]) / 2
            k = [j for j in range(1, len(x)) if way * (x[j] - mid) >= 0 and not way * (x[j - 1] - mid) >= 0]
            found = min(k, key=lambda j: abs(a + j - n["start"] * rate)) if k else None
        if found is not None:
            n["start"] = (max(0, a) + found) / rate
    for x, y in zip(rows, rows[1:]):
        if y["start"] - x["end"] < 0.10:
            x["end"] = max(x["start"] + 0.03, y["start"])
    for n in rows:
        a, b = int(n["start"] * rate), int(n["end"] * rate) + 1
        n["sung"] = min(n["end"], (a + voice_end(~np.isnan(p[a:b]), rate)) / rate)
    return out


def keep_natural(style, f0: np.ndarray, rate: float) -> dict:
    """もともと揺れている音のビブラートと、もともと下から入っている音のしゃくりを、設計図から外す。"""
    from expression_check import wobble
    p, gone = midi_of(f0), {"vibrato": 0, "scoop": 0}
    for n in style.notes:
        x = p[int(n["start"] * rate):int(n["end"] * rate)]
        if "vibrato" in n:
            y = x[int(0.35 * len(x)):]
            if len(y) >= 25 and not np.isnan(y).any() and wobble(y)[0] >= 24:
                del n["vibrato"]
                gone["vibrato"] += 1
        if "scoop" in n and len(x) >= 12 and np.nanmedian(x[2:6]) - n["pitch"] <= -0.7:
            del n["scoop"]
            gone["scoop"] += 1
    return gone


def quiet_points(level: np.ndarray, phrases: list) -> List[int]:
    """ずれた時間を戻してよい所 (STEP の番号): フレーズのあいだのいちばん静かな所と、フレーズの途中の、15 ミリ秒以上続く無音 (か・た行の前など)。"""
    from scipy.ndimage import uniform_filter1d
    level = uniform_filter1d(level, 3)
    out = []
    for p, n in zip(phrases, phrases[1:]):
        a, b = int((p[-1]["end"] - 0.02) / STEP), int(n[0]["start"] / STEP)
        if b - a >= 2:
            out.append(a + int(np.argmin(level[a:b])))
    still = np.flatnonzero(np.diff(np.r_[0, level < np.percentile(level, 95) - 40, 0]))
    for a, b in zip(still[::2], still[1::2]):
        k = (a + b) // 2
        if b - a >= 3 and all(abs(k - x) * STEP >= 0.10 for x in out):
            out.append(int(k))
    return sorted(k for k in out if 0 < k < len(level) - 1)


def warp(shift: np.ndarray, cuts: List[int]) -> np.ndarray:
    """半音の足し分 (STEP ごと) → 元の音を読む所のずれ (STEP ごとの秒)。速さで音程を動かすと時間がずれていくので、cuts で 0 に戻す。"""
    drift, out, zero = 0.0, np.zeros(len(shift)), set(cuts)
    for k in range(len(shift)):
        if k in zero:
            drift = 0.0
        out[k] = drift
        drift += STEP * (2 ** (shift[k] / 12) - 1)
        drift -= np.clip(0.02 * drift, -0.005 * STEP, 0.005 * STEP)            # 歌っている間も、聞こえないほど (0.09 半音) ゆっくり戻す
    return out


def play(voice: np.ndarray, sr: int, drift: np.ndarray, cuts: List[int]) -> np.ndarray:
    """drift だけずらした所を読む。cuts では、前後を 12 ミリ秒重ねてつなぐ。

    はじめは、声の無い所で速さを変えて戻していた。音程が取れなくなったあとも語尾は小さく残っているので、そこが 1 曲に 100 か所ほど、2 半音くらい跳ね上がった。
    drift は折れ線ではなく、なめらかな曲線でつなぐ。折れ線だと 5 ミリ秒ごとに速さが飛び、動いている音の高い倍音がざらつく。
    """
    from scipy.interpolate import CubicSpline
    from scipy.ndimage import map_coordinates
    t, out, half = np.arange(len(drift)) * STEP, np.zeros(voice.shape), int(0.006 * sr)
    edges = [0, *cuts, len(drift)]
    for a, b in zip(edges, edges[1:]):
        i = max(0, int(a * STEP * sr) - half) if a else 0
        j = min(len(voice), int(b * STEP * sr) + half) if b < len(drift) else len(voice)
        s = np.arange(i, j) / sr
        late = CubicSpline(t[a:b], drift[a:b])(np.clip(s, t[a], t[b - 1])) if b - a >= 4 else np.interp(s, t[a:b], drift[a:b])
        at = (s + late) * sr
        w = np.ones(j - i)
        if a:
            w[:2 * half] = np.linspace(0, 1, 2 * half)
        if b < len(drift):
            w[-2 * half:] = np.linspace(1, 0, 2 * half)
        for c in range(voice.shape[1]):
            out[i:j, c] += w * map_coordinates(voice[:, c].astype(np.float64), [at], order=3, mode="constant")
    return out


def ornament(voice: np.ndarray, sr: int, f0: np.ndarray, rate: float, style, *, loud: float = 0.4) -> Tuple[np.ndarray, np.ndarray]:
    """返すのは (加えたあとの声, 半音の足し分 (STEP ごと))。voice は (サンプル, チャンネル)。"""
    from scipy.ndimage import gaussian_filter1d
    from phrase_check import loudness
    t = np.arange(int(len(voice) / sr / STEP)) * STEP
    p = midi_of(f0)
    k = np.clip(np.round(t * rate).astype(int), 0, len(p) - 1)
    live = ~np.isnan(p[k])
    known = np.flatnonzero(~np.isnan(p))
    base = np.interp(t * rate, known, p[known])
    shift = style.pitch(t, base) - base
    near = gaussian_filter1d(live.astype(float), 0.012 / STEP) > 0.25          # 声の切れ目の子音まで、少しだけかける
    shift = gaussian_filter1d(np.clip(np.where(near, shift, 0.0), -5, 3), 0.006 / STEP)
    e = loudness(voice.mean(1), sr)
    cuts = quiet_points(np.interp(t, np.arange(len(e)) * STEP, e), style.phrases)
    out = play(voice, sr, warp(shift, cuts), cuts)
    if loud:
        gain = style.gain(t)
        gain = gain - gaussian_filter1d(gain, 6.0 / STEP)                      # 区間ごとの大きさは変えず、フレーズの中の動きだけ
        out *= 10 ** (loud * np.interp(np.arange(len(voice)) / sr, t, gain) / 20)[:, None]
    return out.astype(np.float32), shift


def save(task: str, name: str, voice: np.ndarray, sr: int, score: dict, level: float = 3.0) -> Path:
    """出来た歌 (モノラル) を、版 name として置く: voice.wav (元の音質)、vocal.wav と mix.wav (伴奏に合わせた大きさ)、score.json。"""
    import resing
    import soundfile as sf
    plan = json.loads((V3 / f"cs_{task}" / "plan.json").read_text(encoding="utf-8"))
    into = V3 / f"fs_{task}" / name
    into.mkdir(parents=True, exist_ok=True)
    (into / "score.json").write_text(json.dumps(score, ensure_ascii=False), encoding="utf-8")
    sf.write(str(into / "voice.wav"), voice, sr, subtype="PCM_24")
    mixed = resing.mix_over(voice, sr, plan["instrumental"], level)
    for kind in ("vocal", "mix"):
        sf.write(str(into / f"{kind}.wav"), mixed[kind].T, resing.MIX_SR, subtype="PCM_24")
    return into


def main() -> None:
    import soundfile as sf
    from f0_track import track
    from singing_style import Style
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("name")
    ap.add_argument("--out", required=True)
    ap.add_argument("--file", default="voice.wav")
    ap.add_argument("--amount", type=float, default=1.0, help="1 回ごとの深さ")
    ap.add_argument("--often", type=float, default=1.0, help="しゃくり・こぶし・フォールを入れる頻度 (1.5 で多め)")
    ap.add_argument("--loud", type=float, default=0.4)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--whisper", nargs="*", type=int, default=[])
    ap.add_argument("--air", type=float, default=0.0)
    ap.add_argument("--level", type=float, default=3.0)
    a = ap.parse_args()
    folder = V3 / f"fs_{a.task}" / a.name
    score, plan = json.loads((folder / "score.json").read_text(encoding="utf-8")), json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    voice, sr = sf.read(str(folder / a.file), dtype="float32", always_2d=True)
    f0, rate = track(folder / a.file)
    style = Style(as_sung(score, f0, rate), [s["kind"] for s in plan["sections"]], [plan["family"] + s["transpose"] for s in plan["sections"]], amount=a.amount, often=a.often, seed=a.seed,
                  whisper=a.whisper, beat=60 / plan["tempo"], starts=[s["times"][0] for s in plan["sections"]])
    gone = keep_natural(style, f0, rate)
    print("加える歌い回し:", {k: sum(k in n for n in style.notes) for k in ("vibrato", "scoop", "turn", "fall", "over")}, " もともとあるので足さない:", gone)
    out, shift = ornament(voice, sr, f0, rate, style, loud=a.loud)
    if a.air or a.whisper:
        from air import breathe
        moved = np.where(f0 > 0, f0 * 2 ** (np.interp(np.arange(len(f0)) / rate, np.arange(len(shift)) * STEP, shift) / 12), 0)
        rows = [n for s in score["sections"] for n in s["notes"]]
        spans = [(min(n["start"] for n in rows if n["line"] == k), max(n["end"] for n in rows if n["line"] == k)) for k in a.whisper]
        out = np.stack([breathe(out[:, c], sr, moved, rate, air=a.air, spans=spans, whisper=0.8, seed=c + 1) for c in range(out.shape[1])], 1)
    save(a.task, a.out, out.mean(1), sr, score, a.level)


if __name__ == "__main__":
    main()
