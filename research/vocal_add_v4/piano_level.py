"""主旋律を弾いている楽器の音の強さを、16 分ごと・高さごとに直接測る。採譜 (SheetSage2) と打鍵の読み取り (basic-pitch) が食い違うときの、確かめに使う。

どちらの読み取りも、のばしている音の上に新しい音が重なる所や、半音ちがいを取り違えることがある。
「この高さは、この瞬間に鳴り始めたか」だけなら、その周波数の強さを前後で比べれば分かる。CPU で 10 秒ほど、結果は残しておく。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

LOW, HIGH, SR = 58, 97, 22050


class Sound:
    """level[u, p] = 鳴り始めから 0.12 秒の強さ (dB)、rise[u, p] = 直前の 0.09 秒と比べた立ち上がり (dB)。基音と 2 倍音の合計。"""

    def __init__(self, level: np.ndarray, rise: np.ndarray, first: int, low: int = LOW, band: tuple = (74, 90)):
        """low = 列 0 の高さ、band = 主旋律のある高さ。band の中でいちばん強い音と比べる。"""
        self.level, self.rise, self.first, self.low = level, rise, first, low
        self.top = level[:, band[0] - low:band[1] - low].max(1)
        self.floor = float(np.median(self.top)) - 20                                # これより静かな所は、弾いていない

    def look(self, u: int, p: int) -> tuple:
        """その 16 分に、その高さを弾き始めたか。返すのは (立ち上がり dB、いちばん強い音との差 dB)。弾いた音なら +8 以上か、差が 0 に近い。"""
        k = u - self.first
        q = p - self.low
        if not (0 <= k < len(self.level) and 0 <= q < self.level.shape[1]) or self.level[k, q] < self.floor:
            return -30.0, -30.0
        return float(self.rise[k, q]), float(min(0.0, self.level[k, q] - self.top[k]))


def measure(stem, seconds: np.ndarray, low: int = LOW, high: int = HIGH) -> tuple:
    """(強さ, 立ち上がり)。stem = 音のファイルか、SR でモノラルの波形。seconds = 16 分ごとの、打鍵の時刻。low〜high = 測る高さ。"""
    import librosa
    y = stem if isinstance(stem, np.ndarray) else librosa.load(str(stem), sr=SR, mono=True)[0]

    def strength(shift: float, length: float) -> np.ndarray:
        n = int(length * SR)
        w, t = np.hanning(n), np.arange(n) / SR
        hz = 440 * 2 ** ((np.arange(low, high) - 69) / 12)
        waves = np.stack([np.exp(-2j * np.pi * k * hz * 2 ** (c / 1200) * t[:, None]) * w[:, None] for k in (1, 2) for c in (-10, 2, 14)]) / w.sum()
        out = []
        for block in np.array_split(seconds, max(1, len(seconds) // 200)):
            i = ((block + shift) * SR).astype(int)[:, None] + np.arange(n)
            x = np.where((i >= 0) & (i < len(y)), y[np.clip(i, 0, len(y) - 1)], 0.0)
            got = np.abs(np.einsum("sn,vnp->svp", x, waves, optimize=True)) ** 2
            out.append(got[:, :3].max(1) + got[:, 3:].max(1))
        return 10 * np.log10(np.concatenate(out) + 1e-12)
    after = strength(0.02, 0.12)
    return after, strength(0.02, 0.09) - strength(-0.10, 0.09)


def sound_of(stem: Path, keep: Path, seconds: np.ndarray, first: int, band: tuple = (74, 90)) -> Sound:
    low, high = min(LOW, band[0] - 14), max(HIGH, band[1] + 7)
    if keep.exists() and keep.stat().st_mtime > stem.stat().st_mtime:
        old = np.load(keep)
        if len(old["seconds"]) == len(seconds) and np.allclose(old["seconds"], seconds, atol=1e-3) and old["level"].shape[1] == high - low:
            return Sound(old["level"], old["rise"], first, low, band)
    level, rise = measure(stem, seconds, low, high)
    np.savez(keep, level=level.astype(np.float32), rise=rise.astype(np.float32), seconds=seconds)
    return Sound(level, rise, first, low, band)
