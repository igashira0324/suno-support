"""Tests of vocal_align: where the lines were sung, and how the sung part is moved onto the instrumental. CPU, no models.

    venv\\Scripts\\python.exe -m unittest test_vocal_align
"""
import unittest
from types import SimpleNamespace

from vocal_align import Word, lyric_lines, match_lines_global, plan_alignment

LINES = ["あいたくてあいたくて", "そらをみあげていたよ", "かぜがふくまちかどで", "あいたくてあいたくて"]
LYRICS = "[Chorus]\n" + LINES[0] + "\n[Verse]\n" + LINES[1] + "\n" + LINES[2] + "\n[Chorus]\n" + LINES[3]


def sung(starts, texts=LINES, length=3.0):
    return [Word(t, s, s + length, t) for s, t in zip(starts, texts)]


def score(starts, bpm=120.0):
    """Ten notes per line, one every 0.3 seconds."""
    quarter = 60.0 / bpm
    notes = [((s + 0.3 * k) / quarter, 60, 0.3 / quarter) for s in starts for k in range(10)]
    return SimpleNamespace(bpm=bpm, voices={"Vocal": SimpleNamespace(notes=notes)})


class AlignTest(unittest.TestCase):
    def test_a_first_line_that_comes_back_is_not_looked_for_at_the_end(self):
        # The first time it is heard with a slip, the second time perfectly.
        words = sung([10, 14, 18, 40], ["あいたくてあいだけで", LINES[1], LINES[2], LINES[3]])
        found = match_lines_global(lyric_lines(LYRICS), words)
        self.assertEqual([m.line for m in found], [0, 1, 2, 3])
        self.assertEqual([m.start for m in found], [10, 14, 18, 40])
        plan = plan_alignment(parsed=score([2, 6, 10, 32]), lyrics=LYRICS, words=words, stem_seconds=60.0)
        self.assertAlmostEqual(plan.shift_seconds, -8.0, delta=0.3)

    def test_a_faster_song_is_stretched_and_moved(self):
        words = sung([5, 8.6, 12.2, 32], length=2.7)                              # everything at 0.9 of the length
        plan = plan_alignment(parsed=score([2, 6, 10, 32]), lyrics=LYRICS, words=words, stem_seconds=60.0)
        self.assertAlmostEqual(plan.stretch_factor, 0.9, delta=0.01)
        self.assertAlmostEqual(plan.shift_seconds, 2 - 5 / 0.9, delta=0.1)

    def test_nothing_found(self):
        plan = plan_alignment(parsed=score([2, 6, 10, 32]), lyrics=LYRICS, words=sung([0], ["らららららら"]), stem_seconds=60.0)
        self.assertFalse(plan.matched)
        self.assertEqual(len(plan.warnings), 1)


if __name__ == "__main__":
    unittest.main()
