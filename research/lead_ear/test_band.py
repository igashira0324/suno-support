"""教材の「まぎらわしい音」の試験 (server/venv、CPU、数秒)。答えの旋律そのものが変わらないこと、足した音が決まりを守ることを確かめる。

  test_band.py"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import band  # noqa: E402
import tunes  # noqa: E402
from ear_score import line, score  # noqa: E402

TUNE = [(0, 8, 76), (8, 8, 73), (16, 4, 71), (20, 12, 73), (36, 2, 69), (38, 1, 71), (39, 9, 73), (64, 16, 76)]
CHORDS = [(0, "F#:min"), (16, "D:maj"), (32, "A:maj"), (48, "E:maj"), (64, "F#:min")]


def chord_at(u: int) -> str:
    return next(n for a, n in reversed(CHORDS) if a <= u)


class Extras(unittest.TestCase):
    def test_weave_keeps_the_tune(self):
        """交互に弾いても、旋律の音は決まった時刻に鳴り、あいだの音は旋律より低い"""
        for seed in range(40):
            kind, cloth = band.weave(np.random.default_rng(seed), TUNE, chord_at)
            struck = {u: p for u, _, p, soft in cloth if soft == 1.0}
            for u, d, p in TUNE:
                self.assertEqual(struck.get(u), p, (kind, seed))
            for v, long, p, soft in cloth:
                u, d, tune = next(n for n in reversed(TUNE) if n[0] <= v)
                self.assertTrue(p < tune or (p == tune and v < u + d), (kind, seed, v, p))
            self.assertEqual(len({v for v, *_ in cloth}), len(cloth))      # 1 度に 1 音

    def test_ostinato_repeats(self):
        """同じ形が、小節をまたいでくり返す (和音に合わせて動かすときは、半音 3 つまでしか動かない)"""
        for seed in range(40):
            notes = band.ostinato(np.random.default_rng(seed), TUNE, chord_at, "F#:minor", [(0, 128)])
            self.assertTrue(notes)
            at = {u: p for u, _, p in notes}
            same = lambda t: all(abs(p - at[u + t]) <= 6 for u, p in at.items() if u + t in at)  # noqa: E731
            self.assertTrue(any(same(t) for t in (4, 6, 8, 12, 16, 32)), seed)
            self.assertTrue(all(0 <= u < 128 for u in at))

    def test_stabs_are_short(self):
        for seed in range(40):
            for u, d, p in band.stabs(np.random.default_rng(seed), TUNE, chord_at, [(0, 80)]):
                self.assertTrue(1 <= d <= 3 and 0 <= u < 80 and 30 < p < 90)

    def test_line_forgives_restrikes_only(self):
        """線の答え合わせは、同じ高さの弾き直しを許し、あいだに挟んだ別の音は許さない"""
        true = [(0.0, 1.0, 76), (1.0, 2.0, 73)]
        again = [(k / 4, k / 4 + 0.25, 76 if k < 4 else 73) for k in range(8)]
        woven = [(k / 8, k / 8 + 0.125, (76 if k < 8 else 73) if k % 2 == 0 else 66) for k in range(16)]
        self.assertLess(score(again, true)["f1"], 50)
        self.assertGreater(line(again, true)["same"], 99)
        self.assertLess(line(woven, true)["same"], 60)
        self.assertGreater(line([(a, b, p + 12) for a, b, p in again], true)["octave"], 99)
        self.assertLess(line([(a, b, p + 12) for a, b, p in again], true)["same"], 1)

    def test_tune_is_untouched(self):
        """音を足しても、書き出す答えは、もとの旋律のまま"""
        for seed in range(6):
            rng = np.random.default_rng(seed)
            song = tunes.invent(rng, True)
            before = [tuple(n) for n in song["tune"]]
            flags = {}
            band.Lead(rng, "dance", song["tune"], lambda u: u * 0.12, lambda u: True, lambda u: "C:maj", lambda: 0.0, flags, True)
            self.assertEqual(before, [tuple(n) for n in song["tune"]])


if __name__ == "__main__":
    unittest.main()
