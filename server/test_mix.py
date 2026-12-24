"""Tests for mix_utils.py and resing.mix_over: riding the vocal level, taming its peaks, leaving the instrumental alone.

Run: server/venv/Scripts/python.exe server/test_mix.py   (CPU only; writes to a temp folder)
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mix_utils  # noqa: E402
import resing  # noqa: E402

SR = resing.MIX_SR
RNG = np.random.default_rng(1)


def noise(seconds: float, level_db: float) -> np.ndarray:
    return (RNG.standard_normal(int(seconds * SR)) * 10 ** (level_db / 20)).astype(np.float32)


def singing(seconds: float, level_db: float = -20.0) -> np.ndarray:
    """220 Hz with overtones, 1.5 s on and 0.5 s off."""
    t = np.arange(int(seconds * SR)) / SR
    tone = sum(np.sin(2 * np.pi * 220 * k * t) / k for k in range(1, 9))
    return (tone * (t % 2.0 < 1.5) * 10 ** (level_db / 20)).astype(np.float32)


def db(x: np.ndarray) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12))


class RideTest(unittest.TestCase):
    def test_follows_a_backing_that_gets_louder(self) -> None:
        backing = np.concatenate([noise(12, -34), noise(12, -26)])
        gain = 20 * np.log10(mix_utils.ride(singing(24), backing, SR))
        quiet, loud = float(np.median(gain[2 * SR:9 * SR])), float(np.median(gain[15 * SR:22 * SR]))
        self.assertAlmostEqual(loud - quiet, 0.7 * 8, delta=1.0)
        self.assertLess(float(np.abs(np.diff(gain[::SR])).max()), 4.0, "slow moves only")

    def test_follows_a_fade_out_but_does_not_vanish(self) -> None:
        backing = noise(24, -26) * np.interp(np.arange(24 * SR), [0, 14 * SR, 24 * SR], [1, 1, 1e-4]).astype(np.float32)
        gain = 20 * np.log10(mix_utils.ride(singing(24), backing, SR))
        self.assertLess(gain[-1], -8.0)
        self.assertGreaterEqual(float(gain.min()), -12.01)

    def test_even_song_and_silence_are_left_alone(self) -> None:
        self.assertLess(float(np.abs(20 * np.log10(mix_utils.ride(singing(20), noise(20, -28), SR))).max()), 0.7)
        silent = np.zeros(5 * SR, np.float32)
        self.assertTrue(np.all(mix_utils.ride(silent, noise(5, -28), SR) == 1.0))
        self.assertEqual(len(mix_utils.ride(singing(0.4), noise(0.4, -28), SR)), int(0.4 * SR))


class PeakTest(unittest.TestCase):
    def test_only_the_peaks_come_down(self) -> None:
        voice = np.stack([singing(6, -26)] * 2)
        voice[:, 2 * SR:2 * SR + 40] = 0.9
        out = mix_utils.tame_peaks(voice, SR, 12.0)
        self.assertLess(float(np.abs(out).max()), 0.45)
        self.assertTrue(np.array_equal(out[:, 3 * SR:], voice[:, 3 * SR:]))
        self.assertEqual(out.dtype, np.float32)

    def test_silence(self) -> None:
        self.assertFalse(mix_utils.tame_peaks(np.zeros((2, 500), np.float32), SR).any())


class MixTest(unittest.TestCase):
    def test_instrumental_is_only_scaled(self) -> None:
        import soundfile as sf
        backing = np.stack([noise(8, -14), noise(8, -14)])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inst.wav"
            sf.write(str(path), backing.T, SR, subtype="FLOAT")
            found = resing.mix_over(singing(8), SR, str(path), 3.0)
        rest = found["mix"] - found["vocal"]
        gain = float((rest * backing).sum() / (backing ** 2).sum())
        self.assertAlmostEqual(20 * np.log10(gain), found["overall_gain_db"], places=1)
        self.assertLess(db(rest - gain * backing) - db(rest), -100)
        self.assertLessEqual(float(np.abs(found["mix"]).max()), 0.9)

    def test_silent_voice_is_an_error(self) -> None:
        import soundfile as sf
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inst.wav"
            sf.write(str(path), noise(3, -20), SR)
            with self.assertRaises(resing.ResingError):
                resing.mix_over(np.zeros(3 * SR, np.float32), SR, str(path))


if __name__ == "__main__":
    unittest.main()
