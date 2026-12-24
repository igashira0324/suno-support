"""作り直した版の音質を、元 (今の G のミックス) と比べる。帯ごとの大きさ・左右の広がり・山の鋭さ・音の立ち上がり。CPU だけ。

    server/venv tone.py ov_xxxxxxxx 名前 [名前 …]        歌っていない所 (前奏・間奏) と歌の区間を別々に出す
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
BANDS = ((20, 120), (120, 500), (500, 2000), (2000, 5000), (5000, 9000), (9000, 14000), (14000, 20000))


def measure(path: Path, spans: list) -> dict:
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    x = np.concatenate([x[int(a * sr):int(b * sr)] for a, b in spans]).T
    mid, side = (x[0] + x[-1]) / 2, (x[0] - x[-1]) / 2
    f = librosa.fft_frequencies(sr=sr, n_fft=2048)
    M, S = (np.abs(librosa.stft(np.ascontiguousarray(y), n_fft=2048)) ** 2 for y in (mid, side))
    level = [10 * np.log10(M[(f >= a) & (f < b)].mean() + S[(f >= a) & (f < b)].mean() + 1e-12) for a, b in BANDS]
    wide = [10 * np.log10((S[(f >= a) & (f < b)].mean() + 1e-12) / (M[(f >= a) & (f < b)].mean() + 1e-12)) for a, b in BANDS]
    rise = librosa.onset.onset_strength(y=mid, sr=sr)
    return {"level": np.array(level), "wide": np.array(wide), "crest": float(20 * np.log10(np.abs(x).max() / np.sqrt((x ** 2).mean()))),
            "attack": float(np.percentile(rise, 95)), "loud": float(20 * np.log10(np.sqrt((x ** 2).mean())))}


def main() -> None:
    task, names = sys.argv[1], sys.argv[2:]
    plan = json.loads((V3 / f"cs_{task}" / "plan.json").read_text(encoding="utf-8"))
    sung = [(s["start"], s["end"]) for s in plan["sections"]]
    edges = [0.0] + [x for s in sung for x in s] + [plan["duration"] - 3]
    free = [(a + 1, b - 1) for a, b in zip(edges[::2], edges[1::2]) if b - a > 6]
    ref = V3 / f"fs_{task}" / "vc_compose" / "mix.wav"
    fmt = lambda v: " ".join(f"{x:+5.1f}" for x in v)  # noqa: E731
    print("帯 (Hz): " + " ".join(f"{a}-{b}" for a, b in BANDS))
    for label, spans in (("歌なし", free), ("歌の区間", sung)):
        base = measure(ref, spans)
        print(f"[{label}] 今の G: 山 {base['crest']:.1f} dB, 立ち上がり {base['attack']:.2f}, 大きさ {base['loud']:.1f} dB, 広がり {fmt(base['wide'])}")
        for name in names:
            m = measure(HERE / "work" / task / name / "render.wav", spans)
            shift = m["loud"] - base["loud"]
            print(f"  {name:44s} 帯の差 {fmt(m['level'] - base['level'] - shift)} | 広がりの差 {fmt(m['wide'] - base['wide'])} | 山 {m['crest']:.1f} 立ち上がり {m['attack']:.2f} 大きさ {shift:+.1f}")


if __name__ == "__main__":
    main()
