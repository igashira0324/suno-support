"""新しい伴奏 (band_song.py・band_pick.py) に、できている歌とコーラスを、拍に合わせて載せる。CPU だけ、4 分の曲で 1 分ほど。

    server/venv band_join.py <曲> --of song_v6 --score lead_flow --band rock --out song_v6_rock

1. 新しい演奏の中で、楽譜の 1 音ずつが実際に歌われた時刻 (real.json) をならして、元の曲の拍 → 新しい曲の拍の対応を作る。最後に、伴奏の打点に合わせて微調整する
2. 声を息継ぎごとに切り、音程を変えずに伸び縮みさせて置く (曲のテンポの揺れだけなので ±3 % ほど)
3. 新しい伴奏と、produce.py の仕上げで混ぜる
歌は --of の版のものなので、旋律・言葉・声は、元の伴奏の版と同じになる。
--keep -6 を付けると、元の演奏も同じ拍へ伸び縮みさせ、新しい伴奏より 6 dB 小さく重ねる (ピアノだけの曲で、そのピアノを残したいとき)。
出力: work/<曲>/<out>/{render,vocals,instrumental,lead}.wav, score.json (置き直した時刻の楽譜), mix.json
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
OLD = HERE.parent / "vocal_add_v3"
V3 = OLD / "work"
sys.path[:0] = [str(HERE), str(OLD), str(HERE.parents[1] / "server")]
from balance import DOWN, TURNS  # noqa: E402
from band_song import home, read  # noqa: E402
from chorus_check import LEAST  # noqa: E402
from song_key import tuning  # noqa: E402

SR = 48000
BREATH, TAIL, REST = 0.40, 0.45, 0.12            # 息を吸う音・余韻として、行の前後に足して切る長さ、行を分ける休み (秒)
LEVEL, ROOM = 2.5, 6.0                           # 歌の大きさと、歌っているあいだ、歌と重なる帯の伴奏を下げる深さ (dB)。新しい伴奏は音が詰まっているので、元の伴奏より深く
TONE, SPREAD, WIDE = 8.0, 4.0, -13.0             # 伴奏の音の配分と左右の広がりを直す上限、歌の左右の広がり (dB)
BASS = 150                                       # 元の演奏を重ねるときは、これより低い所を切る (Hz)。新しいベースとぶつかるため
NEAR, OFF = 2.0, 0.06                            # 拍の時刻を歌から読むのは、歌の音がこれより近くにある小節だけ (秒)。元の演奏と新しい伴奏の打鍵のずれは、この範囲で探す (秒)
ASTRAY = 0.08                                    # 歌の音が、拍からこれより離れていたら数える (秒)
CUT, FADE = -35.0, 3.0                           # 伴奏の最後が、いちばん大きい所からこれより下がらずに終わっていたら、ぶつ切りなので FADE 秒で消す


def load(path: Path) -> np.ndarray:
    import librosa
    y, _ = librosa.load(str(path), sr=SR, mono=False)
    return y if y.ndim == 2 else np.stack([y, y])


def smooth(x: np.ndarray, y: np.ndarray, at: np.ndarray, reach: float = 5.0) -> np.ndarray:
    """y = f(x) を、前後 reach 秒の直線でならした値。外れた音 (歌い出しの遅れなど) に引きずられないよう、離れた点は重みを下げる。"""
    out = []
    for t in at:
        w = np.exp(-0.5 * ((x - t) / reach) ** 2)
        k = w > 0.02
        if k.sum() < 8:
            k = np.argsort(np.abs(x - t))[:12]
        keep = np.ones(len(x[k]))
        for _ in range(4):
            slope, start = np.polyfit(x[k], y[k], 1, w=np.sqrt(w[k] * keep + 1e-9))
            keep = 1 / (1 + ((y[k] - slope * x[k] - start) / 0.04) ** 2)
        out.append(slope * t + start)
    out, near = np.array(out), np.abs(at[:, None] - x[None]).min(1) < NEAR
    return at + np.interp(at, at[near], (out - at)[near])                   # 前奏や間奏。伴奏のテンポは一定なので、楽譜の時刻との差は、となりの歌からほとんど変わらない


def beat_lag(backing: np.ndarray, beats: np.ndarray) -> tuple:
    """伴奏の打点が、見込みの拍からどれだけずれているか (秒)。8 分音符の並びを少しずつずらして、いちばん合う所。
    8 分音符 1 つぶんずれても同じ点になるので、その半分より大きくは動かさない (200 BPM では ±70 ms)。"""
    import librosa
    hop = 240                                                          # 5 ms
    env = librosa.onset.onset_strength(y=backing.mean(0), sr=SR, hop_length=hop, n_fft=2048, fmax=12000)
    env = np.maximum(0, env - np.median(env))
    most = min(0.12, 0.47 * float(np.median(np.diff(beats))))
    lags = np.arange(-round(most / 0.005), round(most / 0.005) + 1) * 0.005
    hit = np.array([np.interp(beats + d, np.arange(len(env)) * hop / SR, env).mean() for d in lags])
    return float(lags[int(hit.argmax())]), float(hit.max() / np.median(hit))


def old_times(task: str, lay: dict, units: np.ndarray) -> list:
    """小節の時刻を書いていない、前の楽譜 (2026-12-27 の昼まで)。歌のある区間の小節 (plan.json) から延長して書いていた。"""
    from follow_lead import Grid
    plan = read(V3 / f"cs_{task}" / "plan.json")
    grid, first = Grid(plan), 16 * (lay["first_bar"] - plan["sections"][0]["bar"])
    return [grid.when(int(u) + first) for u in units]


def timeline(task: str, folder: Path) -> tuple:
    """(元の曲の拍の時刻, 新しい曲の拍の時刻, 伴奏, 記録)。拍は 16 分ごと。"""
    lay, real = read(folder / "layout.json"), read(folder / "real.json")
    unit = 60.0 / lay["tempo"] / 4
    sung = [n for s in real["sections"] for n in s["notes"]]
    x = np.array([n["score"] * unit for n in lay["notes"]])
    y = np.array([n["start"] for n in sung])
    units = np.arange(0, lay["bars"] * 16 + 1)
    there = smooth(x, y, units[::16] * unit)
    there = np.interp(units, units[::16], there)
    backing = load(folder / "backing.wav")
    lag, clear = beat_lag(backing, there[::2])
    here = np.array((lay.get("times") or old_times(task, lay, units))[:len(units)])        # 楽譜を書いたときの、元の曲の小節 (band_song.bars_of)
    if len(here) < len(units):                                              # 曲の終わりより先まで書いた小節
        here = np.concatenate([here, here[-1] + unit * np.arange(1, len(units) - len(here) + 1)])
    return here, there + lag, backing, {"band_behind_voice_ms": round(lag * 1000), "clear": round(clear, 2)}


def bent(original: np.ndarray, x: np.ndarray, y: np.ndarray, n: int, tune: float = 0.0) -> np.ndarray:
    """元の演奏の、小節の頭 x (秒) が y に来るように伸び縮みさせ、高さを tune 半音ずらす。"""
    import pedalboard
    m = original.shape[1]
    slope, at, t = [], y[0], np.arange(m) / SR
    for long, goal in zip(np.diff(x), y[1:]):                               # 拍の余る小節などで追いつけなかったぶんは、次の小節で取り戻す
        slope.append(float(np.clip(long / max(1e-6, goal - at), 0.8, 1.25)))
        at += long / slope[-1]
    rate = np.array(slope)[np.clip(np.searchsorted(x, t, side="right") - 1, 0, len(slope) - 1)]
    rate[(t < x[0]) | (t > x[-1])] = 1.0
    out = pedalboard.time_stretch(original, SR, stretch_factor=rate, pitch_shift_in_semitones=tune, high_quality=False)      # True は打鍵が早めに鳴る (song_key.move と同じ)
    start = float(np.interp(x[0], np.arange(m + 1) / SR, np.concatenate([[0], np.cumsum(1 / rate)]) / SR))
    s = int(round((y[0] - start) * SR))
    out = out[:, max(0, -s):] if s < 0 else np.pad(out, ((0, 0), (s, 0)))
    return np.pad(out, ((0, 0), (0, max(0, n - out.shape[1]))))[:, :n]


def apart(one: np.ndarray, other: np.ndarray, heads: np.ndarray) -> np.ndarray:
    """小節の頭 heads (秒) ごとに、other の打鍵が one よりどれだけ遅いか (秒)。4 小節ずつ見て、なめらかにつながる並びを選ぶ。"""
    import librosa
    hop = 240                                                          # 5 ms
    env = [librosa.onset.onset_strength(y=v.mean(0), sr=SR, hop_length=hop, n_fft=2048, fmax=12000) for v in (one, other)]
    env = [np.maximum(0, e - np.median(e)) for e in env]
    most = round(OFF * SR / hop)
    lags, hit = np.arange(-most, most + 1), []
    for k in range(len(heads)):
        a, b = (int(np.clip(heads[np.clip(j, 0, len(heads) - 1)] * SR / hop, most, len(env[0]) - most - 1)) for j in (k - 2, k + 2))
        p = env[0][a:b]
        hit.append([float((p * env[1][a + d:b + d]).sum()) for d in lags])
    hit = np.array(hit)
    hit = hit / np.maximum(1e-9, hit.mean(1, keepdims=True))
    best, back, step = hit[0].copy(), [], 0.03 * np.abs(lags[:, None] - lags[None])
    for row in hit[1:]:
        reach = best[None] - step
        back.append(reach.argmax(1))
        best = reach.max(1) + row
    path = [int(best.argmax())]
    for row in reversed(back):
        path.append(int(row[path[-1]]))
    return lags[path[::-1]] * hop / SR


def kept(original: np.ndarray, here: np.ndarray, there: np.ndarray, backing: np.ndarray) -> tuple:
    """元の演奏を、小節ごとの速さで、新しい曲の拍へ伸び縮みさせる。1 度置いてみて、新しい伴奏との打鍵のずれを測り、そのぶんを直して置き直す。(演奏, 記録)"""
    from scipy.signal import butter, sosfilt
    x, y, n = here[::16], there[::16], backing.shape[1]
    tune = tuning(backing, SR) - tuning(original, SR)                       # 基準の高さがずれたまま重ねると、同じ音がうなる (曲 10 は 14 セント違う)
    first = apart(bent(original, x, y, n, tune), backing, y)
    out = bent(original, x, y + first, n, tune)
    rest = np.abs(apart(out, backing, y)) * 1000
    note = {"tuned_cents": round(100 * tune), "moved_ms": [round(float(v) * 1000) for v in (first.min(), np.median(first), first.max())], "left_ms": [round(float(np.median(rest))), round(float(np.percentile(rest, 90)))]}
    return sosfilt(butter(2, BASS, "high", fs=SR, output="sos"), out).astype(np.float32), note


def placed(t: float, here: np.ndarray, there: np.ndarray) -> float:
    """元の曲の t 秒が、新しい曲では何秒か。楽譜の外は、そのまま続くとみる。"""
    return float(np.interp(t, here, there) + max(0, t - here[-1]) - max(0, here[0] - t))


def laid(span: list, here: np.ndarray, there: np.ndarray) -> tuple:
    """ひと続きの歌を、どこから、どの速さで置くか。(新しい曲での始まり, 速さ。>1 で速く)
    多くの音が拍に乗るように決める。始まりと終わりだけで決めると、元の曲で拍が 1 つ余る小節 (新しい伴奏には無い) をまたぐ行は、全部の音がずれる (曲 9 で 0.19 秒)。"""
    a, b, starts = span
    x = np.array([*starts, b])
    y = np.array([placed(t, here, there) for t in x])
    i, j = np.triu_indices(len(x), 1)
    far = x[j] - x[i] > 0.05
    rate = float(np.clip(1 / max(0.05, np.median((y[j] - y[i])[far] / (x[j] - x[i])[far])), 0.9, 1.1)) if far.any() else 1.0
    return float(np.median((y - (x - a) / rate)[:-1])), rate


def moved(voice: np.ndarray, spans: list, here: np.ndarray, there: np.ndarray, n: int) -> tuple:
    """声を spans (元の曲の秒。phrases) ごとに切り、新しい曲の拍の上に置き直す。(置き直した声, 行ごとの (始まり, 速さ))"""
    import pedalboard
    left, right = (float(np.sqrt((x ** 2).mean())) for x in voice)
    one = voice[0:1] if left >= right else voice[1:2]                       # どの声も 1 本の音を左右に置いただけなので、1 本だけ伸び縮みさせる
    share = np.array([[left], [right]], np.float32) / max(left, right, 1e-9)
    voice, out, laying = one, np.zeros((1, n), np.float32), [laid(span, here, there) for span in spans]
    for k, ((a, b, _), (ya, rate)) in enumerate(zip(spans, laying)):
        lo = max(a - BREATH, (spans[k - 1][1] + a) / 2 if k else 0.0, 0.0)
        hi = min(b + TAIL, (b + spans[k + 1][0]) / 2 if k + 1 < len(spans) else voice.shape[1] / SR)
        piece = voice[:, int(lo * SR):int(hi * SR)]
        if abs(rate - 1) > 0.002:
            piece = pedalboard.time_stretch(piece, SR, stretch_factor=rate, high_quality=True, transient_mode="smooth", use_time_domain_smoothing=True)
        s, fade, close = int(round((ya - (a - lo) / rate) * SR)), int(0.008 * SR), int(0.008 * SR)
        if k + 1 < len(spans) and s + piece.shape[1] > (following := int(laying[k + 1][0] * SR)):       # 元の曲で余っていた拍が無くなり、次の行の歌い出しにかかるときは、そこで切る
            piece, close = piece[:, :max(fade, following - s)], min(int(0.06 * SR), max(fade, following - s) // 2)
        ramp = np.ones(piece.shape[1], np.float32)
        ramp[:fade], ramp[-close:] = np.linspace(0, 1, fade), np.linspace(1, 0, close)
        early = max(0, -s)                                              # 曲の頭より前にはみ出したぶん (息の音) は捨てる
        s, e = s + early, min(n, s + piece.shape[1])
        if e > s:
            out[:, s:e] += (piece * ramp)[:, early:early + e - s]
    return out * share, laying


def phrases(score: dict) -> list:
    """息継ぎまでの、ひと続きの歌の [始まり, 終わり, [1 音ずつの始まり]]。"""
    spans = []
    for n in (x for s in score["sections"] for x in s["notes"]):
        if spans and n["start"] - spans[-1][1] < REST:
            spans[-1][1] = max(spans[-1][1], n["end"])
            spans[-1][2].append(n["start"])
        else:
            spans.append([n["start"], n["end"], [n["start"]]])
    return spans


def crowded(harmony: list, sections: list, plan: dict) -> dict:
    """{区間: (始まり, 終わり)}。アルトかソプラノの鳴る所だけ。harmony = mix.json の書き方 (mixdown.places)、sections = 楽譜の区間。"""
    marked = set()
    for spec in harmony:
        if "alto" in spec or "soprano" in spec:
            where = (spec + ":::").split(":")[3]
            marked |= {int(x.split("=")[0]) for x in where.split(",")} if where else {k for k, s in enumerate(plan["sections"], 1) if s["kind"] == "chorus"}
    kept = {s["section"]: [y for y in s["notes"] if s["section"] in marked or y["line"] in marked] for s in sections}
    return {k: (notes[0]["start"], notes[-1]["end"]) for k, notes in kept.items() if notes}


def in_front(whole: np.ndarray, lead: np.ndarray, spans: dict) -> dict:
    """{区間: (主役の旋律が聞こえる時間, 主役の代わりに聞こえるパート)}。whole = 歌ぜんぶ、lead = 主役だけ、spans = {区間: (始まり, 終わり)} (秒)。"""
    import librosa
    from f0_track import _model
    out = {}
    for k, (a, b) in spans.items():
        high = []
        for v in (whole, lead):
            f = _model().infer_from_audio(librosa.resample(v[:, int(a * SR):int(b * SR)].mean(0), orig_sr=SR, target_sr=16000), thred=0.03)
            high.append(np.where(f > 0, 12 * np.log2(np.maximum(f, 1.0) / 440), np.nan))
        n = min(map(len, high))
        off = (high[0][:n] - high[1][:n])[~np.isnan(high[0][:n]) & ~np.isnan(high[1][:n])]
        if len(off):
            out[k] = (float((np.abs(off) < 0.6).mean()), "alto" if (off < -0.6).sum() >= (off > 0.6).sum() else "soprano")
    return out


def ended(backing: np.ndarray) -> np.ndarray:
    """最後の音が鳴り終わらないうちに切れていたら、なだらかに消す。"""
    level = lambda x: 10 * np.log10(float((x ** 2).mean()) + 1e-12)  # noqa: E731
    n, block = backing.shape[1], int(0.4 * SR)
    top = max(level(backing[:, k:k + block]) for k in range(0, n - block, block))
    if level(backing[:, -int(0.1 * SR):]) - top < CUT:
        return backing
    ramp, k = np.ones(n, np.float32), int(FADE * SR)
    ramp[-k:] = np.cos(np.linspace(0, np.pi / 2, k)) ** 2
    return backing * ramp


def main() -> None:
    import soundfile as sf
    from mixdown import score_of
    from produce import loud, produce, voices_of
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--of", required=True, help="歌とコーラスを借りる版 (balance.py mix の --out)")
    ap.add_argument("--score", default="lead_flow")
    ap.add_argument("--band", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--keep", type=float, help="元の演奏も重ねる。新しい伴奏との大きさの差 (dB。-6 など)")
    a = ap.parse_args()
    base, folder = HERE / "work" / a.task, V3 / f"fs_{a.task}" / home(a.score, a.band)
    was, plan = read(base / a.of / "mix.json"), read(V3 / f"cs_{a.task}" / "plan.json")
    here, there, backing, info = timeline(a.task, folder)
    n = backing.shape[1]
    lead, chorus, _ = voices_of(a.task, was, plan)
    with ThreadPoolExecutor(3) as pool:
        (lead, laying), *rest = pool.map(lambda x: moved(x[1], phrases(score_of(a.task, x[0])), here, there, n), [(was["voice"], lead), *chorus])
    if a.keep is not None:
        first, note = kept(load(Path(plan["instrumental"])), here, there, backing)
        backing = backing + first * np.float32(loud(backing) / loud(first) * 10 ** (a.keep / 20))
        info["keep"] = {"db": a.keep, **note}
    score, tempo, backing = score_of(a.task, was["voice"]), read(folder / "layout.json")["tempo"], ended(backing)
    sung = phrases(score)
    heads = np.array([s[0] for s in sung])

    def at(t: float) -> float:                                              # 歌の t 秒が、置いたあとは何秒か
        k = int(np.clip(np.searchsorted(heads, t + 1e-6) - 1, 0, len(sung) - 1))
        return laying[k][0] + (t - heads[k]) / laying[k][1]
    crowd = {k: (at(a), at(b)) for k, (a, b) in crowded(was.get("harmony") or [], score["sections"], plan).items()}
    down = {}                                                               # {(区間, パート): 下げた量 (dB)}
    for turn in range(TURNS):
        others = np.zeros_like(lead)
        for (name, _), (x, _) in zip(chorus, rest):
            for (k, part), db in down.items():
                if part in name:
                    (first, last), soft = crowd[k], 10 ** (db / 20)
                    x = x * np.interp(np.arange(n) / SR, [first - 0.05, first, last, last + 0.05], [1.0, soft, soft, 1.0]).astype(np.float32)
            others += x
        mix, parts, note = produce(lead, others, backing, tempo, LEVEL, room_db=ROOM, tone=TONE, spread=SPREAD, wide=WIDE)
        heard = in_front(parts[0], lead, crowd)
        weak = [(k, part) for k, (share, part) in heard.items() if share < LEAST]
        if not weak or turn == TURNS - 1:
            break
        for key in weak:                                                    # 仕上げで声の音作りが変わるので、元の伴奏の版 (balance.py) で合っていても、混ぜ直しが要ることがある
            down[key] = down.get(key, 0.0) - DOWN
            print(f"  {plan['sections'][key[0] - 1]['label']}: 主役の旋律が聞こえる時間 {heard[key[0]][0]:.0%}。{key[1]} を {DOWN:g} dB 下げて混ぜ直す", flush=True)
    gain = np.float32(loud(mix) / loud(parts[0] + parts[1]))                                # 歌だけ・伴奏だけのファイルも、混ぜた曲と同じ大きさにする
    out = base / a.out
    out.mkdir(parents=True, exist_ok=True)
    files = {"render": mix, "vocals": parts[0] * gain, "instrumental": parts[1] * gain, "lead": lead.mean(0)[None]}      # lead は、band_check.py が位置を確かめるのに使う
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda x: sf.write(out / f"{x[0]}.wav", x[1].T, SR, subtype="PCM_24"), files.items()))
    put = [{**x, "notes": [{**y, "start": round(at(y["start"]), 3), "end": round(at(y["end"]), 3)} for y in x["notes"]]} for x in score["sections"]]
    (out / "score.json").write_text(json.dumps({"sections": put}, ensure_ascii=False), encoding="utf-8")
    astray = [t for t in (y["start"] for x in score["sections"] for y in x["notes"]) if abs(at(t) - placed(t, here, there)) > ASTRAY]
    rates = [rate for _, rate in laying]
    speeds = {"slowest": round(min(rates), 3), "middle": round(float(np.median(rates)), 3), "fastest": round(max(rates), 3)}
    info["astray"] = [round(float(at(t)), 1) for t in astray]                # 拍から離れて歌っている音 (新しい曲の秒)
    info["eased"] = {f"{k} {part}": db for (k, part), db in down.items()}
    (out / "mix.json").write_text(json.dumps({"of": a.of, "band": folder.name, "voice": was["voice"], "harmony": was.get("harmony") or [], "phrases": len(rates), "stretch": speeds, **info, **note}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{a.out}: {len(rates)} つに切って置きました。伸び縮み {speeds}、{note['lufs']} LUFS、拍の合わせ {info}、コーラスの中で主役が聞こえる時間 {'・'.join(f'{share:.0%}' for share, _ in heard.values()) or '-'}", flush=True)


if __name__ == "__main__":
    main()
