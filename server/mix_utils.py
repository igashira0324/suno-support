"""ミックスの共通処理。元インストを無加工で保つ約束があるので、リミッターやコンプは掛けない。

ピーク対策は「全体を一律に下げる」だけ。ただしサンプル値のピークだけ見ると、D/A や MP3 復号で
サンプル間に現れる真のピーク (true peak) が 0 dBFS を超えてクリップすることがあるため、
4 倍オーバーサンプリングで測った true peak を天井 (既定 -1 dBTP) に収める。
"""
from __future__ import annotations

from typing import Tuple

import numpy as np


def true_peak(audio: np.ndarray, sr: int, oversample: int = 4) -> float:
    """線形値の true peak (サンプルピークとの大きい方)。audio は (channels, samples) か (samples,)。"""
    if audio.size == 0:
        return 0.0
    sample_peak = float(np.max(np.abs(audio)))
    try:
        import librosa
        up = librosa.resample(audio.astype(np.float32), orig_sr=sr, target_sr=sr * oversample)
        return max(sample_peak, float(np.max(np.abs(up))))
    except Exception:  # noqa: BLE001 - リサンプルできなければサンプルピークで代用
        return sample_peak


def limit_true_peak(audio: np.ndarray, sr: int, ceiling_db: float = -1.0) -> Tuple[np.ndarray, float, float]:
    """true peak が天井を超えていたら全体を一律に下げる。(音声, 掛けたゲイン, 元の true peak dBTP) を返す。"""
    peak = true_peak(audio, sr)
    ceiling = 10 ** (ceiling_db / 20.0)
    before_db = 20 * np.log10(peak) if peak > 0 else float("-inf")
    if peak > ceiling:
        gain = ceiling / peak
        return (audio * gain).astype(np.float32), float(gain), float(before_db)
    return audio, 1.0, float(before_db)
