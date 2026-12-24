"""Tests of abc_score: the singer's range from the style text, and an instrument's melody taken over by the singer. CPU, no models.

    venv\\Scripts\\python.exe -m unittest test_abc_score
"""
import unittest

from abc_score import adopt_instrumental_melody, compare_lyrics_to_score, transpose_line, vocal_note_counts, vocal_target_midi

HEADER = ["X:1", "T:t", "M:4/4", "L:1/16", "Q:1/4=120", "K:C", "V: Vocal", "V: Ins"]


def song(*groups):
    """groups = (section, vocal line, instrument line)"""
    lines = list(HEADER)
    for section, vocal, ins in groups:
        lines += [f"% {section}", "V: Vocal", vocal, "V: Ins", ins]
    return "\n".join(lines) + "\n"


class ScoreTest(unittest.TestCase):
    def test_range_from_the_style_text(self):
        for style, want in (("female vocal, ballad", 65), ("male vocal", 57), ("a man singing", 57), ("rock, man", 57), ("女性ボーカル", 65),
                            ("男性ボーカル", 57), ("male and female duet", 65), ("natural human voice", 62), ("German folk song", 62),
                            ("cowboy ballad", 62), ("", 62), (None, 62)):
            self.assertEqual(vocal_target_midi(style), want, style)

    def test_octaves_move_notes_only(self):
        self.assertEqual(transpose_line('"Am"C,4 z4 [K:G]c4-c4 ^d\'8|', 1), '"Am"C4 z4 [K:G]c\'4-c\'4 ^d\'\'8|')
        self.assertEqual(transpose_line("c4 C4 z8|", -1), "C4 C,4 z8|")

    def test_the_singer_takes_over_the_instrument_except_in_the_intro(self):
        abc = song(("intro", "z16|", "c4d4e4f4|"), ("verse", "z16|", "c'4d'4e'4f'4|"), ("chorus", "z16|", "z16|"))
        found, info = adopt_instrumental_melody(abc)
        self.assertTrue(info["adopted"])
        self.assertEqual((info["sections"], info["skipped"], info["octave_shift"]), (["verse"], ["intro"], -2))
        self.assertEqual(vocal_note_counts(found), [("intro", 0), ("verse", 4), ("chorus", 0)])
        self.assertEqual(adopt_instrumental_melody(found)[1]["reason"], "vocal_has_notes")          # and never twice

    def test_lyrics_against_notes(self):
        fits = compare_lyrics_to_score([("intro", 0), ("verse", 40), ("chorus", 30)], [("verse", 42), ("chorus", 29)])
        self.assertTrue(fits["ok"])
        self.assertEqual(fits["mode"], "by_position")
        self.assertFalse(compare_lyrics_to_score([("verse", 40)], [("verse", 70)])["ok"])


if __name__ == "__main__":
    unittest.main()
