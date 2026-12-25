# SPDX-License-Identifier: GPL-3.0-only
# Seed-VC (https://github.com/Plachtaa/seed-vc、GPL-3.0) のプログラムを読み込み、同じプロセスの中で動かす。全文は LICENSES/GPL-3.0-only.txt、一覧は THIRD_PARTY.md
"""声の変換 (Seed-VC) を、モデルを 1 回だけ読み込んで続けて行う。voice_swap.py が呼ぶ。

    server/venv voice_batch.py --steps 50 --job short.wav like.wav <出力フォルダ> [--job …]      (作業フォルダは seed-vc)

seed-vc/inference.py をそのまま使い、中身は変えない。変えるのは次の 2 つだけ。
- 続けて何本も変換するときは、2 本目から読み込み (約 17 秒) をしない
- 変換の網を、同じ計算のまま速くする (seed_speed.py)
"""
from __future__ import annotations

import argparse
import os
import sys
import time

from seed_speed import speed_up

sys.path.insert(0, os.getcwd())                                    # seed-vc の部品 (modules) を読むため


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=50)
    ap.add_argument("--job", nargs=3, action="append", required=True, metavar=("歌", "お手本", "出力フォルダ"))
    a = ap.parse_args()
    import inference
    from modules import diffusion_transformer
    speed_up(diffusion_transformer)
    load, kept = inference.load_models, []

    def once(args):
        if not kept:
            kept.append(load(args))
        inference.fp16 = args.fp16
        return kept[0]

    inference.load_models = once
    for source, target, output in a.job:
        began = time.time()
        inference.main(argparse.Namespace(source=source, target=target, output=output, diffusion_steps=a.steps, length_adjust=1.0, inference_cfg_rate=0.7,
                                          f0_condition=True, auto_f0_adjust=False, semi_tone_shift=0, checkpoint=None, config=None, fp16=True))
        print(f"変換 {time.time() - began:.0f}s: {output}", flush=True)


if __name__ == "__main__":
    main()
