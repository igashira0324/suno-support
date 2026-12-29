import tempfile
import unittest
from pathlib import Path

from lead_fix import APART, hold, joined, lifted, merged, read, replaced, without, write, written

LONG_AND_TICKS = [(0.0, 1.6, "80\t1"), (1.6, 1.8, "78\t1"), (1.8, 2.0, "75\t1"), (2.5, 2.7, "75\t1"), (4.0, 5.6, "77\t1"), (5.6, 5.8, "75\t1"), (5.8, 6.0, "75\t1")]


class MergedTest(unittest.TestCase):
    def test_ticks_after_a_melody_note_become_that_note(self) -> None:
        self.assertEqual(merged(LONG_AND_TICKS, [(0, 5)]),
                         [(0.0, 1.6, "80\t1"), (1.6, 4.0, "78\t1"), (4.0, 5.6, "77\t1"), (5.6, 5.8, "75\t1"), (5.8, 6.0, "75\t1")])   # 範囲の外は、そのまま

    def test_the_last_run_ends_with_its_last_tick(self) -> None:
        self.assertEqual(merged(LONG_AND_TICKS, [(0, 9)])[-1], (5.6, 6.0, "75\t1"))

    def test_nothing_changes_without_a_place(self) -> None:
        self.assertEqual(merged(LONG_AND_TICKS, []), LONG_AND_TICKS)

    def test_two_places_side_by_side(self) -> None:
        self.assertEqual(len(merged(LONG_AND_TICKS, [(0, 3), (5, 9)])), 4)

    def test_one_long_note_that_ducks_on_every_beat_is_one_note(self) -> None:
        """曲 16: 128 BPM の 8 分は 0.234 秒。のばしたドの 5 つぶんが 1 つになり、続くファ・ソ・ラは、短くても旋律なので残る。"""
        step = 15 / 64
        tune = [(round(k * step, 4), round((k + 1) * step, 4), f"{p}\t1") for k, p in enumerate((85, 85, 85, 85, 85, 90, 92, 93, 88, 88, 90, 90, 90))]
        self.assertEqual([(r[2][:2], round((r[1] - r[0]) / step)) for r in joined(tune, [(0, 9)])],
                         [("85", 5), ("90", 1), ("92", 1), ("93", 1), ("88", 1), ("88", 1), ("90", 3)])             # 2 つだけの続きは、弾き直しとみなす
        self.assertEqual(joined(tune, [(5, 9)]), tune)                                                          # 範囲の外は、そのまま

    def test_joining_from_the_screen_can_be_undone(self) -> None:
        """手で直した所のある採譜を、画面でまとめて、戻す。2 度押しても同じ。"""
        with tempfile.TemporaryDirectory() as folder:
            lab = Path(folder) / "melody_full.lab"
            fixed = [(0.0, 0.2, "60\t1"), (0.2, 0.4, "60\t1"), (0.4, 0.6, "60\t1"), (0.6, 1.6, "64\t1")]
            write(lab, fixed)
            for _ in range(2):
                hold(lab, True)
                self.assertEqual((read(lab), lab.with_name(APART).exists()), ([(0.0, 0.6, "60\t1"), (0.6, 1.6, "64\t1")], True))
            for _ in range(2):
                hold(lab, False)
                self.assertEqual((read(lab), lab.with_name(APART).exists()), (fixed, False))

    def test_notes_struck_again_after_a_rest_are_not_joined(self) -> None:
        apart = [(0.0, 0.2, "60\t1"), (0.3, 0.5, "60\t1"), (0.6, 0.8, "60\t1"), (0.9, 2.0, "60\t1")]
        self.assertEqual(joined(apart, [(0, 9)]), apart)

    def test_one_low_note_goes_up_an_octave(self) -> None:
        self.assertEqual([r[2] for r in lifted(LONG_AND_TICKS[:3], [(1.6, 1.8)])], ["80\t1", "90\t1", "75\t1"])

    def test_notes_before_the_melody_are_left_out(self) -> None:
        self.assertEqual(without(LONG_AND_TICKS, [(0, 4)]), LONG_AND_TICKS[4:])

    def test_one_high_note_goes_down_an_octave(self) -> None:
        self.assertEqual([r[2] for r in lifted(LONG_AND_TICKS[:3], [(1.6, 1.8)], -12)], ["80\t1", "66\t1", "75\t1"])

    def test_a_written_melody_is_read(self) -> None:
        self.assertEqual(written("# 1 番\n0.5 1.0 C#5\n\n1.0 2.0 Bb4\n2.0 2.5 84\n"), [(0.5, 1.0, "73\t1"), (1.0, 2.0, "70\t1"), (2.0, 2.5, "84\t1")])
        for wrong in ("0.5 1.0 H4", "1.0 0.5 C4", "0 2 C4\n1 3 D4"):
            with self.assertRaises(ValueError):
                written(wrong)

    def test_a_melody_written_in_beats_lands_on_the_same_beats_everywhere(self) -> None:
        """120 BPM の 16 分は 0.125 秒、1 小節は 2 秒。同じ旋律を 1 小節めと 5 小節めに置く。小節の前へはみ出す弱起も書ける。"""
        rows = written("拍 120 0.5\n小節 1 5\n-2 0 A4\n0 4 C#5\n4 16 73\n小節 3\n8 12 F#5\n")
        self.assertEqual(rows, [(2.25, 2.5, "69\t1"), (2.5, 3.0, "73\t1"), (3.0, 4.5, "73\t1"), (7.5, 8.0, "78\t1"), (10.25, 10.5, "69\t1"), (10.5, 11.0, "73\t1"), (11.0, 12.5, "73\t1")])
        for wrong in ("拍 120 0.5\n0 4 C5", "拍 120 0.5\n小節 1 2\n0 20 C5", "拍 120 0.5\n小節 1\n4 8 C5\n0 4 C5"):       # 小節が無い、となりの小節と重なる、順が逆
            with self.assertRaises(ValueError):
                written(wrong)

    def test_a_written_melody_takes_the_place_of_the_notes_it_covers(self) -> None:
        new = [(1.7, 2.6, "60\t1"), (4.5, 5.0, "61\t1")]                # あいだが 1 秒より空くので、2 つの範囲
        self.assertEqual(replaced(LONG_AND_TICKS, new),
                         [(0.0, 1.6, "80\t1"), (1.6, 1.7, "78\t1"), (1.7, 2.6, "60\t1"), (4.0, 4.5, "77\t1"), (4.5, 5.0, "61\t1"), (5.6, 5.8, "75\t1"), (5.8, 6.0, "75\t1")])

    def test_a_note_longer_than_the_place_keeps_what_sticks_out(self) -> None:
        self.assertEqual(replaced([(0.0, 5.0, "70\t1")], [(0.0, 2.0, "60\t1")]), [(0.0, 2.0, "60\t1"), (2.0, 5.0, "70\t1")])


if __name__ == "__main__":
    unittest.main()
