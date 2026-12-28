import unittest

from lead_fix import lifted, merged, replaced, without, written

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
