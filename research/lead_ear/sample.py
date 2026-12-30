"""読み取った旋律を、はっきりした音で元の曲に重ねて、耳で比べられるようにする (server/venv、CPU)。

  sample.py <棚の番号> <読みの名前> <出すファイル.mp3> [--at 始まり秒] [--long 秒]      読みの名前 = real_read/ の下の名前か、fixed (手で直した旋律)
  sample.py <棚の番号> where <前> <後>                                                2 つの読みがいちばん違う 30 秒を探す"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import synth  # noqa: E402
from look import only_in  # noqa: E402
from real import SHELF, STORE, lab  # noqa: E402

SR = 24000
VOICE = {"wave": "square", "seed": 1, "voices": 1, "spread": 0, "shape": (0.004, 0.25, 0.75, 0.05), "bright": (0.93, 0.8), "close": 0.3, "shake": (5, 0), "breath": 0, "slide": 0.05, "octave": 0, "metal": 0, "ratio": 1}


def tune_of(h: str, name: str) -> list:
    return lab(SHELF / h / "sheetsage" / "melody_full.lab") if name == "fixed" else json.loads((STORE / "real_read" / name / f"{h}.json").read_text(encoding="utf-8"))["tune"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("song")
    ap.add_argument("name")
    ap.add_argument("rest", nargs="+")
    ap.add_argument("--at", type=float, default=0.0)
    ap.add_argument("--long", type=float, default=30.0)
    args = ap.parse_args()
    h = next(f.stem for f in (STORE / "real_wave").glob("*.npy") if f.stem.startswith(args.song))
    if args.name == "where":
        a, b = tune_of(h, args.rest[0]), tune_of(h, args.rest[1])
        differ = np.array(sorted([n[0] for n in only_in(a, b)] + [n[0] for n in only_in(b, a)]))
        counts = [(int(((differ >= s) & (differ < s + args.long)).sum()), s) for s in range(0, int(max(n[1] for n in a)), 2)]
        return print(f"違う音 {len(differ)}。いちばん多い所: " + "、".join(f"{s // 60}:{s % 60:02d} から {c} 音" for c, s in sorted(counts, reverse=True)[:3]))
    from pedalboard.io import AudioFile
    y = np.load(STORE / "real_wave" / f"{h}.npy")[int(args.at * SR):int((args.at + args.long) * SR)].astype(np.float32) / 32768
    lead, rng = np.zeros(len(y), np.float32), np.random.default_rng(0)
    for a, b, p in tune_of(h, args.name):
        k = int((a - args.at) * SR)
        if 0 <= k < len(y):
            one = synth.play(VOICE, p, max(0.05, b - a - 0.02), rng)[:len(y) - k]
            lead[k:k + len(one)] += one
    out = 0.45 * y / (np.abs(y).max() + 1e-9) + 0.4 * lead / (np.abs(lead).max() + 1e-9)
    path = Path(args.rest[0])
    path.parent.mkdir(parents=True, exist_ok=True)
    with AudioFile(str(path), "w", samplerate=SR, num_channels=1, quality=192) as f:
        f.write(out[None])
    print(f"{path} ({len(y) / SR:.0f} 秒)")


if __name__ == "__main__":
    main()
