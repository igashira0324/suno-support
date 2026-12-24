"""歌の高さ (F0) を RMVPE で読む。モデルは seed-vc に入っているものを使う。track(WAV) → (Hz の列、1 秒あたりの数)。無声は 0。"""
from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RATE = 100


@lru_cache(maxsize=1)
def _model():
    import importlib.util
    import torch
    spec = importlib.util.spec_from_file_location("seed_vc_rmvpe", ROOT / "seed-vc" / "modules" / "rmvpe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    weights = next((ROOT / "seed-vc" / "checkpoints").glob("models--lj1995--VoiceConversionWebUI/snapshots/*/rmvpe.pt"))
    # ほかの処理が GPU を使っているときは CPU で読む (取り合うと、どちらも何倍も遅くなる)
    # Windows の CUDA は、空文字の CUDA_VISIBLE_DEVICES を「指定なし」とみなして GPU を使ってしまうので、ここで見分ける
    hidden = os.environ.get("CUDA_VISIBLE_DEVICES") in ("", "-1")
    free = not hidden and torch.cuda.is_available() and torch.cuda.mem_get_info()[0] > 4e9
    load = torch.load
    torch.load = lambda *a, **k: load(*a, **{"map_location": "cpu", **k})             # 重みは GPU の番号つきで保存されている。GPU を隠した環境でも開けるように
    try:
        return module.RMVPE(str(weights), is_half=False, device="cuda:0" if free else "cpu")
    finally:
        torch.load = load


def track(path, threshold: float = 0.03):
    import librosa
    import numpy as np
    path = Path(path)
    keep_at = path.with_suffix(".f0.npy")                       # 一度読んだものは横に残す
    if threshold == 0.03 and keep_at.exists() and keep_at.stat().st_mtime > path.stat().st_mtime:
        return np.load(keep_at), RATE
    y, _ = librosa.load(str(path), sr=16000, mono=True)
    keep, at = [], 0
    size = 16000 * 30                                           # 30 秒ずつ (長い曲でも GPU のメモリーを使いすぎない)
    while at < len(y):
        piece = y[at:at + size]
        got = _model().infer_from_audio(np.pad(piece, (0, max(0, 1600 - len(piece)))), thred=threshold)
        keep.append(got[: -(-len(piece) // 160)])
        at += size
    out = np.concatenate(keep)
    if threshold == 0.03:
        np.save(keep_at, out)
    return out, RATE


if __name__ == "__main__":
    for name in sys.argv[1:]:
        f0, rate = track(name)
        print(name, len(f0) / rate, "s, voiced", round(float((f0 > 0).mean()), 3))
