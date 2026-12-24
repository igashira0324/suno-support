"""言葉の途中で声が切れている所を、前の母音を次の音までのばしてつなぐ (レガート)。

    server/venv legato.py ov_xxxxxxxx fl7_piano_1 --out fl7l [--score lead7]

Flash は 1 音ずつ区切って歌うことがあり、「こ・う」「て・ら」のように、言葉の途中で声が途切れる。
切れの直前の母音 (0.2 秒まで) を、高さを変えずに引きのばし、弱まっていく分の音量を戻して、次の音の手前まで続ける。
大きすぎる息継ぎの音は自然な大きさまで下げ (breaths)、小さすぎる行は伴奏に埋もれない大きさまで上げる (lift)。
か・た・ぱ行の前は、発音に要る短い間だけ残す。母音が短すぎて届かないときは、MOST 倍まででのばせる所までのばす。それ以外の所には触らない。
出力: ../vocal_add_v3/work/fs_<ov_…>/<out>/{voice.wav, vocal.wav, score.json, legato.json}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
V3 = HERE.parent / "vocal_add_v3" / "work"
from phrase_check import FALL, STOP, inside_word, loudness, silence  # noqa: E402

KEEP = {**{k: 0.055 for k, v in STOP.items() if v == 0.10}, **{k: 0.035 for k, v in STOP.items() if v == 0.08}}      # 残す間 (秒)
FROM = 0.045                                     # 残す間を除いて、これより長い切れだけをつなぐ (秒)。短い切れまで埋めると、歌の強弱が平らになる
SOURCE, FADE = 0.20, 0.008
MOST = 3.0                                       # 母音をのばす上限 (倍)
LIFT = 16.0                                      # 弱まった母音を持ち上げる上限 (dB)


def stretch(x: np.ndarray, sr: int, n: int) -> np.ndarray:
    """x (モノラル) を、高さを変えずに n サンプルにする。"""
    import pedalboard
    out = pedalboard.time_stretch(x[None], sr, stretch_factor=len(x) / n, pitch_shift_in_semitones=0.0, high_quality=True, transient_mode="smooth",
                                  retain_phase_continuity=True)[0]
    return np.pad(out, (0, max(0, n - len(out))))[:n]


def join(y: np.ndarray, sr: int, score: dict) -> Tuple[np.ndarray, List[dict]]:
    """切れをつないだ歌と、つないだ所の一覧。長さと、つないでいない所の音は変えない。"""
    from scipy.ndimage import gaussian_filter1d
    y, out, done = np.asarray(y, np.float32), np.array(y, np.float32), []
    e = loudness(y, sr)
    notes = [n for s in score["sections"] for n in s["notes"]]
    for p, n in zip(notes, notes[1:]):
        head = n["phonemes"][0]
        if not inside_word(p, n) or STOP.get(head) == 0.15:                     # さ・は行の前は、息の音が続いているので触らない
            continue
        a, b = silence(e, p, n)
        if b - a <= FROM + KEEP.get(head, 0.0):
            continue
        top = float(e[int(p["start"] * 200):max(int(a * 200), int(p["start"] * 200) + 1)].max())
        sung = int(a * 200)                                                     # 実際に声が出始めた所 (楽譜より早いことも遅いこともある)
        while sung > int((p["start"] - 0.08) * 200) and e[sung - 1] > top - FALL:
            sung -= 1
        begin = max(sung / 200 + (0.02 if p["phonemes"][0] in STOP else 0.03), a - SOURCE)       # のばす母音の始まり。子音はのばさない
        i, j = int(begin * sr), int((a + 0.005) * sr)
        k = min(int((b + 0.01 - KEEP.get(head, 0.0)) * sr), i + int(MOST * (j - i)))             # ここまで続ける
        if j - i < int(0.03 * sr) or k - j < int(0.01 * sr):
            continue
        short = k < int((b + 0.01 - KEEP.get(head, 0.0)) * sr) - int(0.01 * sr)
        long = stretch(y[i:j], sr, k - i)
        level = gaussian_filter1d(loudness(long, sr), 2.0)                      # 弱まっていく分を戻す: 初めの大きさから、次の音の入りの大きさへ
        t = np.arange(len(level)) / max(1, len(level) - 1)
        first = float(np.median(level[: max(3, len(level) // 5)]))
        last = first - 6.0 if short else min(first, float(e[int(b * 200) + 2])) - 2.0
        want = first + (last - first) * t ** 2
        gain = np.clip(gaussian_filter1d(want - level, 2.0), 0.0, LIFT)
        long = long * 10 ** (np.interp(np.arange(len(long)) / sr, np.arange(len(gain)) / 200, gain) / 20)
        f = int(FADE * sr)
        up = np.linspace(0, 1, f)
        long[:f] = long[:f] * up + y[i:i + f] * (1 - up)
        tail = int((0.012 if head in KEEP else 0.025) * sr)                     # 終わりは、次の音の入りに重ねる
        down = np.linspace(1, 0, tail) ** 0.5
        keep = y[k - tail:k] * np.linspace(0, 1, tail) ** 0.5
        long[-tail:] = long[-tail:] * down + keep
        out[i:k] = long
        done.append({"line": n["line"], "at": round(b, 2), "kana": p["kana"] + "|" + n["kana"], "gap": round(1000 * (b - a)), "stretch": round((k - i) / (j - i), 2)})
    return out, done


def breaths(y: np.ndarray, sr: int, score: dict, f0: np.ndarray, rate: float, under: float = 15.0) -> Tuple[np.ndarray, int]:
    """歌の無い所の、高さの無い音 (息) を、歌っている所の中央値 − under dB までに抑える。(歌, 抑えた息の数)"""
    from scipy.ndimage import gaussian_filter1d
    e = loudness(y, sr)
    t = np.arange(len(e)) / 200
    singing = np.zeros(len(e), bool)
    for s in score["sections"]:
        for n in s["notes"]:
            early = 0.12 if n["phonemes"] and n["phonemes"][0] in STOP else 0.03       # 子音は、音の頭より前から鳴っている
            singing[max(0, int((n["start"] - early) * 200)):int((n["end"] + 0.05) * 200)] = True
    voiced = np.interp(t, np.arange(len(f0)) / rate, (f0 > 0).astype(float)) > 0.5
    top = float(np.median(e[singing & voiced])) - under
    over = np.where(~singing & ~voiced, np.maximum(0.0, e - top), 0.0)
    loud = np.flatnonzero(np.diff(np.r_[0, (over > 1.0).astype(int)]) == 1)
    cut = np.minimum(gaussian_filter1d(over, 4.0) * 1.15, over + 3.0) * ~(singing & voiced)
    return (y * 10 ** (-np.interp(np.arange(len(y)) / sr, t, gaussian_filter1d(cut, 1.5)) / 20)).astype(np.float32), len(loud)


def lift(y: np.ndarray, sr: int, score: dict, floor: float = 7.0, most: float = 8.0) -> Tuple[np.ndarray, Dict[int, float]]:
    """曲の真ん中の大きさより floor dB を超えて小さい行を、そこまで持ち上げる (最大 most dB)。(歌, {行: 上げた dB})"""
    from scipy.ndimage import gaussian_filter1d
    e = loudness(y, sr)
    lines: Dict[int, list] = {}
    for s in score["sections"]:
        for n in s["notes"]:
            lines.setdefault(n["line"], []).append(n)
    size = {k: float(np.percentile(np.concatenate([e[int(n["start"] * 200):int(n["end"] * 200)] for n in v]), 75)) for k, v in lines.items()}
    middle = float(np.median(list(size.values())))
    up = {k: round(min(most, middle - floor - v), 1) for k, v in size.items() if v < middle - floor - 0.5}
    gain = np.zeros(len(e))
    for k, d in up.items():
        gain[int((lines[k][0]["start"] - 0.15) * 200):int((lines[k][-1]["end"] + 0.25) * 200)] = d
    return (y * 10 ** (np.interp(np.arange(len(y)) / sr, np.arange(len(e)) / 200, gaussian_filter1d(gain, 8.0)) / 20)).astype(np.float32), up


def main() -> None:
    import soundfile as sf
    from f0_track import track
    from ornament import save
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("name")
    ap.add_argument("--out", required=True)
    ap.add_argument("--score", default="")
    a = ap.parse_args()
    base = V3 / f"fs_{a.task}"
    score = json.loads((base / (a.score or a.name) / "score.json").read_text(encoding="utf-8"))
    y, sr = sf.read(str(base / a.name / "voice.wav"), dtype="float32", always_2d=True)
    calm, many = breaths(y.mean(1), sr, score, *track(base / a.name / "voice.wav"))
    calm, up = lift(calm, sr, score)
    joined, done = join(calm, sr, score)
    folder = save(a.task, a.out, joined, sr, score)
    (folder / "legato.json").write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{a.out}: {len(done)} か所をつないだ (いちばん長い切れ {max((d['gap'] for d in done), default=0)} ms、のばし方 {max((d['stretch'] for d in done), default=1)} 倍まで)、大きすぎる息 {many} か所を下げた、小さすぎる行を上げた {up}")


if __name__ == "__main__":
    main()
