"""曲の小節ごとの特徴を並べて見る (構成の検出がどこまで当たるかを、目で確かめるための表)。

    python map_probe.py <audio か ov_xxxxxxxx> [structure.lab]
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
if os.name == "nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))

import librosa  # noqa: E402
import numpy as np  # noqa: E402

from music_key import key_regions, region_at  # noqa: E402

SR, HOP = 22050, 512


def main(path: str, labels: str | None) -> None:
    if path.startswith("ov_"):
        meta = Path(__file__).resolve().parents[2] / "outputs/vocal_overlay" / path / "overlay.json"
        path = json.loads(meta.read_text(encoding="utf-8"))["instrumental_path"]
    y, _ = librosa.load(path, sr=SR, mono=True)
    onset = librosa.onset.onset_strength(y=y, sr=SR, hop_length=HOP)
    tempo, beats = librosa.beat.beat_track(onset_envelope=onset, sr=SR, hop_length=HOP, units="time")
    gap = float(np.median(np.diff(beats)))
    print(f"{len(y) / SR:.1f}s tempo {60 / gap:.2f} beats {len(beats)} first {beats[0]:.2f} "
          f"spread {np.percentile(np.diff(beats), 5):.3f}-{np.percentile(np.diff(beats), 95):.3f}")
    harm = librosa.effects.harmonic(y)
    chroma = librosa.feature.chroma_cqt(y=harm, sr=SR, hop_length=HOP)
    keys = key_regions(chroma, HOP / SR, beats)
    print("keys", [(round(k.start, 1), k.name) for k in keys])
    spec = np.abs(librosa.stft(y, n_fft=2048, hop_length=HOP)) ** 2
    freq = librosa.fft_frequencies(sr=SR, n_fft=2048)
    low = librosa.power_to_db(spec[(freq > 30) & (freq < 150)].sum(0) + 1e-9)
    full = librosa.power_to_db(spec.sum(0) + 1e-9)
    high = librosa.power_to_db(spec[freq > 5000].sum(0) + 1e-9)
    frames = librosa.time_to_frames(beats, sr=SR, hop_length=HOP)
    B = librosa.util.sync(chroma, frames, aggregate=np.median)[:, 1:len(beats)]
    B = B / (np.linalg.norm(B, axis=0) + 1e-9)
    change = np.concatenate([[0], 1 - (B[:, 1:] * B[:, :-1]).sum(0)])
    low_on = librosa.onset.onset_strength(S=librosa.power_to_db(spec[(freq > 30) & (freq < 150)] + 1e-9), sr=SR, hop_length=HOP)
    hit = np.array([low_on[max(0, f - 2):f + 3].max() for f in frames[:len(change)]])
    for p in range(4):
        print("phase", p, "chord change", round(float(change[p::4].mean()), 3), "bass hit", round(float(hit[p::4].mean()), 2))
    p = int(np.argmax([change[q::4].mean() for q in range(4)]))
    bars = beats[p::4]
    marks = []
    if labels:
        marks = [ln.split() for ln in open(labels, encoding="utf-8") if ln.strip()]
    for k, (a, b) in enumerate(zip(bars, bars[1:])):
        fa, fb = int(a * SR / HOP), int(b * SR / HOP)
        name = next((m[-1] for m in marks if float(m[0]) <= a + gap < float(m[1])), "")
        e = full[fa:fb].mean()
        print(f"{k:3d} {a:6.1f} {e:6.1f} low {low[fa:fb].mean():6.1f} high {high[fa:fb].mean():6.1f} "
              f"{region_at(keys, a).name:9s} {name:10s} {'#' * max(0, int(e - full.max() + 45))}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
