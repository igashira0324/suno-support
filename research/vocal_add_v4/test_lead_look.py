"""lead_look.py の確かめ。5 秒。  server/venv test_lead_look.py"""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from lead_look import FPS, HIGH, LOW, STEMS, beside, draw, draw_beats, leaps, share, strongest


def sounding(*rows, seconds: float = 4.0) -> np.ndarray:
    """[(始まり, 終わり, 高さ, dB)] だけが鳴っている音。"""
    out = np.full((HIGH - LOW + 1, int(seconds * FPS)), -60.0)
    for start, end, pitch, db in rows:
        out[pitch - LOW, int(start * FPS):int(end * FPS)] = db
    return out


class LeadLookTest(unittest.TestCase):
    def test_a_misread_note_has_a_louder_neighbour(self) -> None:
        loud = sounding((0, 2, 76, -3), (0, 4, 78, -12), (2, 4, 73, -3))          # ミ → ド♯。和音のファ♯ が小さく鳴り続ける
        right, wrong = [(0, 2, 76), (2, 4, 73)], [(0, 2, 78), (2, 4, 74)]
        self.assertTrue((beside(loud, right) < 0).all())
        self.assertTrue((beside(loud, wrong) > 3).all())
        self.assertEqual(share(beside(loud, right), right, 0, 4), 0.0)
        self.assertEqual(share(beside(loud, wrong), wrong, 0, 4), 1.0)

    def test_the_share_is_of_time_inside_the_section(self) -> None:
        notes, gap = [(0.0, 1.0, 70), (1.0, 4.0, 70), (4.0, 9.0, 70)], np.array([5.0, 1.0, 9.0])
        self.assertAlmostEqual(share(gap, notes, 0, 4), 0.25)
        self.assertEqual(share(np.array([np.nan] * 3), notes, 0, 4), 0.0)         # 測れない音ばかりの区間

    def test_a_very_high_or_low_note_is_not_judged(self) -> None:
        self.assertTrue(np.isnan(beside(sounding(), [(0, 1, LOW), (1, 2, HIGH), (9, 10, 70)])).all())

    def test_octave_leaps_are_counted_inside_a_section(self) -> None:
        section = lambda *ps: {"notes": [{"pitch": p} for p in ps]}  # noqa: E731
        far, count = leaps([section(67, 63, 56, 68, 67), section(79, 78)])          # 区間のあいだの 67 → 79 は数えない
        self.assertEqual(([(a["pitch"], b["pitch"]) for a, b in far], count), ([(56, 68)], 5))

    def test_the_line_follows_the_melody_and_not_a_short_chord_tone(self) -> None:
        loud = sounding((0, 2, 76, -3), (1.0, 1.1, 81, 0), (2, 4, 73, -3))
        line = strongest(loud, 69, 86)
        self.assertEqual([p for *_, p in line], [76, 73])
        self.assertAlmostEqual(line[0][1], 2.0, delta=0.05)

    def test_the_picture_of_repeated_bars_is_written(self) -> None:
        import soundfile as sf
        with tempfile.TemporaryDirectory() as folder:
            t = np.arange(int(6 * 22050)) / 22050
            for k in STEMS:
                sf.write(f"{folder}/{k}.wav", (0.1 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), 22050)
            draw_beats(Path(folder), [(0.5, 1.0, 69), (2.5, 3.0, 69)], [{"start": 0.5, "end": 1.0, "pitch": 57, "kana": "ら"}], 120, 0.5, [0, 1], Path(folder) / "out" / "x.png", long=1)
            draw(Path(folder), [(0.5, 1.0, 69.0), (2.5, 3.0, 71.0)], [(0.0, 4.0)], Path(folder) / "out" / "y.png")          # 採譜の高さは、小数で読まれる
            self.assertGreater((Path(folder) / "out" / "x.png").stat().st_size, 5000)


if __name__ == "__main__":
    unittest.main()
