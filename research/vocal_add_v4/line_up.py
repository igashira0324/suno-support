"""コーラスの声の、1 文字ごとの歌い始めと、高さの移り目を、楽譜の拍に合わせる。CPU だけ。DAW の VocAlign (声どうしの時刻合わせ) と、高さの線の手直しに当たる。

    server/venv line_up.py <曲> --score low_flow flow_altoAt flow_altoBt [--tail l] [--dry]

曲を作る AI (ACE Music) は、コーラスを人のようにゆらして歌う。flash_fit.py は行ごとに 1 本の直線で拍に合わせるので、行の中の 1 文字ずつのずれ (−70〜+80 ms) はそのまま残る。
「リズムがずれて音痴に聞こえる」と言われた曲 15 のコーラスは、54〜60 % の文字が 25 ミリ秒を超えてずれていた (2026-12-29)。ただし、よかったと言われた曲 11 も 51〜68 % で、これだけが原因ではない (主な原因は拍の読み違い。time_ear.py)。

1. 物差し: 同じ楽譜 (高さ・言葉) を、歌声合成に歌わせる。母音の頭が、音の頭にぴたりと来る
2. 5 ミリ秒ごとの音の形 (帯ごとの大きさと、その動き) を比べ、行ごとに、時刻のずれの移り変わりをたどる (似ている所をつなぐ、いちばん自然な道)
3. 歌い始めの前後はそのままの速さで動かし、母音の伸びている所だけを縮めたり伸ばしたりして、歌い始めを拍に乗せる。似た波形どうしをつなぐ (WSOLA) ので、音の高さと声の質は変わらず、すき間もできない
4. 高さは、歌い始めをそろえても、移るのが遅れたり早まったりする (音をのばしながら動く所には、合わせる子音が無い)。声の波形には触らず、次の工程で声を作り直すときに使う高さの線 (pitch.npy) のほうを直す。
   移り目は物差しの歌に、のばしている所の揺れは、もとの歌のまま (steered)
このあとの声の作り直し (voice_swap.py、Seed-VC) は、言葉を 3 から、高さを 4 から読むので、つなぎ目の細かなざらつきも消える。歌ったあとの声に足す工程は無い。
出力: ../vocal_add_v3/work/fs_<曲>/<名前の終わりの 1 文字を --tail に替えたもの>/{voice.wav, vocal.wav, pitch.npy, score.json, line_up.json (記録)}。物差しは fs_<曲>/<楽譜>/guide.wav
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "vocal_add_v3"
sys.path[:0] = [str(HERE), str(OLD), str(HERE.parents[1] / "server")]
V3 = OLD / "work"
RATE, HOP = 16000, 80                            # 比べるときの標本数と、1 コマ (5 ミリ秒)
TICK = HOP / RATE
REACH = 0.16                                     # 秒。これより大きなずれは探さない (8 分音符 1 つに近づき、となりの文字と取り違える)
MOVE = 0.35                                      # ずれが 1 コマ動くことの罰
APART = 0.3                                      # 秒。これより長く休む所で、行を分けてたどる
SURE = 0.25                                      # 歌い始めの似かたがこれより低い文字は、はっきりしないので、となりの文字のずれから決める
BEFORE, AFTER = 0.07, 0.03                       # 秒。歌い始めの前 (子音) と後は、伸び縮みさせない
PULL = 0.6                                       # 2 つの歌い始めのあいだで、縮めたり伸ばしたりしてよい割合
SMALL = 0.004                                    # 秒。これより小さなずれは動かさない
FRAME, SEARCH = 1024, 240                        # WSOLA の 1 コマと、似た波形を探す幅 (48 kHz の標本数。幅は ±5 ミリ秒)
LATE = 0.025                                     # 秒。これより大きいずれを「ずれている」と数える
SWAY, LEAN, STRAY = 0.4, 0.15, 0.6               # 半音。もとの歌の揺れを残す幅、音ごとの高さの癖を残す幅、物差しからこれより離れたら、歌い分けではなく外れとみて、物差しに従う


class Start(NamedTuple):
    """1 文字の歌い始め。lag = 楽譜より遅れて歌っている秒数。like = 物差しとの似かた (0〜1)。"""
    at: float
    kana: str
    line: int
    lag: float
    like: float


def shape(y: np.ndarray) -> np.ndarray:
    """5 ミリ秒ごとの音の形 (帯ごとの大きさ + その動き)。長さは 1 にそろえる。声の質の違い (帯ごとの、ふだんの大きさ) は引いておく。"""
    import librosa
    from scipy.ndimage import uniform_filter1d
    power = librosa.feature.melspectrogram(y=y, sr=RATE, n_fft=400, hop_length=HOP, n_mels=36, fmin=120, fmax=7600)
    level = np.log(power + 1e-5 * float(np.percentile(power, 99.5)) + 1e-12)
    still = level - uniform_filter1d(level, int(2.0 / TICK), axis=1)
    move = np.zeros_like(level)
    move[:, 3:-3] = level[:, 6:] - level[:, :-6]
    return np.concatenate([0.5 * still, move]).astype(np.float32)


def alike(guide: np.ndarray, sung: np.ndarray, first: int, last: int, reach: int) -> np.ndarray:
    """[コマ first〜last, ずれ −reach〜+reach] の似かた (相関)。前後 25 ミリ秒を合わせて見る。"""
    from scipy.ndimage import uniform_filter1d
    count, width = last - first, 2 * reach + 1
    out = np.zeros((count, width), np.float32)
    size = min(guide.shape[1], sung.shape[1])
    near = 5
    for q in range(-reach, reach + 1):
        a, b = max(first, 0, -q), min(last, size, size - q)
        if b <= a:
            continue
        g, s = guide[:, a:b], sung[:, a + q:b + q]
        cross, one, two = (uniform_filter1d((x).sum(0), 2 * near + 1, mode="nearest") for x in (g * s, g * g, s * s))
        out[a - first:b - first, q + reach] = cross / (np.sqrt(np.maximum(one * two, 0)) + 1e-6)
    return out


def path(like: np.ndarray, move: float = MOVE) -> np.ndarray:
    """似ている所をつなぐ道 (コマごとの、ずれの番号)。1 コマで動けるのは 1 つまで。"""
    count, width = like.shape
    best, back = like[0].copy(), np.zeros((count, width), np.int8)
    for k in range(1, count):
        ways = np.stack([np.concatenate([[-np.inf], best[:-1] - move]), best, np.concatenate([best[1:] - move, [-np.inf]])])
        pick = ways.argmax(0)
        back[k] = pick - 1
        best = ways[pick, np.arange(width)] + like[k]
    at = [int(best.argmax())]
    for k in range(count - 1, 0, -1):
        at.append(at[-1] + int(back[k][at[-1]]))
    return np.array(at[::-1])


def phrases(notes: Sequence[dict], apart: float = APART) -> List[List[dict]]:
    """続けて歌うかたまり。"""
    out: List[List[dict]] = []
    for n in notes:
        if out and n["start"] - out[-1][-1]["end"] <= apart:
            out[-1].append(n)
        else:
            out.append([n])
    return out


def starts_of(score: dict, guide: np.ndarray, sung: np.ndarray, reach: float = REACH) -> List[List[Start]]:
    """かたまりごとの、歌い始めのずれ。guide・sung は shape の結果。"""
    wide, out = int(round(reach / TICK)), []
    for part in phrases(sorted((n for s in score["sections"] for n in s["notes"]), key=lambda n: n["start"])):
        first, last = int((part[0]["start"] - 0.2) / TICK), int((part[-1]["end"] + 0.1) / TICK)
        first, last = max(0, first), min(guide.shape[1], last)
        if last - first < 20:
            continue
        like = alike(guide, sung, first, last, wide)
        way, rows = path(like), []
        for n in part:
            if n["kana"] in ("ー", "っ"):
                continue
            k = int(round(n["start"] / TICK)) - first
            near = slice(max(0, k - 4), min(len(way), k + 9))                     # 母音の頭の前 20〜後 40 ミリ秒
            lags = way[near]
            rows.append(Start(n["start"], n["kana"], n["line"], float((np.median(lags) - wide) * TICK), float(np.mean(like[np.arange(*near.indices(len(way))), lags]))))
        if rows:
            out.append(rows)
    return out


def settled(rows: Sequence[Start]) -> List[float]:
    """かたまりの中の、文字ごとの直す量 (秒)。はっきりしない文字は、となりから決める。"""
    good = [r for r in rows if r.like >= SURE]
    if not good:
        return [0.0] * len(rows)
    lags = np.interp([r.at for r in rows], [r.at for r in good], [r.lag for r in good])
    return [0.0 if abs(x) < SMALL else float(x) for x in lags]


def knots(parts: Sequence[Sequence[Start]], total: float) -> Tuple[np.ndarray, np.ndarray]:
    """できあがりの時刻と、そこに置く元の時刻。歌い始めの前後はそのままの速さで動かし、母音の中で伸び縮みさせる。"""
    out: List[Tuple[float, float]] = [(0.0, 0.0)]
    for rows in parts:
        for k, (r, lag) in enumerate(zip(rows, settled(rows))):
            before = out[-1][1] - out[-1][0]
            begin = max(r.at - BEFORE, out[-1][0] + 0.02)                         # 0.02 = となりの文字が近すぎて、動かす所がほとんど無いとき
            span = begin - out[-1][0]
            if not k:                                                             # 行の頭。前の行の終わりは、できるだけそのままにして、休みの中で移る
                span = min(span, max(0.15, abs(lag - before) / PULL))
                if begin - span > out[-1][0]:
                    out.append((begin - span, begin - span + before))
            lag = before + float(np.clip(lag - before, -PULL * span, PULL * span))
            end = max(begin + 0.01, r.at + AFTER)
            out += [(begin, begin + lag), (end, end + lag)]
    last = out[-1]
    end = max(total, last[0] + 0.01)
    a = np.array([*out, (end, end + last[1] - last[0])])
    keep = np.concatenate([[True], np.diff(a[:, 0]) > 1e-6])
    return a[keep, 0], a[keep, 1]


def warp(y: np.ndarray, sr: int, to: np.ndarray, source: np.ndarray, frame: int = FRAME, search: int = SEARCH) -> np.ndarray:
    """できあがりの時刻 to に、元の時刻 source の音を置く (WSOLA)。似た波形どうしをつなぐので、高さは変わらない。長さは元のまま。"""
    from scipy.signal import fftconvolve
    y, hop, half = np.asarray(y, np.float32), frame // 2, search
    pad = frame + half + 1
    x = np.pad(y, (pad, pad + frame))
    window = (0.5 - 0.5 * np.cos(2 * np.pi * (np.arange(frame) + 0.5) / frame)).astype(np.float32)
    count = len(y) // hop + 2
    out = np.zeros(count * hop + frame, np.float32)
    at = np.interp(np.arange(count) * hop / sr, to, source) * sr
    power = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    chosen = 0
    for k in range(count):
        want = int(round(at[k])) - hop
        want = min(max(want, -frame), len(y))
        natural = chosen + hop                                                    # 前のコマの、そのまま続き
        if k == 0:
            chosen = want
        elif abs(natural - want) <= 1:
            chosen = natural
        else:
            a = x[pad + natural:pad + natural + frame] if 0 <= pad + natural <= len(x) - frame else np.zeros(frame, np.float32)
            low, high = max(-pad, want - half), min(len(x) - pad - frame, want + half)
            area = x[pad + low:pad + high + frame]
            if len(area) < frame or not a.any():
                chosen = want
            else:
                score = fftconvolve(area, a[::-1], mode="valid")
                begin = np.arange(pad + low, pad + low + len(score))
                loud = np.sqrt(np.maximum(power[begin + frame] - power[begin], 0.0)) + 1e-4
                pull = 1.0 - 0.02 * np.abs(np.arange(low, low + len(score)) - want) / half      # 同じくらい似ているなら、ねらいに近いほう
                chosen = low + int(np.argmax(score / loud * pull))
        piece = x[pad + chosen:pad + chosen + frame]
        out[k * hop:k * hop + len(piece)] += piece * window[:len(piece)]
    return out[hop:hop + len(y)]


def gaps(before: np.ndarray, after: np.ndarray, sr: int, to: np.ndarray, source: np.ndarray) -> List[float]:
    """鳴っていた声が、動かしたために 10 dB 以上小さくなった時刻 (秒)。動かした先と、元の場所どうしを比べる (同じ時刻で比べると、動いた分まで途切れに見える)。"""
    hop = sr // 200
    was, now = (10 * np.log10(np.convolve(np.asarray(x, np.float64) ** 2, np.ones(4 * hop) / (4 * hop), "same")[::hop] + 1e-12) for x in (before, after))
    at = np.interp(np.arange(len(now)) * hop / sr, to, source) * sr / hop
    near = np.stack([np.interp(at + d, np.arange(len(was)), was) for d in (-2, -1, 0, 1, 2)]).min(0)          # つなぐ所は ±5 ミリ秒動くので、元の側は、その中でいちばん小さい所
    drop = np.where(near > np.percentile(was, 95) - 22, now - near, 0.0)
    return [round(k * hop / sr, 2) for k in range(len(drop)) if drop[k] < -10 and k == max(0, k - 20) + int(np.argmin(drop[max(0, k - 20):k + 21]))]


def steered(own: np.ndarray, guide: np.ndarray, rate: int = 100) -> np.ndarray:
    """声を作り直すときに使う高さの線 (Hz、0 = 無声)。own = 拍に合わせた声の高さ、guide = 物差しの歌の高さ。物差しの高さに、もとの歌の揺れ (ビブラートなど) と小さな癖だけを乗せる。"""
    from scipy.ndimage import gaussian_filter1d
    n = len(own)
    guide = np.concatenate([guide[:n], np.zeros(max(0, n - len(guide)))])
    known, voiced = np.flatnonzero(guide > 0), own > 0
    if not len(known) or not voiced.any():
        return own.astype(np.float32)
    at = np.arange(n)
    line = np.interp(at, known, 12 * np.log2(guide[known] / 440))                 # 子音のあいだは、前後からつなぐ
    after = np.minimum(np.searchsorted(known, at), len(known) - 1)
    away = np.minimum(np.abs(known[after] - at), np.abs(at - known[np.maximum(after - 1, 0)]))
    mine = np.where(voiced, 12 * np.log2(np.maximum(own, 1.0) / 440), line)
    off = mine - line
    off -= 12 * np.round(off / 12)                                                # 1 オクターブの読み違い
    off = np.where(voiced, off * np.clip((2 * STRAY - np.abs(off)) / STRAY, 0, 1), 0.0)
    slow = gaussian_filter1d(off, 0.1 * rate)
    kept = LEAN * np.tanh(slow / LEAN) + SWAY * np.tanh((off - slow) / SWAY)
    out = np.where(away * 1.0 / rate <= 0.15, line + gaussian_filter1d(kept, 0.01 * rate), mine)      # 物差しが黙っている所 (ほかの行が鳴っている) は、もとのまま
    return np.where(voiced, 440 * 2 ** (out / 12), 0.0).astype(np.float32)


def spread(parts: Sequence[Sequence[Start]]) -> Dict[str, float]:
    """歌い始めのずれのまとめ (ミリ秒と割合)。"""
    v = np.array([r.lag for rows in parts for r in rows if r.like >= SURE]) * 1000
    every = sum(len(rows) for rows in parts)
    if not len(v):
        return {"notes": every, "clear": 0.0}
    return {"notes": every, "clear": round(len(v) / every, 2), "middle": round(float(np.median(v))), "low": round(float(np.percentile(v, 10))), "high": round(float(np.percentile(v, 90))),
            "off": round(float(np.mean(np.abs(v) > LATE * 1000)), 2), "far": round(float(np.mean(np.abs(v) > 50)), 2)}


def lined_up(voice: np.ndarray, sr: int, score: dict, guide: np.ndarray) -> Tuple[np.ndarray, dict]:
    """歌い始めを拍に合わせた声と、その記録。guide = 物差しの歌の形 (shape)。"""
    import librosa
    small = lambda y: librosa.resample(np.asarray(y, np.float32), orig_sr=sr, target_sr=RATE) if sr != RATE else np.asarray(y, np.float32)  # noqa: E731
    before = starts_of(score, guide, shape(small(voice)))
    way = knots(before, len(voice) / sr)
    out = warp(voice, sr, *way)
    after = starts_of(score, guide, shape(small(out)))
    pace = np.diff(way[1]) / np.diff(way[0])
    return out, {"before": spread(before), "after": spread(after), "holes": gaps(voice, out, sr, *way), "pace": [round(float(x), 2) for x in (pace.min(), pace.max())],
                 "left": [[r.kana, round(r.at, 2), round(r.lag * 1000)] for rows in after for r in rows if r.like >= SURE and abs(r.lag) > LATE]}


def guide_of(task: str, score_name: str, steps: int = 6) -> Path:
    """物差しの歌。無いか、楽譜より古ければ、歌声合成に歌わせる (高さや強弱の細かさはいらないので、手早い設定で)。"""
    import soundfile as sf
    folder = V3 / f"fs_{task}" / score_name
    path_, written = folder / "guide.wav", folder / "score.json"
    if not path_.exists() or path_.stat().st_mtime < written.stat().st_mtime:
        import librosa
        import resing
        from core.config import settings
        from diffsinger_engine import DiffSingerVoice
        from sing_guide import reword
        voice, score = DiffSingerVoice(settings.diffsinger_voicebank_dir, settings.diffsinger_vocoder_path, stage_steps={"pitch": steps, "variance": steps}), json.loads(written.read_text(encoding="utf-8"))
        voice._load_dictionary()
        reword(score, voice)
        y = voice.render_song(resing.phrases_of(score), score["duration"], steps=steps, expressiveness=0.8)
        sf.write(str(path_), librosa.resample(np.asarray(y, np.float32), orig_sr=voice.sample_rate, target_sr=RATE), RATE, subtype="PCM_16")
    return path_


def told(name: str, note: dict) -> str:
    was, now = note["before"], note["after"]
    if "middle" not in was or "middle" not in now:
        return f"{name}: 歌い始めを測れませんでした"
    return (f"{name}: 歌い始めのずれ (10/50/90 %) {was['low']:+d}/{was['middle']:+d}/{was['high']:+d} → {now['low']:+d}/{now['middle']:+d}/{now['high']:+d} ms、"
            f"{1000 * LATE:.0f} ms を超える文字 {was['off']:.0%} → {now['off']:.0%} (測れた文字 {now['clear']:.0%})、途切れた所 {len(note['holes'])}")


def main(argv: Optional[Sequence[str]] = None) -> None:
    import shutil
    import soundfile as sf
    import resing
    from f0_track import track
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--score", required=True, help="その声の楽譜 (low_flow など)")
    ap.add_argument("--tail", default="l", help="できた声を置くフォルダの名前の、終わりの 1 文字")
    ap.add_argument("--dry", action="store_true", help="測るだけで、書き出さない")
    a = ap.parse_args(argv)
    guide = guide_of(a.task, a.score)
    look, height = shape(sf.read(str(guide), dtype="float32")[0]), track(guide)[0]
    for name in a.names:
        folder, into = V3 / f"fs_{a.task}" / name, V3 / f"fs_{a.task}" / (name[:-1] + a.tail)
        score = json.loads((folder / "score.json").read_text(encoding="utf-8"))
        voice, sr = sf.read(str(folder / "voice.wav"), dtype="float32", always_2d=True)
        out, note = lined_up(voice.mean(1), sr, score, look)
        print(told(name, note), flush=True)
        if a.dry:
            continue
        into.mkdir(exist_ok=True)
        sf.write(str(into / "voice.wav"), out, sr, subtype="PCM_24")
        mixed = resing.mix_over(out, sr, json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))["instrumental"], 3.0)
        sf.write(str(into / "vocal.wav"), mixed["vocal"].T, resing.MIX_SR, subtype="PCM_24")
        shutil.copy(folder / "score.json", into / "score.json")
        np.save(into / "pitch.npy", steered(track(into / "voice.wav")[0], height))
        (into / "line_up.json").write_text(json.dumps(note, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
