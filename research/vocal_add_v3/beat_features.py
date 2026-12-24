"""拍の判定を試すための特徴を曲ごとに保存する。 python beat_features.py songs.json 出力先 [--part 0/3]"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
if os.name == "nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
import librosa  # noqa: E402
import numpy as np  # noqa: E402

SR, HOP = 22050, 256
BANDS = [(30, 150), (150, 600), (600, 2500), (2500, 11000)]

ap = argparse.ArgumentParser()
ap.add_argument("songs"), ap.add_argument("out"), ap.add_argument("--part", default="0/1")
a = ap.parse_args()
part, parts = map(int, a.part.split("/"))
Path(a.out).mkdir(parents=True, exist_ok=True)
for i, row in enumerate(json.loads(Path(a.songs).read_text(encoding="utf-8"))):
    target = Path(a.out) / f"{row[0]}.npz"
    if i % parts != part or row[1] > 600 or target.exists():
        continue
    y, _ = librosa.load(row[-1], sr=SR, mono=True, duration=300)
    raw = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP)
    power = np.abs(librosa.stft(y, n_fft=1024, hop_length=HOP)) ** 2
    freq = librosa.fft_frequencies(sr=SR, n_fft=1024)
    bands = np.stack([power[(freq >= lo) & (freq < hi)].sum(0) for lo, hi in BANDS])
    chroma = librosa.feature.chroma_cqt(y=librosa.effects.harmonic(y), sr=SR, hop_length=512)
    old = float(librosa.feature.tempo(y=y, sr=SR, hop_length=512)[0])
    np.savez_compressed(target, raw=raw, bands=bands, chroma=chroma, duration=len(y) / SR, old=old)
    print(row[0], round(len(y) / SR, 1), flush=True)
