"""多数決 (vote.py) の試験 (server/venv でも yue2/.venv-sheetsage2 でも動く。CPU、すぐ終わる)"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import turn  # noqa: E402
import vote  # noqa: E402

TUNE = [(0.0, 0.5, 60), (0.5, 1.0, 62), (1.0, 2.0, 64), (2.5, 3.0, 62)]


class Vote(unittest.TestCase):
    def test_a_mistake_in_one_reading_disappears(self):
        extra = sorted(TUNE + [(2.1, 2.4, 55)])                    # 休みに、伴奏を拾った
        missing = TUNE[:2] + TUNE[3:]
        self.assertEqual(vote.vote([TUNE, extra, missing]), TUNE)

    def test_the_octave_that_most_readings_heard(self):
        up = [(a, b, p + 12) for a, b, p in TUNE]
        self.assertEqual(vote.vote([TUNE, up, TUNE]), TUNE)

    def test_a_long_note_stays_whole_when_most_readings_hold_it(self):
        cut = TUNE[:2] + [(1.0, 1.25, 64), (1.25, 1.5, 64), (1.5, 2.0, 64)] + TUNE[3:]
        self.assertEqual(vote.vote([TUNE, cut, TUNE]), TUNE)

    def test_small_time_differences_are_the_same_note(self):
        rng = np.random.default_rng(0)
        reads = [[(a + rng.uniform(-.02, .02), b, p) for a, b, p in TUNE] for _ in range(5)]
        got = vote.vote(reads)
        self.assertEqual([p for *_, p in got], [p for *_, p in TUNE])
        self.assertTrue(all(abs(g[0] - t[0]) < 0.02 for g, t in zip(got, TUNE)))

    def test_turning_the_song_moves_pitch_and_time_together(self):
        t = np.arange(24000) / 24000
        for k in (-2, 1, 2):
            y = turn.turned(np.sin(2 * np.pi * 440 * t).astype(np.float32), k)
            up, down = turn.SPEED[k]
            self.assertAlmostEqual(len(y) / 24000, up / down, places=2)
            hz = np.fft.rfftfreq(len(y), 1 / 24000)[np.abs(np.fft.rfft(y * np.hanning(len(y)))).argmax()]
            self.assertAlmostEqual(12 * np.log2(hz / 440), k, delta=0.06)


if __name__ == "__main__":
    unittest.main()
