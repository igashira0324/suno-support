"""ミックスの共通処理。元インストを無加工で保つ約束があるので、伴奏にはリミッターやコンプは掛けない。

歌には掛けてよい: 伴奏に合わせて大きさをゆっくり動かし (ride)、瞬間的な山を抑え (tame_peaks)、伴奏との差を決めて置く (place_voice)。

ピーク対策は「全体を一律に下げる」だけ。ただしサンプル値のピークだけ見ると、D/A や MP3 復号で
サンプル間に現れる真のピーク (true peak) が 0 dBFS を超えてクリップすることがあるため、
4 倍オーバーサンプリングで測った true peak を天井 (既定 -1 dBTP) に収める。
"""
from __future__ import annotations

from typing import Dict, Tuple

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


# ── 歌を伴奏の上に置く ─────────────────────────────────────────────────
# 歌っている区間で、歌を伴奏よりどれだけ上に置くか (標準)。60〜16000 Hz の大きさの差で +3 dB にすると、聞こえの重み
# (A 特性) では +6〜8 dB になり、仕上がっている曲 7 曲の中央値 +6.9 dB とそろう (research/vocal_add_v3/mix_levels.py)。
VOICE_LEVEL_DB = 3.0
VOICE_LEVEL_RANGE = (-6.0, 9.0)


def tame_peaks(voice: np.ndarray, sr: int, above_db: float = 12.0) -> np.ndarray:
    """歌 (チャンネル × サンプル) の瞬間的な山だけを、歌っている所の平均 + above_db までに抑える (前後 25 ms でなめらかに)。
    山が高いままだと、ミックス全体を下げてピークを収めることになり、曲がそのぶん小さくなる。"""
    from scipy.ndimage import convolve1d, minimum_filter1d
    hop = int(0.001 * sr)                                      # 1 ms ごとに下げ幅を決め、あいだは直線でつなぐ
    n = -(-voice.shape[1] // hop)
    blocks = np.pad(voice, ((0, 0), (0, n * hop - voice.shape[1]))).reshape(len(voice), n, hop)
    size, power = np.abs(blocks).max(axis=(0, 2)), (blocks ** 2).mean(axis=(0, 2))
    if size.max(initial=0.0) <= 0:
        return voice
    near = convolve1d(power, np.full(50, 1 / 50))              # 50 ms の平均。30 dB 下までを歌とみなす
    top = 10 ** (above_db / 20) * float(np.sqrt(near[near > near.max() * 1e-3].mean()))
    window = np.hanning(51)
    need = minimum_filter1d(np.minimum(1.0, top / np.maximum(size, 1e-9)), 53)
    gain = convolve1d(need, window / window.sum())
    return (voice * np.interp(np.arange(voice.shape[1]), (np.arange(n) + 0.5) * hop, gain)).astype(voice.dtype)


def ride(voice: np.ndarray, backing: np.ndarray, sr: int, span: float = 4.0, share: float = 0.7) -> np.ndarray:
    """伴奏の厚みに合わせて、歌の大きさをゆっくり上げ下げする倍率 (サンプルごと)。どちらもモノラル。
    曲全体で 1 つの音量だと、伴奏の厚い所で歌が埋もれ、静かな所や終わりのフェードアウトでは歌だけが浮く。
    前後 span 秒の「歌 − 伴奏」の差を、曲の中央値へ share の割合だけ寄せる。行の中の抑揚は変えない。"""
    import librosa
    hop = 1024
    weight = 10 ** (librosa.A_weighting(librosa.fft_frequencies(sr=sr, n_fft=2048)) / 10)[:, None]       # 聞こえの重み
    v, b = (np.sum(np.abs(librosa.stft(x, n_fft=2048, hop_length=hop)) ** 2 * weight, axis=0) for x in (voice, backing))
    singing = v > np.percentile(v, 95) * 1e-2
    window = np.hanning(int(span * sr / hop) | 1)
    near = lambda x: np.convolve(np.where(singing, x, 0.0), window)[len(window) // 2:][:len(x)]  # noqa: E731
    known = near(np.ones(len(v))) > 0.05 * window.sum()
    if not known.any():
        return np.ones(len(voice), np.float32)
    at = np.arange(len(v))
    gap = np.interp(at, at[known], 10 * np.log10((near(v)[known] + 1e-9) / (near(b)[known] + 1e-9)))
    move = np.clip(-share * (gap - np.median(gap[singing])), -12.0, 5.0)
    return (10 ** (np.interp(np.arange(len(voice)), at * hop, move) / 20)).astype(np.float32)


def band_db(x: np.ndarray, sr: int, lo: float, hi: float, mask: np.ndarray) -> float:
    """mask の立っているフレーム (512 サンプルごと) での、lo〜hi Hz の平均の大きさ。"""
    import librosa
    S = np.abs(librosa.stft(x, n_fft=2048, hop_length=512)) ** 2
    f = librosa.fft_frequencies(sr=sr, n_fft=2048)
    band = S[(f >= lo) & (f < hi)].sum(0)[: len(mask)]
    picked = band[mask[: len(band)]]
    return 10 * np.log10((picked.mean() if picked.size else 0.0) + 1e-12)


def place_voice(voice: np.ndarray, backing: np.ndarray, sr: int, level_db: float) -> Tuple[np.ndarray, Dict]:
    """歌 (チャンネル × サンプル) を、歌っている区間で伴奏より level_db だけ大きくなるようにする。伴奏には触らない。
    (大きさを直した歌, 掛けたゲインと 1〜4 kHz での差) を返す。無音の歌はそのまま返す。"""
    import librosa
    under = backing.mean(0)
    voice = tame_peaks(voice * ride(voice.mean(0), under, sr), sr)
    rms = librosa.feature.rms(y=voice.mean(0), frame_length=2048, hop_length=512)[0]
    if rms.max() <= 0:
        return voice, {"vocal_gain_db": 0.0, "word_band_db": 0.0}
    mask = 20 * np.log10(rms + 1e-9) > 20 * np.log10(rms.max()) - 30               # 歌っているフレーム
    gain_db = level_db - (band_db(voice.mean(0), sr, 60, 16000, mask) - band_db(under, sr, 60, 16000, mask))
    voice = voice * np.float32(10 ** (gain_db / 20))
    words = band_db(voice.mean(0), sr, 1000, 4000, mask) - band_db(under, sr, 1000, 4000, mask)
    return voice, {"vocal_gain_db": round(float(gain_db), 2), "word_band_db": round(float(words), 2)}
