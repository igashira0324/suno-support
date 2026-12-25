"""Tests of the tempo and beat tracking on synthetic drums (CPU, a few seconds)."""
import unittest

import numpy as np

import beats
from beats import RATE, track


def drums(tempo, seconds: float, quiet=(0.0, 0.0), hats: bool = True, seed: int = 0, offbeat: float = 0.5) -> tuple:
    """Kick on 1 and 3, snare on 2 and 4, eighth-note hats. tempo: a number, or a function of the beat number.

    Between quiet[0] and quiet[1] seconds only a soft hat is left, 30 dB down. offbeat: where in the beat the second hat falls
    (2/3 in a shuffle). Returns (audio, beat times).
    """
    rng = np.random.default_rng(seed)
    times, t, n = [], 0.4, 0
    while t < seconds - 0.2:
        times.append(t)
        t += 60.0 / (tempo(n) if callable(tempo) else tempo)
        n += 1
    y = rng.normal(size=int(seconds * RATE)) * 0.001
    decay = np.exp(-np.arange(int(0.09 * RATE)) / RATE * 40)
    kick = np.sin(2 * np.pi * 70 * np.arange(len(decay)) / RATE) * decay
    kick[:int(0.004 * RATE)] += 0.4 * rng.normal(size=int(0.004 * RATE))           # the click of the beater
    for k, at in enumerate(times):
        soft = 0.03 if quiet[0] <= at < quiet[1] else 1.0
        hit = kick if k % 2 == 0 else rng.normal(size=len(decay)) * decay * 0.4
        i = int(at * RATE)
        y[i:i + len(decay)] += soft * hit[:max(0, len(y) - i)]
        if hats and k + 1 < len(times):
            j = int((at + offbeat * (times[k + 1] - at)) * RATE)
            y[j:j + len(decay)] += soft * 0.15 * rng.normal(size=len(decay)) * decay
    return y, np.array(times)


class Beats(unittest.TestCase):
    def test_eighth_notes_are_not_counted_as_beats(self):
        self.assertAlmostEqual(track(drums(83.0, 60)[0]).tempo, 83.0, delta=0.3)
        self.assertAlmostEqual(track(drums(95.0, 60)[0]).tempo, 95.0, delta=0.3)

    def check(self, y, real, tolerance=0.035):
        pulse = track(y)
        self.assertIsNotNone(pulse)
        found = pulse.beats[(pulse.beats >= real[0] - 0.1) & (pulse.beats <= real[-1] + 0.1)]
        self.assertEqual(len(found), len(real))                       # none lost, none added
        self.assertLess(np.abs(found - real).max(), tolerance)
        return pulse

    def test_tempo_is_exact(self):
        for tempo in (87.0, 110.0, 133.0, 147.0):
            with self.subTest(tempo=tempo):
                y, real = drums(tempo, 40)
                self.assertAlmostEqual(self.check(y, real).tempo, tempo, delta=0.3)

    def test_no_beat_is_lost_in_a_quiet_part(self):
        y, real = drums(120.0, 60, quiet=(20.0, 36.0))
        self.check(y, real)

    def test_a_break_without_any_sound_is_bridged(self):
        y, real = drums(133.0, 60)
        y[int(25 * RATE):int(33 * RATE)] = 0.0
        self.check(y, real)

    def test_a_slowly_drifting_tempo_is_followed(self):
        y, real = drums(lambda n: 120.0 + 1.5 * np.sin(n / 25), 60)
        self.check(y, real, tolerance=0.05)

    def test_only_a_shuffle_swings(self):
        for offbeat, swung in ((0.5, False), (2 / 3, True), (0.75, False)):
            y, _ = drums(118.0, 40, offbeat=offbeat)
            self.assertEqual(beats.swings(y, track(y).beats), swung, offbeat)

    def test_nothing_to_find(self):
        self.assertIsNone(track(np.zeros(RATE * 10)))
        self.assertIsNone(track(np.random.default_rng(0).normal(size=RATE * 2)))        # too short
        self.assertIsNone(beats.tempo_of(np.random.default_rng(0).normal(size=RATE * 30) * 0.1))


if __name__ == "__main__":
    unittest.main()
