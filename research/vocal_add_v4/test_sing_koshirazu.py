"""sing_koshirazu.py の確かめ。歌わせない (1 秒)。  server/venv test_sing_koshirazu.py"""
import unittest

import numpy as np

import sing_koshirazu as sk


def hz(tone):
    return 440 * 2 ** ((np.asarray(tone, dtype=float) - 69) / 12)


class Tension(unittest.TestCase):
    def test_never_goes_below_the_floor(self):
        """声を抜いても下限で止まる。もとから弱い所は、それ以上抜かない。張る方向は、そのまま足す。"""
        got = sk.softened(np.array([[3.0, 1.0, -0.5, -2.0]]), -1.8, -0.8)
        np.testing.assert_allclose(got, [[1.2, -0.8, -0.8, -2.0]], atol=1e-6)
        self.assertEqual(got.dtype, np.float32)
        np.testing.assert_allclose(sk.softened(np.array([1.0]), 0.5, -0.8), [1.5])


class Pitch(unittest.TestCase):
    times = (np.arange(86) + 0.5) / 86.13                                # 1 秒ぶん
    notes = [{"start": 0.0, "end": 1.0, "pitch": 69}]

    def test_follows_the_finished_song(self):
        lead = np.full(100, hz(69.4))
        for predicted in (69.0, 66.0):                                    # 合成の予測が音を外していても、楽譜に近い歌のほうを使う
            style = sk.Follow(lead, self.notes)
            np.testing.assert_allclose(style.pitch(self.times, np.full(86, predicted)), 69.4, atol=1e-3)
            self.assertTrue(style.used[0].all())

    def test_a_consonant_is_bridged(self):
        """子音で高さの途切れた所は、いまの音の高さに置く (隣の音へ滑らせない)。長く黙っている所は、合成の予測に任せる。"""
        lead = np.full(100, hz(69.4))
        lead[40:50] = 0
        got = sk.Follow(lead, self.notes).pitch(self.times, np.full(86, 66.0))
        self.assertTrue(((got > 68.9) & (got < 69.5)).all())
        self.assertAlmostEqual(got[38], 69.0)
        lead[50:] = hz(76)
        got = sk.Follow(lead, [{"start": 0.0, "end": 0.5, "pitch": 69}, {"start": 0.5, "end": 1.0, "pitch": 76}]).pitch(self.times, np.full(86, 66.0))
        np.testing.assert_allclose(got[36:40], 69.0)
        lead[50:] = hz(69.4)
        lead[30:70] = 0
        self.assertAlmostEqual(sk.Follow(lead, self.notes).pitch(self.times, np.full(86, 66.0))[43], 66.0)

    def test_compares_with_the_note_of_that_moment(self):
        """2 つの音の高さが離れていても、それぞれの音と比べる。"""
        lead = np.concatenate([np.full(50, hz(60)), np.full(50, hz(72))])
        got = sk.Follow(lead, [{"start": 0.0, "end": 0.5, "pitch": 60}, {"start": 0.5, "end": 1.0, "pitch": 72}]).pitch(self.times, np.full(86, 66.0))
        np.testing.assert_allclose(got[[10, 75]], [60, 72], atol=1e-3)

    def test_keeps_the_prediction_where_the_song_is_silent_or_far(self):
        """歌が黙っている所、オクターブ読み違えた所、曲の始まりより前は、合成の予測のまま。"""
        for lead, times in ((np.zeros(100), self.times), (np.full(100, hz(81)), self.times), (np.full(100, hz(69.4)), self.times - 5)):
            style = sk.Follow(lead, self.notes)
            np.testing.assert_allclose(style.pitch(times, np.full(86, 69.0)), 69.0)
            self.assertFalse(style.used[0].any())

    def test_does_not_jump_at_a_join(self):
        lead = np.full(100, hz(71.0))
        lead[50:] = 0
        got = sk.Follow(lead, self.notes).pitch(self.times, np.full(86, 69.0))
        self.assertEqual((round(got[0], 2), round(got[-1], 2)), (71.0, 69.0))
        self.assertLess(np.abs(np.diff(got)).max(), 0.5)


