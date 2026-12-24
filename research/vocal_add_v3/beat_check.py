"""拍の追跡を曲ごとに確かめる: librosa の追跡 (これまで) と beats.py の格子 (これから)。

    python beat_check.py songs.json [--part 0/3]        songs.json = [[名前, 秒, …, 音声のパス], …]

正解の拍は無いので、曲の中での一貫性を見る。和音はほとんどが小節の頭で変わるので、拍の番号を 4 で割った余りごとに
和音の変わりやすさを足すと、拍を落とさなければ曲の最初から最後まで同じ余りが勝つ。
    lost  = librosa の拍の番号が、格子と比べて飛んだ・増えた回数
    same  = 32 拍ごとの区間のうち、曲全体と同じ余りが勝った割合 (高いほど一貫している)
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
if os.name == "nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))

import librosa  # noqa: E402
import numpy as np  # noqa: E402

import song_map as sm  # noqa: E402
from beats import track  # noqa: E402

SEGMENT = 32


def consistency(chroma: np.ndarray, beats: np.ndarray) -> tuple:
    per = sm._per_beat(chroma, beats, np.median)
    per = per / (np.linalg.norm(per, axis=0) + 1e-9)
    change = np.concatenate([[0.0], 1 - (per[:, 1:] * per[:, :-1]).sum(0)])
    whole = np.array([change[p::4].mean() for p in range(4)])
    wins = []
    for at in range(0, len(change) - SEGMENT + 1, SEGMENT):
        part = change[at:at + SEGMENT]
        if part.mean() > 0.3 * change.mean():
            wins.append(int(np.argmax([part[p::4].mean() for p in range(4)])))
    return float(np.mean([w == int(np.argmax(whole)) for w in wins])) if wins else 0.0, float(whole.max() / whole.mean())


def check(path: str, seconds: float) -> dict:
    y, _ = librosa.load(path, sr=sm.SR, mono=True, duration=min(seconds, 420))
    duration = len(y) / sm.SR
    t0 = time.time()
    raw = librosa.onset.onset_strength(y=y, sr=sm.SR, hop_length=sm.HOP)
    _, old = librosa.beat.beat_track(onset_envelope=raw, sr=sm.SR, hop_length=sm.HOP, units="time")
    t1 = time.time()
    pulse = track(y, sm.SR)
    if pulse is None:
        raise SystemExit("拍が取れません")
    new, tempo, clear = pulse.beats, pulse.tempo, pulse.clear
    t2 = time.time()
    place = np.interp(old, new, np.arange(len(new)))
    steps = np.diff(place)
    offset = place - np.round(place)
    chroma = np.nan_to_num(librosa.feature.chroma_cqt(y=librosa.effects.harmonic(y), sr=sm.SR, hop_length=sm.HOP))
    a, b = consistency(chroma, old), consistency(chroma, new)
    old_tempo = 60 * (len(old) - 1) / (old[-1] - old[0]) if len(old) > 1 else 0.0
    return {"near": old_tempo, "tempo": tempo, "clear": clear,
            "lost": int(round(abs(steps[steps > 1.5] - 1).sum() + (steps < 0.5).sum()) + abs(round(place[-1] - place[0]) - (len(old) - 1))),
            "off_ms": float(np.median(np.abs(offset)) * 60000 / tempo), "half": float((np.abs(offset) > 0.35).mean()),
            "same_old": a[0], "same_new": b[0], "peak_old": a[1], "peak_new": b[1], "sec_old": t1 - t0, "sec_new": t2 - t1,
            "gap_ms": [float(v) for v in np.percentile(np.diff(new) * 1000, [0, 50, 100])]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("songs")
    ap.add_argument("--part", default="0/1")
    a = ap.parse_args()
    part, parts = map(int, a.part.split("/"))
    for i, row in enumerate(json.loads(Path(a.songs).read_text(encoding="utf-8"))):
        if i % parts != part or row[1] > 600:
            continue
        r = check(row[-1], row[1])
        print(f"{row[0]} {row[1]:6.1f}s  {r['near']:6.1f}→{r['tempo']:7.2f} BPM  clear {r['clear']:.2f}  lost {r['lost']:3d}  "
              f"half {r['half']:.2f}  off {r['off_ms']:4.0f} ms  same {r['same_old']:.2f}→{r['same_new']:.2f}  "
              f"peak {r['peak_old']:.2f}→{r['peak_new']:.2f}  gap {r['gap_ms'][0]:.0f}/{r['gap_ms'][1]:.0f}/{r['gap_ms'][2]:.0f}  "
              f"{r['sec_old']:.1f}+{r['sec_new']:.1f}s", flush=True)


if __name__ == "__main__":
    main()
