"""line_up.py の確かめ。合成した「歌」(子音 = 短い雑音、母音 = 倍音) の歌い始めを、わかっている量だけずらして、測れるか・直せるかを見る。10 秒で終わる。  server/venv test_line_up.py"""
import unittest

import numpy as np

import line_up as L

RATE, STEP = L.RATE, 0.36
SHIFTS = (0.03, -0.04, 0.06, 0.0, -0.05, 0.045, 0.0, -0.03, 0.055, 0.02)      # 文字ごとのずれ (秒。+ は遅い)
TUNE = (60, 62, 64, 62, 67, 65, 64, 62, 64, 60)


def score_of(starts, tune=TUNE) -> dict:
    ends = [*starts[1:], starts[-1] + 0.5]
    return {"sections": [{"notes": [{"start": a, "end": b, "pitch": p, "kana": "あ", "line": 0} for a, b, p in zip(starts, ends, tune)]}], "duration": ends[-1] + 0.5}


def sing(starts, tune=TUNE, colour: float = 1.0, seed: int = 1) -> np.ndarray:
    """starts = 母音の頭 (秒)。文字ごとに違う母音と子音。colour = 声の質 (母音の響きの高さの倍率)。"""
    noise = np.random.default_rng(seed)
    y = 1e-4 * noise.normal(size=int((starts[-1] + 1.0) * RATE))
    for k, (a, p) in enumerate(zip(starts, tune)):
        letter = np.random.default_rng(100 + k)
        first, second, hiss = letter.uniform(300, 800), letter.uniform(1000, 2600), letter.uniform(0.2, 0.9)
        b = starts[k + 1] - 0.05 if k + 1 < len(starts) else a + 0.5
        i, j = int(a * RATE), int(b * RATE)
        t, hz = np.arange(j - i) / RATE, 440 * 2 ** ((p - 69) / 12)
        voice = sum((np.exp(-((h * hz - first * colour) / 160) ** 2) + 0.6 * np.exp(-((h * hz - second * colour) / 260) ** 2) + 0.02) * np.sin(2 * np.pi * h * hz * t) for h in range(1, int(7000 / hz)))
        y[i:j] += 0.2 * voice * np.minimum(1, np.minimum(t, t[::-1]) / 0.012)
        burst = noise.normal(size=int(0.045 * RATE))
        burst = np.concatenate([[0.0], np.diff(burst)]) * hiss + burst * (1 - hiss)                 # 文字ごとに違う高さの雑音
        y[i - len(burst):i] += 0.05 * burst * np.hanning(len(burst))
    return y.astype(np.float32)


