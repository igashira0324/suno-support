"""練習曲をまとめて作る (server/venv、CPU だけ)。

  make.py <組の名前> <曲の数> [--from 番号] [--style dance] [--shelf 0.5] [--share i/n]

出すのは <置き場所>/<組>/00000.npy (24 kHz、16 ビット) と 00000.json (答え)。同じ番号なら、いつ作っても同じ曲になる。
手元の採譜を混ぜる割合が --shelf。答え合わせに使う曲 (KEEP_OUT) の採譜は、練習に混ぜない。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import band  # noqa: E402
import tunes  # noqa: E402
from sf2 import Font  # noqa: E402
from tunes import KEEP_OUT  # noqa: E402

ROOT = HERE.parents[1]
STORE = Path("F:/AItool-cache/lead_ear")
SHELF = ROOT / "research/vocal_add_v4/work/_heard"
SOUNDFONT = ROOT / "server/venv/Lib/site-packages/pretty_midi/TimGM6mb.sf2"


def shelf() -> list:
    seen, out = set(), []
    for folder in sorted(SHELF.iterdir()):
        song = tunes.read_shelf(folder) if folder.is_dir() and folder.name not in KEEP_OUT else None
        if song and len(song["tune"]) not in seen:                  # 同じ曲の 2 つめは使わない
            seen.add(len(song["tune"]))
            out.append(song)
    return out


def one(seed: int, songs: list, share: float, style: str = "") -> tuple[np.ndarray, dict]:
    rng = np.random.default_rng(seed)
    calm = rng.random() < 0.75                                     # 歌える旋律の曲 (飾りや分散和音を大きく入れる) と、速い旋律の曲 (飾りは小さく)
    song = tunes.mashup(rng, songs, calm) if songs and rng.random() < share else tunes.invent(rng, calm)
    return band.render({**song, "calm": calm}, rng, style)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("count", type=int)
    ap.add_argument("--from", dest="first", type=int, default=0)
    ap.add_argument("--style", default="")
    ap.add_argument("--shelf", type=float, default=0.5)
    ap.add_argument("--share", default="0/1", help="i/n: n 個に分けて同時に作るときの、i 番目")
    args = ap.parse_args()
    band.FONT = Font(SOUNDFONT)
    songs, out, began = shelf(), STORE / args.name, time.time()
    out.mkdir(parents=True, exist_ok=True)
    k, n = map(int, args.share.split("/"))
    base = sum(ord(c) * 131 ** i for i, c in enumerate(args.name)) % 10 ** 6 * 10 ** 6
    for number in range(args.first, args.first + args.count):
        if number % n == k and not (out / f"{number:05d}.json").exists():
            y, info = one(base + number, songs, args.shelf, args.style)
            np.save(out / f"{number:05d}.npy", (y * 32767).astype(np.int16))
            (out / f"{number:05d}.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    print(f"{args.name}: {args.count} 曲 ({time.time() - began:.0f} 秒)")


if __name__ == "__main__":
    main()
