"""練習曲を採譜の AI に聴かせ、聴き取った中身をしまう (yue2/.venv-sheetsage2、GPU)。学習は、ここから先の「書く」部分だけで行う。

  cache.py <組の名前,…> [--drop] [--limit 曲の数]      1 曲 7.7 MB。--drop = 終わった曲の波形を消す"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]
import ear  # noqa: E402

STORE = Path("F:/AItool-cache/lead_ear")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("--drop", action="store_true")
    ap.add_argument("--limit", type=int, default=10 ** 6)
    args = ap.parse_args()
    from gpu_turn import Lease
    todo = [f for name in args.name.split(",") for f in sorted((STORE / name).glob("?????.npy"))[:args.limit] if not f.with_suffix(".mem.npy").exists()]
    with Lease(purpose="採譜の学習 (lead_ear)"):
        model, began = ear.load(), time.time()
        for k, f in enumerate(todo):
            memory = ear.listen(model, [np.load(f) / 32768])[0].cpu().numpy()
            part = f.with_suffix(".part.npy")
            np.save(part, memory)
            part.replace(f.with_suffix(".mem.npy"))
            if args.drop:
                f.unlink()
            if k % 100 == 99 or k == len(todo) - 1:
                print(f"{k + 1}/{len(todo)} {time.time() - began:.0f} 秒", flush=True)


if __name__ == "__main__":
    main()
