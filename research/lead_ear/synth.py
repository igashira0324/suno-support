"""ダンス曲で使うシンセと太鼓を、数式だけで鳴らす。練習曲 (band.py) の楽器に使う。

  patch(rng, kind) → 音色 (dict)          kind = lead (主旋律) / pluck (はじく音) / pad (のばす和音) / bass
  play(patch, 高さ, 秒, rng, slide=None)  → 24 kHz のモノラル。slide = 前の音の高さ (そこから滑る)
  kick / clap / hat (rng)                 → 太鼓 1 発

同じ音色でも、波の形・重ねる数・ずらす幅・明るさの動きを毎回変える。音色の幅が広いほど、本物の曲でも通じる (arXiv 2610.11197)。"""
from __future__ import annotations

import functools

import numpy as np

SR = 24000
SIZE = 2048                                                       # 波 1 周ぶんの点の数
NAMES = ("saw", "square", "pulse", "triangle", "sine", "organ", "wild", "vowel")


@functools.lru_cache(maxsize=512)
def cycle(name: str, seed: int, harmonics: int, bright: float) -> np.ndarray:
    """倍音を harmonics 個まで足した、波 1 周ぶん。bright = 高い倍音の残り方 (1 がそのまま、小さいほど丸い)"""
    n = np.arange(1, harmonics + 1, dtype=np.float64)
    rng = np.random.default_rng(seed)
    level = {"saw": 1 / n, "square": (n % 2) / n, "pulse": np.sin(np.pi * n * (0.12 + 0.3 * rng.random())) / n, "triangle": (n % 2) / n ** 2, "sine": (n == 1) * 1.0,
             "organ": np.isin(n, (1, 2, 3, 4, 6, 8)) * rng.uniform(0.2, 1, len(n)), "wild": rng.uniform(0.05, 1, len(n)) / n ** rng.uniform(0.5, 1.3),
             "vowel": np.exp(-((n - rng.uniform(2, 4)) / 1.5) ** 2) + 0.5 * np.exp(-((n - rng.uniform(6, 10)) / 2) ** 2) + 0.3 / n}[name]
    level = level * bright ** (n - 1)
    spec = np.zeros(SIZE // 2 + 1, complex)
    spec[1:len(n) + 1] = level * np.exp(1j * (rng.uniform(0, 2 * np.pi, len(n)) if name in ("wild", "organ", "vowel") else -np.pi / 2))
    out = np.fft.irfft(spec, SIZE)
    return (out / (np.sqrt((out ** 2).mean()) + 1e-9)).astype(np.float32)


def patch(rng, kind: str) -> dict:
    pick = lambda a, b: float(rng.uniform(a, b))  # noqa: E731
    wave = str(rng.choice(NAMES, p={"lead": (.38, .14, .1, .06, .05, .05, .14, .08), "pluck": (.36, .16, .1, .1, .08, .04, .12, .04), "pad": (.4, .08, .08, .1, .06, .08, .12, .08), "bass": (.35, .25, .1, .1, .15, 0, .05, 0)}[kind]))
    voices = int(rng.choice((1, 2, 3, 5, 7, 9), p={"lead": (.22, .12, .16, .16, .24, .1), "pluck": (.35, .2, .2, .15, .1, 0), "pad": (.05, .15, .2, .25, .25, .1), "bass": (.7, .2, .1, 0, 0, 0)}[kind]))
    shape = {"lead": (pick(0.002, 0.05), pick(0.1, 0.6), pick(0.45, 1), pick(0.03, 0.35)), "pluck": (0.002, pick(0.08, 0.5), pick(0, 0.12), pick(0.03, 0.3)),
             "pad": (pick(0.02, 0.4), pick(0.3, 1), pick(0.7, 1), pick(0.1, 0.7)), "bass": (0.003, pick(0.1, 0.5), pick(0.4, 1), pick(0.02, 0.1))}[kind]
    return {"wave": wave, "seed": int(rng.integers(1 << 30)), "voices": voices, "spread": pick(4, 32), "shape": shape, "bright": (pick(0.8, 1), pick(0.55, 0.99)), "close": pick(0.05, 0.8),
            "shake": (pick(4.5, 6.5), pick(0, 35) if rng.random() < 0.4 else 0.0), "breath": pick(0, 0.08) if rng.random() < 0.2 else 0.0, "slide": pick(0.03, 0.14),
            "octave": pick(0.15, 0.7) if rng.random() < {"lead": 0.3, "pluck": 0.2, "pad": 0.1, "bass": 0.3}[kind] else 0.0, "metal": pick(0.5, 4) if rng.random() < 0.12 else 0.0, "ratio": float(rng.choice((1, 2, 3, 4, 7)))}


def play(p: dict, key: float, held: float, rng, slide: float | None = None) -> np.ndarray:
    attack, decay, sustain, release = p["shape"]
    count = int((held + release) * SR)
    t = np.arange(count, dtype=np.float32) / SR
    pitch = np.full(count, float(key), np.float32)
    if slide is not None:
        pitch += (slide - key) * np.exp(-t / p["slide"] * 3)
    if p["shake"][1]:
        pitch += p["shake"][1] / 100 * np.sin(2 * np.pi * p["shake"][0] * t) * np.clip((t - 0.15) / 0.3, 0, 1)
    hz = 440 * 2 ** ((pitch - 69) / 12)
    top = max(1, int(0.46 * SR / float(hz.max()) / 1.02))
    out = np.zeros(count, np.float32)
    phase = np.cumsum(hz, dtype=np.float64) / SR
    if p["metal"]:                                                 # FM: 鐘や、金属のような音
        out += np.sin(2 * np.pi * phase + p["metal"] * np.exp(-t / 0.4) * np.sin(2 * np.pi * phase * p["ratio"])).astype(np.float32) * 1.4
    else:
        mix = np.exp(-t / p["close"])
        for octave, loud in ((1.0, 1.0),) + (((0.5, p["octave"]),) if p["octave"] else ()):
            rich, dull = (cycle(p["wave"], p["seed"], min(max(1, int(top / octave)), 400), b) for b in p["bright"])
            for v in range(p["voices"]):
                off = 0.0 if p["voices"] == 1 else (2 * v / (p["voices"] - 1) - 1) * p["spread"]
                at = ((phase * octave * 2 ** (off / 1200) + rng.random()) % 1.0 * SIZE).astype(np.int32) & (SIZE - 1)
                out += (rich[at] * mix + dull[at] * (1 - mix)) * loud
        out /= np.sqrt(p["voices"])
    if p["breath"]:
        out += rng.standard_normal(count).astype(np.float32) * p["breath"] * 3
    loud = np.minimum(t / attack, 1) * (sustain + (1 - sustain) * np.exp(-np.maximum(t - attack, 0) / decay * 3))
    return out * loud * np.exp(-np.maximum(t - held, 0) / release * 6).astype(np.float32) * 0.2


def noise(rng, seconds: float, low: float, high: float) -> np.ndarray:
    n = int(seconds * SR)
    spec = np.fft.rfft(rng.standard_normal(n))
    hz = np.fft.rfftfreq(n, 1 / SR)
    return np.fft.irfft(spec * ((hz > low) & (hz < high)), n).astype(np.float32)


def kick(rng) -> np.ndarray:
    t = np.arange(int(0.45 * SR), dtype=np.float32) / SR
    low, high = rng.uniform(42, 60), rng.uniform(110, 320)
    body = np.sin(2 * np.pi * np.cumsum(low + (high - low) * np.exp(-t / rng.uniform(0.012, 0.04))) / SR) * np.exp(-t / rng.uniform(0.08, 0.2))
    click = noise(rng, 0.45, 1500, 9000) * np.exp(-t / 0.004) * rng.uniform(0, 0.6)
    return np.tanh((body + click) * rng.uniform(1, 2.5)).astype(np.float32)


def clap(rng) -> np.ndarray:
    n = int(0.3 * SR)
    t = np.arange(n, dtype=np.float32) / SR
    out = noise(rng, 0.3, rng.uniform(500, 1500), rng.uniform(5000, 11000)) * np.exp(-t / rng.uniform(0.04, 0.12))
    if rng.random() < 0.5:                                         # スネアの胴の音
        out += 0.6 * np.sin(2 * np.pi * rng.uniform(160, 240) * t) * np.exp(-t / 0.05)
    return (out * rng.uniform(0.5, 1)).astype(np.float32)


def hat(rng, open_: bool = False) -> np.ndarray:
    seconds = 0.25 if open_ else 0.08
    n = int(seconds * SR)
    return noise(rng, seconds, rng.uniform(5000, 8000), 11900) * np.exp(-np.arange(n, dtype=np.float32) / SR / (0.08 if open_ else 0.018)) * 0.6
