"""sing_voicevox.py の確かめ。VOICEVOX は動かさない。  server/venv test_sing_voicevox.py"""
import unittest

import numpy as np

import sing_voicevox as sv


def note(start, end, pitch=69, kana="ら", phonemes=("r", "a"), mora=0, line=100):
    return {"start": start, "end": end, "pitch": pitch, "kana": kana, "phonemes": list(phonemes), "mora": mora, "line": line}


class Score(unittest.TestCase):
    def test_held_syllables_are_sung_on_their_vowel(self):
        """伸ばし (ー) と、同じ文字を高さだけ変えて続ける音は、前の母音で続ける。VOICEVOX は「ー」を歌えない。"""
        notes = [note(0, 1, kana="きゃ", phonemes=("ky", "a")), note(1, 2, kana="ー", phonemes=("a",), mora=1), note(2, 3, kana="を", phonemes=("o",), mora=2), note(3, 4, kana="を", phonemes=("o",), mora=2),
                 note(4, 5, kana="ん", phonemes=("N",), mora=3), note(5, 6, kana="ー", phonemes=("N",), mora=4)]
        self.assertEqual(sv.spoken(notes), ["きゃ", "あ", "お", "お", "ん", "ん"])

    def test_the_same_syllable_in_a_new_line_is_said_again(self):
        self.assertEqual(sv.spoken([note(0, 1), note(1, 2, line=101)]), ["ら", "ら"])

    def test_rounding_does_not_pile_up(self):
        """0.075 秒 (フレームに割り切れない長さ) の音が 400 個続いても、最後の音の位置が 1 フレームもずれない。"""
        notes = [note(10 + 0.075 * k, 10 + 0.075 * (k + 1), mora=k) for k in range(400)]
        origin, rows, spans = sv.written(notes)
        self.assertEqual(origin, 10 - sv.EDGE)
        self.assertLessEqual(abs(spans[-1][1] / sv.RATE + origin - notes[-1]["end"]), 0.5 / sv.RATE + 1e-9)
        self.assertEqual(sum(r["frame_length"] for r in rows[:-1]), spans[-1][1])
        self.assertTrue(rows[0]["key"] is None and rows[-1]["key"] is None)

    def test_a_rest_between_lines_stays_a_rest(self):
        _, rows, _ = sv.written([note(1, 2), note(2.2, 3, line=101)])
        self.assertEqual([r["key"] for r in rows], [None, 69, None, 69, None])
        self.assertEqual(rows[2]["frame_length"], round((2.2 - 1 + sv.EDGE) * sv.RATE) - round((1 + sv.EDGE) * sv.RATE))

    def test_long_rests_split_the_song(self):
        self.assertEqual([len(p) for p in sv.phrases([note(0, 1), note(1.3, 2), note(4, 5)])], [2, 1])


class Follow(unittest.TestCase):
    """主役の歌の高さへの差し替え。"""

    def setUp(self):
        self.spans = [(23, 117, 69)]                                       # 0.25 秒から 1 秒間の「ラ」
        self.teacher = np.where((np.arange(140) >= 23) & (np.arange(140) < 117), 440.0, 0.0)

    def test_the_lead_s_vibrato_is_kept(self):
        when = np.arange(200) / 100
        lead = 440 * 2 ** (0.5 * np.sin(2 * np.pi * 5 * when) / 12)
        got, share = sv.follow(self.teacher, lead, 100, 0.0, self.spans)
        self.assertEqual(share, 1.0)
        self.assertGreater(np.ptp(12 * np.log2(got[30:110] / 440)), 0.8)
        self.assertTrue((got[self.teacher == 0] == 0).all())              # 声の無い所 (子音・休み) は、無いまま

    def test_what_is_far_from_the_score_is_not_followed(self):
        """主役が黙っている所と、オクターブ読み違えた所は、先生役の高さのまま。"""
        for lead in (np.zeros(200), np.full(200, 880.0)):
            got, share = sv.follow(self.teacher, lead, 100, 0.0, self.spans)
            self.assertEqual(share, 0.0)
            np.testing.assert_allclose(got, self.teacher)


class Characters(unittest.TestCase):
    def test_each_one_says_how_to_credit(self):
        self.assertTrue({"zundamon", "metan"} <= set(sv.CHARACTERS))
        for key, c in sv.CHARACTERS.items():
            self.assertRegex(key, r"^[a-z]+$")                            # ファイルとフォルダの名前に使う
            self.assertEqual(c.credit, f"VOICEVOX:{c.name}")
            self.assertTrue(c.terms.startswith("http"))
        self.assertEqual(len({c.style for c in sv.CHARACTERS.values()}), len(sv.CHARACTERS))


if __name__ == "__main__":
    unittest.main()
