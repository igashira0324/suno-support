import unittest

from lead_fix import lifted, merged, without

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


if __name__ == "__main__":
    unittest.main()
