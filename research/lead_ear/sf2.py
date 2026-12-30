"""SoundFont 2 (.sf2) の音を、numpy だけで鳴らす。練習曲 (band.py) の楽器に使う。

  Font(path).note(番号, 高さ, 秒, 強さ) → 24 kHz のモノラル。番号は General MIDI (0〜127)、太鼓は drum=True で、高さが太鼓の種類
  Font(path).kits                      入っている太鼓のセットの番号

仕様のうち、音の高さ・くり返し・音量の変化・低い音だけ通すフィルターの初めの値だけを使う (揺れや、強さで変わる明るさは使わない)。"""
from __future__ import annotations

import functools
import struct
from pathlib import Path

import numpy as np
from scipy.signal import firwin, oaconvolve

SR = 24000
START, END, LOOP_A, LOOP_B, FILTER = 0, 1, 2, 3, 8
START_C, END_C, LOOP_A_C, LOOP_B_C = 4, 12, 45, 50
DELAY, ATTACK, HOLD, DECAY, SUSTAIN, RELEASE = range(33, 39)
INSTRUMENT, KEYS, VELS, QUIET, COARSE, FINE, SAMPLE, MODES, SCALE, ROOT = 41, 43, 44, 48, 51, 52, 53, 54, 56, 58
FIRST = {DELAY: -12000, ATTACK: -12000, HOLD: -12000, DECAY: -12000, SUSTAIN: 0, RELEASE: -12000, SCALE: 100, FILTER: 13500, ROOT: -1}
RANGES = (KEYS, VELS)
ADDS = (DELAY, ATTACK, HOLD, DECAY, SUSTAIN, RELEASE, QUIET, COARSE, FINE, FILTER, SCALE)      # 楽器の値に、音色の側の値を足すもの


def seconds(timecents: float) -> float:
    return 0.0 if timecents <= -12000 else 2.0 ** (timecents / 1200)


