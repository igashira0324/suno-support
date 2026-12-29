# SPDX-License-Identifier: GPL-3.0-only
# Seed-VC (https://github.com/Plachtaa/seed-vc、GPL-3.0) のプログラムを読み込み、同じプロセスの中で動かす。全文は LICENSES/GPL-3.0-only.txt、一覧は THIRD_PARTY.md
"""声の変換 (Seed-VC) を、モデルを 1 回だけ読み込んで続けて行う。voice_swap.py が呼ぶ。

    server/venv voice_batch.py --steps 50 --job short.wav like.wav <出力フォルダ> [--job …]      (作業フォルダは seed-vc)

seed-vc/inference.py をそのまま使い、中身は変えない。変えるのは次の 3 つと、終わりの 1 つだけ。
- 続けて何本も変換するときは、2 本目から読み込み (約 17 秒) をしない
- 変換の網を、同じ計算のまま速くする (seed_speed.py)
- 言葉と高さの特徴を、声と同じ時刻に並べる (on_time)。もとのままだと、曲の終わりへ行くほど早く歌う (15〜20 ms)
--job の出力フォルダに pitch.npy (Hz、1 秒に 100 個、0 = 無声) があれば、歌の高さは、声から読む代わりに、それを使う (Heights。line_up.py が、拍に合わせて直した線)
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import numpy as np

import frame_times
from seed_speed import speed_up

sys.path.insert(0, os.getcwd())                                    # seed-vc の部品 (modules) を読むため


def on_time(regulator, hop: float) -> None:
    """言葉と高さの特徴を、声のコマの時刻で選んでから渡す (わけは frame_times.py)。"""
    import torch
    forward = regulator.forward

    def aligned(x, ylens=None, n_quantizers=None, f0=None):
        count = int(ylens.max())
        pick = lambda y, rate: y[:, torch.from_numpy(frame_times.nearest(count, hop, rate, y.shape[1])).to(y.device)]  # noqa: E731
        return forward(pick(x, frame_times.WORDS), ylens=ylens, n_quantizers=n_quantizers, f0=None if f0 is None else pick(f0, frame_times.PITCH))

    regulator.forward = aligned


class Heights:
    """高さの読み取り。1 本の変換で、お手本、歌の順に 2 回呼ばれる。歌のほうは、渡された線があればそれを使う。"""

    def __init__(self, read):
        self.read, self.line, self.turn = read, None, 0

    def start(self, folder: str) -> None:
        path = os.path.join(folder, "pitch.npy")
        self.line, self.turn = np.load(path) if os.path.exists(path) else None, 0

    def __call__(self, wave, thred: float = 0.03):
        self.turn += 1
        got = self.read(wave, thred=thred)
        if self.turn != 2 or self.line is None:
            return got
        if abs(len(got) - len(self.line)) > 3:
            raise SystemExit(f"高さの線の長さが、歌と合いません ({len(self.line)} / {len(got)})")
        return np.pad(self.line, (0, max(0, len(got) - len(self.line))))[:len(got)].astype(got.dtype)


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
            model, words, heights, *rest = load(args)
            kept.append((model, words, Heights(heights), *rest))
            if os.environ.get("VOICE_ON_TIME") != "0":
                model, *_, shape = kept[0]
                on_time(model.length_regulator, shape["hop_size"] / shape["sampling_rate"])
        inference.fp16 = args.fp16
        kept[0][2].start(args.output)
        return kept[0]

    inference.load_models = once
    for source, target, output in a.job:
        began = time.time()
        inference.main(argparse.Namespace(source=source, target=target, output=output, diffusion_steps=a.steps, length_adjust=1.0, inference_cfg_rate=0.7,
                                          f0_condition=True, auto_f0_adjust=False, semi_tone_shift=0, checkpoint=None, config=None, fp16=True))
        print(f"変換 {time.time() - began:.0f}s: {output}", flush=True)


if __name__ == "__main__":
    main()