class Breaks(unittest.TestCase):
    sr = 44100
    notes = [{"start": 10.0, "end": 10.4, "line": 1, "word_end": False, "kana": "か", "phonemes": ["k", "a"]},
             {"start": 10.4, "end": 10.8, "line": 1, "word_end": True, "kana": "の", "phonemes": ["n", "o"]}]
    score = {"duration": 12.0, "sections": [{"label": "A", "notes": [{**n, "pitch": 69} for n in notes]}]}

    def voice(self, quiet):
        """9.9 秒から始まる 1 秒の声。10.4 秒の前後 quiet 秒だけ黙る。"""
        t = 9.9 + np.arange(self.sr) / self.sr
        return (0.3 * np.sin(2 * np.pi * 440 * t) * (np.abs(t - 10.4) > quiet / 2)).astype(np.float32)

    def test_finds_a_break_inside_a_word(self):
        self.assertEqual([sk.torn(self.voice(q), self.sr, 9.9, self.notes) for q in (0, 0.03, 0.2)], [0, 0, 1])
        self.assertEqual(sk.torn(self.voice(0.2), self.sr, 9.9, [{**n, "word_end": True} for n in self.notes]), 0)      # 言葉の切れ目なら、息継ぎ

    def test_sings_a_broken_phrase_again(self):
        """切れたら歌い直し、切れなかった声を使う。何度歌っても切れるなら、TRIES 回でやめる。"""
        for quiet, times in (((0,), 1), ((0.2, 0), 2), ((0.2, 0.2, 0.2, 0.2), sk.TRIES)):
            left, sung = list(quiet), []

            class Stub:
                sample_rate = self.sr

                def render_phrase(_, phrase, steps, style):
                    style.pitch(np.array([10.0]), np.array([69.0]))
                    sung.append(left.pop(0))
                    return self.voice(sung[-1]), 9.9
            song, _ = sk.whole(Stub(), self.score, np.zeros(1200), 12.0)
            self.assertEqual((len(sung), len(song)), (times, 12 * 48000))
            self.assertEqual(float(np.abs(song[int(10.38 * 48000):int(10.42 * 48000)]).max()) > 0.1, min(sung) == 0)


class Voices(unittest.TestCase):
    def test_stays_inside_what_the_voice_has_learned(self):
        for key, d in sk.DESIGNS.items():
            self.assertRegex(key, r"^[a-z]+$")                            # ファイルとフォルダの名前に使う
            self.assertTrue(-1 <= d.thin <= 1 and -2 <= d.floor <= 0, key)
            self.assertIn("コシラズ", d.credit)                            # 規約で要る表記
            self.assertTrue(d.terms.startswith("http"))

    def test_measures_which_voice_is_deeper(self):
        """響きの山を 3 半音下げた声は、-3 半音と出る。"""
        import voice_depth as vd
        f = np.fft.rfftfreq(2 * vd.SIZE, 1 / vd.RATE)
        voice = lambda k: sum(np.exp(-0.5 * ((f - c * k) / 150) ** 2) for c in (700, 1500, 2800, 4000))  # noqa: E731
        self.assertAlmostEqual(vd.depth([voice(1.0)], [voice(2 ** (-3 / 12))])[0], -3.0, delta=0.3)
        self.assertAlmostEqual(vd.depth([voice(1.0)], [voice(1.0)])[0], 0.0, delta=0.1)

    def test_every_sample_has_a_recipe(self):
        """コシラズで作らない声は、曲を作る AI への頼み方が残っている。見本は git に入らないので、これが無いと作り直せない。"""
        import flash_lead
        made = [k for k, d in sk.DESIGNS.items() if not d.thin]
        self.assertEqual(made, ["low", "gentle", "power", "diva", "pro"])
        self.assertEqual([k for k in made if "sung in Japanese by a" not in flash_lead.STYLES[k]], [])


if __name__ == "__main__":
    unittest.main()
