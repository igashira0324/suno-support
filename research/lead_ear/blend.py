"""元の AI と、学習した AI の重みを混ぜる (yue2/.venv-sheetsage2、CPU、数秒)。

  blend.py <学習した重み> <割合 0〜1> …                     runs/<名前>/<回数>_b50.safetensors のように書き出す。0.5 = ちょうど半分
  blend.py <重み>,<重み>,… <割合 0〜1> … --name <名前>       別々に学習した重みを平均してから混ぜる → runs/<名前>/mean_b50.safetensors

学習で得たものの一部だけを取り入れ、元の AI が本物の曲でできていたことを残すための、よく使われるやり方。
学習した重みをそのまま使うと本物の曲で悪くなるのに、3 割だけ混ぜると、初めて元の AI を上回った (2026-12-29)。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("weights")
    ap.add_argument("shares", nargs="+", type=float)
    ap.add_argument("--name", default="")
    args = ap.parse_args()
    from safetensors import safe_open
    from safetensors.torch import load_file, save_file

    from ear import KIT
    paths = [Path(p) for p in args.weights.split(",")]
    if len(paths) > 1 and not args.name:
        raise SystemExit("いくつかの重みを平均するときは、--name で名前を付けてください")
    tuned = {k: v.float() for k, v in load_file(str(paths[0])).items()}
    for p in paths[1:]:
        for k, v in load_file(str(p)).items():
            tuned[k] += v.float()
    tuned, base, kinds = {k: v / len(paths) for k, v in tuned.items()}, {}, {k: v.dtype for k, v in load_file(str(paths[0])).items()}
    for f in sorted((KIT / "models/SheetSage2").glob("*.safetensors")):
        with safe_open(str(f), "pt") as kept:
            base.update({k: kept.get_tensor(k) for k in kept.keys() if k in tuned})
    missing = sorted(set(tuned) - set(base))
    assert not missing, missing[:5]
    first = paths[0] if len(paths) == 1 else paths[0].parents[1] / args.name / "mean.safetensors"
    first.parent.mkdir(parents=True, exist_ok=True)
    for share in args.shares:
        out = first.with_name(f"{first.stem}_b{round(100 * share):02d}.safetensors")
        save_file({k: (base[k].float() + share * (tuned[k] - base[k].float())).to(kinds[k]).contiguous() for k in tuned}, str(out))
        print(out)


if __name__ == "__main__":
    main()
