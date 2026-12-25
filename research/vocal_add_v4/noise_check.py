"""歌に混じった雑音 (「ジー」「サー」) が、どれだけあるかを測る。CPU だけ、1 曲 2 秒ほど。

    server/venv noise_check.py ov_xxxxxxxx 版の名前 [版の名前 …]

声が出ている所では、音は倍音 (高さの整数倍) に集まり、倍音と倍音の間は静か。雑音が混じると、間が埋まる。
10 ミリ秒ごとに「間の音 ÷ 倍音の音」を測り (0 dB = 雑音だけ)、曲のまん中の値と、3〜6 kHz で −6 dB を超えたまま 0.2 秒以上続く時間の割合を出す。
仕上がっている 5 曲のうち 4 曲は、3〜6 kHz が −10〜−12 dB、目立つ時間が 8〜16 % (残りの 1 曲は、伴奏が分離しきれず −2 dB)。
buzz_check.py の「山と谷の差は小さいほど人に近い」だけを見ていると、雑音の多い声ほど良く見える。必ずこちらと並べて見る。
"""
from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
HOP, LIMIT, LAST = 0.01, -6.0, 0.20                # 秒、dB、秒
BANDS = ((1000, 3000), (3000, 6000), (6000, 9000))


def powers(y: np.ndarray, sr: int, f0: np.ndarray, rate: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(コマ, 帯) ごとの、倍音の間の音と倍音の音 (強さ。声の無い所は NaN) と、コマごとの声の大きさ (dB)。"""
    size = 2048 if sr > 30000 else 1024
    window, freq = np.hanning(size), np.fft.rfftfreq(4 * size, 1 / sr)
    n = int(len(y) / sr / HOP)
    gap, tone, level = np.full((n, len(BANDS)), np.nan), np.full((n, len(BANDS)), np.nan), np.full(n, -120.0)
    frames = np.arange(n) * HOP
    at, hz = (frames * sr).astype(int) - size // 2, f0[np.minimum(len(f0) - 1, (frames * rate).astype(int))]
    live = np.flatnonzero((hz > 0) & (at >= 0) & (at + size <= len(y)))
    keep = [slice(*np.searchsorted(freq, band)) for band in BANDS]
    for part in np.array_split(live, len(live) // 400 + 1):                     # 4 秒ぶんずつ、まとめて計算する
        x = y[at[part][:, None] + np.arange(size)]
        level[part] = 10 * np.log10((x.astype(np.float64) ** 2).mean(1) + 1e-12)
        power = np.abs(np.fft.rfft(x * window, 4 * size, axis=1)) ** 2
        for b, k in enumerate(keep):
            away = freq[k] / hz[part][:, None]
            away = np.abs(away - np.round(away))
            for out, where in ((gap, away > 0.38), (tone, away < 0.12)):
                out[part, b] = (power[:, k] * where).sum(1) / np.maximum(1, where.sum(1))
    return gap, tone, level


def between(y: np.ndarray, sr: int, f0: np.ndarray, rate: float) -> np.ndarray:
    """(コマ, 帯) ごとの、倍音の間の音 ÷ 倍音の音 (dB)。声の無い所と、声のとても小さい所は NaN。"""
    gap, tone, level = powers(y, sr, f0, rate)
    out = 10 * np.log10((gap + 1e-14) / (tone + 1e-14))
    out[level < np.percentile(level[level > -120], 95) - 25] = np.nan
    return out


def spots(ratio: np.ndarray) -> List[Tuple[float, float]]:
    """雑音が続く所 [(始まり, 終わり) 秒]。0.05 秒までの途切れはつなげる。"""
    from scipy.ndimage import median_filter
    x = median_filter(np.nan_to_num(ratio, nan=-60.0), 5)
    edge = np.flatnonzero(np.diff(np.r_[0, x > LIMIT, 0]))
    runs: List[list] = []
    for a, b in zip(edge[::2], edge[1::2]):
        if runs and a - runs[-1][1] <= 0.05 / HOP:
            runs[-1][1] = b
        else:
            runs.append([a, b])
    return [(round(a * HOP, 2), round(b * HOP, 2)) for a, b in runs if (b - a) * HOP >= LAST]


def share_by_line(path: Path, lines: Dict[int, list]) -> Dict[int, float]:
    """行ごとの、雑音が目立つ時間の割合 (0〜1)。lines = {行: 楽譜の音}"""
    import soundfile as sf
    from f0_track import track
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    ratio = between(y.mean(1), sr, *track(path))[:, 1]
    loud, noisy = np.isfinite(ratio), np.zeros(len(ratio), bool)
    for a, b in spots(ratio):
        noisy[int(round(a / HOP)):int(round(b / HOP))] = True
    out = {}
    for line, notes in lines.items():
        at = slice(int(min(n["start"] for n in notes) / HOP), int(max(n["end"] for n in notes) / HOP) + 1)
        out[line] = float((noisy & loud)[at].sum() / max(1, loud[at].sum()))
    return out


def main() -> None:
    import soundfile as sf
    from f0_track import track
    from follow_check import voice_path
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--band", type=int, default=1, help="雑音の続く所を探す帯 (0 = 1〜3 kHz、1 = 3〜6 kHz、2 = 6〜9 kHz)")
    ap.add_argument("--where", action="store_true", help="目立つ所の時刻も並べる")
    a = ap.parse_args()
    for name in a.names:
        path = voice_path(a.task, name)
        y, sr = sf.read(str(path), dtype="float32", always_2d=True)
        ratio = between(y.mean(1), sr, *track(path))
        found = spots(ratio[:, a.band])
        middle = " ".join(f"{x:6.1f}" for x in np.nanmedian(ratio, 0))
        share = sum(q - p for p, q in found) / max(HOP, HOP * np.isfinite(ratio[:, a.band]).sum())
        print(f"{name:16s} 澄み具合 (1〜3 / 3〜6 / 6〜9 kHz) {middle} dB   雑音が目立つ時間 {share:4.0%} ({len(found)} か所)" + ("  " + " ".join(f"{p:.1f}〜{q:.1f}" for p, q in found) if a.where else ""))


if __name__ == "__main__":
    main()
