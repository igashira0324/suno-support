"""song_key.py (伴奏ごとキーを変える) の確かめ。数秒で終わる。  server/venv test_song_key.py"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

import hear
import song_key


def tune(*pitches, start=10.0, each=0.5):
    return [(start + k * each, start + (k + 1) * each, p) for k, p in enumerate(pitches)]


class Suggesting(unittest.TestCase):
    wide = tune(*[65, 67, 72, 79] * 5, *[70, 77, 81, 84] * 5)                        # ファ4〜ド6。1 オクターブ下げても上げても、端が声の音域から出る

    def test_a_wide_tune_gets_a_key_it_fits(self):
        found = song_key.suggest(self.wide, [(10, 30)])
        self.assertGreater(found["now"], song_key.NEED)
        out, middle = song_key.unfit([(b - a, p) for a, b, p in self.wide], found["steps"])
        self.assertLessEqual(out, song_key.FINE)
        for other in range(-song_key.MOST, song_key.MOST + 1):                        # 歌えるキーのうち、いちばん高く歌える
            o, m = song_key.unfit([(b - a, p) for a, b, p in self.wide], other)
            self.assertTrue(o > song_key.FINE or m <= middle, other)

    def test_nothing_to_say(self):
        self.assertIsNone(song_key.suggest(tune(*[60, 64, 67, 72] * 5), [(10, 20)]))   # いまのままで歌える
        self.assertIsNone(song_key.suggest(tune(*[82, 84, 86] * 5), [(10, 20)]))       # 高いだけの旋律は、オクターブを移せば歌える
        self.assertIsNone(song_key.suggest(tune(*[48, 60, 72, 84, 96] * 5), [(10, 30)]))     # 4 オクターブは、どのキーでも入らない
        self.assertIsNone(song_key.suggest(self.wide, [(100, 120)]))                   # 歌わない所の旋律は見ない


class Moving(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        patcher = mock.patch.object(hear, "HERE", self.base / "v4")
        patcher.start()
        self.addCleanup(patcher.stop)
        t = np.arange(48000 * 3) / 48000                                                # 0.5 秒ごとに打つ、ラ3 (220 Hz)
        self.song = self.base / "a.wav"
        sf.write(str(self.song), np.stack([0.4 * np.sin(2 * np.pi * 220 * t) * np.exp(-8 * (t % 0.5))] * 2, 1), 48000, subtype="PCM_16")

    def test_the_pitch_moves_and_the_time_does_not(self):
        out = self.base / "deep" / "b.wav"
        song_key.main([str(self.song), "--steps", "-6", "--out", str(out)])
        (x, _), (y, rate) = (sf.read(str(p), always_2d=True) for p in (self.song, out))
        self.assertEqual((y.shape, rate, [p.name for p in out.parent.iterdir()]), (x.shape, 48000, ["b.wav"]))
        top = lambda z: float(np.fft.rfftfreq(len(z), 1 / 48000)[np.abs(np.fft.rfft(z[:, 0])).argmax()])  # noqa: E731
        self.assertAlmostEqual(12 * np.log2(top(y) / top(x)), -6, delta=0.3)
        env = lambda z: np.convolve(z[:, 0] ** 2, np.ones(480), "same")[::48]  # noqa: E731
        a, b = np.maximum(0, np.diff(env(x))), np.maximum(0, np.diff(env(y)))
        lag = int(np.argmax([a[100:-100] @ b[100 + k:len(b) - 100 + k] for k in range(-60, 61)])) - 60
        self.assertLessEqual(abs(lag), 12)                                              # ミリ秒。本物のピアノでは 3 ms まで

    def test_the_reference_pitch_becomes_440(self):
        """基準が 20 セント高い伴奏は、キーを変えたあと、ちょうどの高さになる。音程のない音は、頼まれたぶんだけ動かす。"""
        t = np.arange(48000 * 6) / 48000
        chord = sum(np.sin(2 * np.pi * 220 * 2 ** ((k + 0.2) / 12) * t) for k in (0, 3, 7, 12)) * 0.1 * np.exp(-4 * (t % 0.5))
        noise = 0.1 * np.random.default_rng(3).standard_normal(len(t))
        for sound, off in ((chord, 0.2), (noise, 0.0)):
            sf.write(str(self.song), np.stack([sound] * 2, 1), 48000, subtype="PCM_24")
            out = self.base / "tuned.wav"
            self.assertAlmostEqual(song_key.move(self.song, -6, out), off, delta=0.02)
            y, rate = song_key.load(out)
            self.assertAlmostEqual(song_key.tuning(y, rate), 0.0, delta=0.02)

    def test_what_was_heard_moves_too(self):
        lab = hear.lead_heard(self.song)
        lab.parent.mkdir(parents=True)
        lab.write_text("1.0\t1.5\t62\t1\n1.5\t2.0\t69\t1\n", encoding="utf-8")
        (lab.parent / "chord.lab").write_text("0.0\t1.0\tN\n1.0\t2.0\tD:min7/b3\n", encoding="utf-8")
        (lab.parent / "key.lab").write_text("0.0\t2.0\tD:minor\n", encoding="utf-8")
        out = self.base / "b.wav"
        song_key.main([str(self.song), "--steps", "-6", "--out", str(out)])
        there = hear.lead_heard(out)
        self.assertNotEqual(there, lab)
        self.assertEqual(there.read_text(encoding="utf-8"), "1.0\t1.5\t56\t1\n1.5\t2.0\t63\t1\n")
        self.assertEqual((there.parent / "chord.lab").read_text(encoding="utf-8"), "0.0\t1.0\tN\n1.0\t2.0\tG#:min7/b3\n")
        self.assertEqual((there.parent / "key.lab").read_text(encoding="utf-8"), "0.0\t2.0\tG#:minor\n")
        self.assertEqual([p.name for p in there.parent.parent.iterdir()], ["sheetsage"])

    def test_names(self):
        self.assertEqual([song_key.renamed(x, 3) for x in ("Bb:maj", "A:min", "F#/3", "X", "C:7")], ["Db:maj", "C:min", "A/3", "X", "Eb:7"])


if __name__ == "__main__":
    unittest.main()