class LineUp(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.beat = [0.5 + STEP * k for k in range(len(TUNE))]
        cls.score = score_of(cls.beat)
        cls.guide = L.shape(sing(cls.beat))
        cls.loose = sing([t + s for t, s in zip(cls.beat, SHIFTS)], colour=1.08, seed=2)            # 別の声で、ばらばらに歌った

    def test_each_syllable_is_measured(self) -> None:
        rows = [r for part in L.starts_of(self.score, self.guide, L.shape(self.loose)) for r in part]
        self.assertEqual(len(rows), len(TUNE))
        for row, shift in zip(rows, SHIFTS):
            self.assertAlmostEqual(row.lag, shift, delta=0.012, msg=str(row))
            self.assertGreater(row.like, L.SURE)

    def test_the_voice_is_put_on_the_beat_without_holes(self) -> None:
        out, note = L.lined_up(self.loose, RATE, self.score, self.guide)
        self.assertEqual(len(out), len(self.loose))
        self.assertGreater(note["before"]["off"], 0.5)
        self.assertEqual((note["after"]["off"], note["holes"]), (0.0, []))
        for k in (2, 4, 8):                                                                         # 音の高さは変わらない
            a = int((self.beat[k] + 0.08) * RATE)
            piece = out[a:a + int(0.16 * RATE)]
            peak = np.abs(np.fft.rfft(piece * np.hanning(len(piece)), 1 << 17))
            hz, at = 440 * 2 ** ((TUNE[k] - 69) / 12), np.fft.rfftfreq(1 << 17, 1 / RATE)
            near = (at > hz * 0.9) & (at < hz * 1.1)
            self.assertLess(abs(12 * np.log2(at[near][peak[near].argmax()] / hz)), 0.1)

    def test_a_voice_already_on_the_beat_is_left_alone(self) -> None:
        tight = sing(self.beat, colour=1.08, seed=3)
        out, _ = L.lined_up(tight, RATE, self.score, self.guide)
        self.assertLess(float(np.abs(out - tight)[RATE // 4:-RATE // 4].max()), 1e-3)

    def test_an_unclear_syllable_follows_its_neighbours(self) -> None:
        rows = [L.Start(0.0, "あ", 0, 0.05, 0.9), L.Start(0.3, "い", 0, -0.15, 0.1), L.Start(0.6, "う", 0, 0.03, 0.9), L.Start(0.9, "え", 0, 0.002, 0.9)]
        np.testing.assert_allclose(L.settled(rows), [0.05, 0.04, 0.03, 0.0], atol=1e-9)
        self.assertEqual(L.settled([rows[1]]), [0.0])                                              # はっきりした文字が無ければ、動かさない

    def test_time_never_runs_backwards(self) -> None:
        """となりどうしで、遅れと早まりが入れかわっても、同じ所を 2 度鳴らすことも、飛ばすこともない。"""
        parts = [[L.Start(1.0 + 0.12 * k, "あ", 0, 0.1 * (-1) ** k, 0.9) for k in range(8)], [L.Start(4.0, "あ", 1, -0.05, 0.9)]]
        to, source = L.knots(parts, 6.0)
        pace = np.diff(source) / np.diff(to)
        self.assertGreaterEqual(pace.min(), 1 - L.PULL - 1e-6)
        self.assertLessEqual(pace.max(), 1 + L.PULL + 1e-6)
        self.assertEqual((to[0], to[-1]), (0.0, 6.0))
        self.assertAlmostEqual(float(np.interp(0.5, to, source)), 0.5, places=6)                    # 歌のはじまる前は、そのまま


class Steered(unittest.TestCase):
    """声を作り直すときに使う、高さの線。1 秒に 100 個。"""

    def setUp(self) -> None:
        t = np.arange(300) / 100
        self.hz = lambda semitones: 440 * 2 ** (np.asarray(semitones, float) / 12)
        self.guide = np.where(t < 1.5, 0.0, 4.0)                                                    # 1.5 秒で 4 半音上がる
        self.sway = 0.25 * np.sin(2 * np.pi * 5.5 * t)
        self.late = np.where(t < 1.62, 0.0, 4.0) + self.sway                                        # 0.12 秒遅れて上がり、ビブラートが付いている

    def semitones(self, hz: np.ndarray) -> np.ndarray:
        return 12 * np.log2(np.maximum(hz, 1) / 440)

    def test_the_turn_is_on_the_beat_and_the_vibrato_stays(self) -> None:
        got = self.semitones(L.steered(self.hz(self.late), self.hz(self.guide)))
        self.assertLess(np.abs(got[152:160] - 4.0).max(), 0.6)                                      # 遅れていた所も、もう上の音
        self.assertLess(np.abs(got[140:148]).max(), 0.6)
        held = got[200:280] - 4.0
        self.assertGreater(np.std(held), 0.6 * np.std(self.sway[200:280]))                           # 揺れは残る

    def test_unvoiced_octaves_and_a_silent_guide(self) -> None:
        own = self.hz(self.late + 12.0)                                                             # 1 オクターブ上に読み違えた
        own[100:110] = 0
        guide = self.hz(self.guide)
        guide[220:280] = 0                                                                          # 物差しが黙っている所
        got = L.steered(own, guide)
        self.assertTrue((got[100:110] == 0).all())
        self.assertLess(np.abs(self.semitones(got[20:90])).max(), 0.5)
        np.testing.assert_allclose(got[240:260], own[240:260], rtol=1e-5)
        silent = np.zeros(300)
        np.testing.assert_allclose(L.steered(own, silent), own, rtol=1e-5)

    def test_only_the_sung_parts_go_to_the_conversion(self) -> None:
        """voice_swap.py は、長い休みを抜いた声を変換に渡す。高さの線も、同じ所を抜く。"""
        from voice_swap import height_of
        line = np.arange(1000, dtype=np.float32)
        got = height_of([(1.0, 2.0, 0.0), (5.0, 5.5, 1.3)], line, 1.8)
        self.assertEqual(len(got), 180)
        np.testing.assert_allclose(got[:100], line[100:200])
        self.assertTrue((got[100:130] == 0).all())
        np.testing.assert_allclose(got[130:180], line[500:550])


if __name__ == "__main__":
    unittest.main()