class Font:
    def __init__(self, path: Path):
        raw = Path(path).read_bytes()
        parts, at = {}, 12
        while at + 8 <= len(raw):
            name, size = raw[at:at + 4], struct.unpack_from("<I", raw, at + 4)[0]
            if name == b"LIST":
                inner = at + 12
                while inner + 8 <= at + 8 + size:
                    n = struct.unpack_from("<I", raw, inner + 4)[0]
                    parts[raw[inner:inner + 4].decode("ascii")] = raw[inner + 8:inner + 8 + n]
                    inner += 8 + n + (n & 1)
            at += 8 + size + (size & 1)
        rows = lambda name, form: list(struct.iter_unpack("<" + form, parts[name][:len(parts[name]) // struct.calcsize("<" + form) * struct.calcsize("<" + form)]))  # noqa: E731
        self.wave = np.frombuffer(parts["smpl"], dtype="<i2").astype(np.float32) / 32768
        self.samples = rows("shdr", "20sIIIIIBbHH")
        presets, bags, gens = rows("phdr", "20sHHHIII"), rows("pbag", "HH"), rows("pgen", "HH")
        insts, ibags, igens = rows("inst", "20sH"), rows("ibag", "HH"), rows("igen", "HH")
        self.instruments = [self._zones(a[1], b[1], ibags, igens, SAMPLE) for a, b in zip(insts, insts[1:])]
        self.presets = {(p[2], p[1]): self._zones(p[3], q[3], bags, gens, INSTRUMENT) for p, q in zip(presets, presets[1:])}
        self.kits = sorted(n for bank, n in self.presets if bank == 128)

    @staticmethod
    def _zones(first: int, last: int, bags: list, gens: list, needed: int) -> list:
        out, shared = [], {}
        for k in range(first, last):
            zone = {}
            for oper, amount in gens[bags[k][0]:bags[k + 1][0]]:
                zone[oper] = (amount & 255, amount >> 8) if oper in RANGES else amount if oper in (INSTRUMENT, SAMPLE, MODES) else struct.unpack("<h", struct.pack("<H", amount))[0]
            if needed in zone:
                out.append({**shared, **zone})
            elif k == first:
                shared = zone
        return out

    @functools.lru_cache(maxsize=512)
    def _dull(self, start: int, end: int, step: int) -> np.ndarray:
        """高くして鳴らすときの折り返しを防ぐため、あらかじめ高い所を落としたサンプル。step = 何倍の速さで読むか (2 の累乗)"""
        return oaconvolve(self.wave[start:end], firwin(63, 0.92 / step).astype(np.float32), mode="same") if step > 1 else self.wave[start:end]

    def _sound(self, zone: dict, key: int, held: float) -> np.ndarray:
        name, start, end, loop_a, loop_b, rate, root, cents, _, _ = self.samples[zone[SAMPLE]]
        value = lambda g: zone.get(g, FIRST.get(g, 0))  # noqa: E731
        start, end = start + value(START) + 32768 * value(START_C), end + value(END) + 32768 * value(END_C)
        loop_a, loop_b = loop_a + value(LOOP_A) + 32768 * value(LOOP_A_C) - start, loop_b + value(LOOP_B) + 32768 * value(LOOP_B_C) - start
        root = value(ROOT) if value(ROOT) >= 0 else root if root < 128 else 60
        speed = 2 ** (((key - root) * value(SCALE) + 100 * value(COARSE) + value(FINE) + cents) / 1200) * rate / SR
        release = min(max(seconds(value(RELEASE)), 0.02), 1.5)
        looped = value(MODES) & 1 and loop_b - loop_a > 8
        count = int((held + release) * SR)
        if not looped:
            count = min(count, int((end - start - 2) / speed))
        if count < 8:
            return np.zeros(1, np.float32)
        wave = self._dull(start, end, 2 ** max(0, int(np.ceil(np.log2(max(speed, 1e-6)) - 0.1))))
        at = np.arange(count) * speed
        if looped:
            at = np.where(at < loop_b, at, loop_a + (at - loop_a) % (loop_b - loop_a))
        low = np.minimum(at.astype(np.int64), len(wave) - 2)
        out = wave[low] + (wave[low + 1] - wave[low]) * (at - low).astype(np.float32)
        t = np.arange(count) / SR
        attack, hold, decay = max(seconds(value(ATTACK)), 0.002), seconds(value(HOLD)), max(seconds(value(DECAY)), 0.01)
        loud = np.where(t < attack, 20 * np.log10(np.maximum(t / attack, 1e-4)), np.maximum(-100 * np.maximum(t - attack - hold, 0) / decay, -min(max(value(SUSTAIN), 0) / 10, 100)))
        loud = loud - np.maximum(t - held, 0) / release * 100 - 0.4 * max(value(QUIET), 0) / 10
        return out * (10 ** (loud / 20)).astype(np.float32)

    @functools.lru_cache(maxsize=4096)
    def note(self, program: int, key: int, held: float, strength: int = 100, drum: bool = False) -> np.ndarray:
        """held = 鍵を押している秒数。離したあとの余韻も付く。"""
        zones = self.presets.get((128, program) if drum else (0, program)) or self.presets.get((128, 0) if drum else (0, 0), [])
        inside = lambda zone: all(zone.get(g, (0, 127))[0] <= v <= zone.get(g, (0, 127))[1] for g, v in ((KEYS, key), (VELS, strength)))  # noqa: E731
        found = [self._sound({**inner, **{g: inner.get(g, FIRST.get(g, 0)) + outer[g] for g in ADDS if g in outer}}, key, held)
                 for outer in zones if inside(outer) for inner in self.instruments[outer[INSTRUMENT]] if inside(inner)]
        out = np.zeros(max((len(f) for f in found), default=1), np.float32)
        for f in found:
            out[:len(f)] += f
        return out * (strength / 127) ** 2
