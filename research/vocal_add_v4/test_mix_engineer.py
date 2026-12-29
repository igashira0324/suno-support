"""mix_ear.py (数字で聴く耳) と mix_engineer.py (AI ミックス) の確かめ。曲は使わず、作った音だけで (10 秒)。  server/venv test_mix_engineer.py"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import make_song
import mix_ear as ear
import mix_engineer as me

SR = me.HALF                                                            # つまみを決めるときと同じ細かさ
LONG = 14.0
N = int(LONG * SR)
T = np.arange(N) / SR
LINES = [me.Line(100, 1.0, 3.6, "一行め", "Verse 1", "verse"), me.Line(101, 4.4, 7.0, "二行め", "Verse 1", "verse"), me.Line(200, 9.0, 12.0, "三行め", "Chorus", "chorus")]
SPANS = [(a.start, a.end) for a in LINES]


def tone(hz, level=0.1, side=0.0, spans=((0.0, LONG),), partials=8):
    """倍音のある音。side = 左右で向きを逆にする割合。"""
    x = sum(np.sin(2 * np.pi * hz * k * T + k) / k for k in range(1, partials + 1)) * level
    on = np.zeros(N)
    for a, b in spans:
        on[int(a * SR):int(b * SR)] = 1
    on = np.convolve(on, np.hanning(481) / np.hanning(481).sum(), "same")
    return np.stack([x * (1 + side), x * (1 - side)]).astype(np.float32) * on.astype(np.float32)


def noise(level=0.05, seed=0):
    x = np.random.default_rng(seed).standard_normal((2, N)) * level
    return x.astype(np.float32)


def pitch(hz):
    return np.full(int(LONG * 100), float(hz))


def total(x):
    return sum(x.values())


class Ear(unittest.TestCase):
    def test_the_half_rate_copy_reads_the_same(self):
        """半分の細かさの写しで測っても、同じ値になる (つまみを決めるあいだは、写しで測る)。"""
        t = np.arange(48000 * 3) / 48000
        x = sum(np.sin(2 * np.pi * 220 * k * t + k) / k for k in range(1, 30)).astype(np.float32) * 0.05
        whole = ear.listen(np.stack([x, x * 0.5]), 48000)
        import librosa
        half = ear.listen(librosa.resample(np.stack([x, x * 0.5]), orig_sr=48000, target_sr=24000, res_type="soxr_hq"), 24000)
        at = slice(20, 100)
        self.assertAlmostEqual(float(ear.db(whole.loud[at].mean())), float(ear.db(half.loud[at].mean())), delta=0.1)
        self.assertAlmostEqual(ear.width(whole, at), ear.width(half, at), delta=0.1)
        self.assertAlmostEqual(ear.bright(whole, at), ear.bright(half, at), delta=0.2)

    def test_level_and_width(self):
        voice, backing = ear.listen(tone(220, 0.2), SR), ear.listen(tone(220, 0.1), SR)
        on = ear.frames(SPANS, len(voice.loud))
        self.assertAlmostEqual(ear.level(voice, backing, on), 6.0, delta=0.1)
        self.assertLess(ear.width(voice, on), -40)                                   # まん中だけの音
        self.assertAlmostEqual(ear.width(ear.listen(tone(220, 0.2, side=0.5), SR), on), -6.0, delta=0.2)

    def test_a_louder_voice_is_clearer(self):
        backing = ear.listen(noise(0.05), SR)
        shares = [float(ear.clear(ear.listen(noise(x, 1), SR), backing).mean()) for x in (0.0005, 0.02, 0.05, 0.2, 5.0)]
        self.assertEqual(shares, sorted(shares))
        self.assertAlmostEqual(shares[0], 0.0, delta=0.01)
        self.assertAlmostEqual(shares[2], 0.5, delta=0.03)                           # 同じ大きさなら、半分
        self.assertAlmostEqual(shares[-1], 1.0, delta=0.01)

    def test_hears_an_instrument_doubling_the_voice(self):
        """伴奏が歌と同じ高さを弾くと大きく、違う高さなら小さい。1 オクターブ上で重ねても分かる。"""
        on = np.zeros(int((LONG - 0.2) * ear.RATE), bool)
        on[50:500] = True
        got = {hz: ear.unison(tone(hz) + noise(0.002), pitch(220), on, SR) for hz in (220, 440, 311)}
        self.assertGreater(got[220], 15)
        self.assertGreater(got[440], 5)
        self.assertLess(got[311], 0)
        self.assertEqual(ear.unison(tone(220), pitch(0), on, SR), 0.0)                # 歌の高さが分からなければ、数えない

    def test_phrases_from_the_pitch(self):
        f0 = np.zeros(1000)
        f0[100:300], f0[320:400], f0[600:610], f0[700:900] = 220, 220, 220, 330
        self.assertEqual(ear.runs(f0), [(1.0, 4.0), (7.0, 9.0)])                       # 短い切れ目はつなぎ、短すぎる音は数えない


class Lines(unittest.TestCase):
    def test_a_curve_holds_each_line(self):
        got = me.curve(LINES, [2.0, -1.0, 0.5], N, SR)
        at = lambda t: float(got[int(t * SR)])  # noqa: E731
        for line, want in zip(LINES, (2.0, -1.0, 0.5)):
            self.assertAlmostEqual(at(line.start + 0.1), want, delta=0.05)
            self.assertAlmostEqual(at(line.end - 0.1), want, delta=0.05)
        rest = me.curve(LINES, [2.0, 2.0, 2.0], N, SR, rest=0.0)
        self.assertAlmostEqual(float(rest[int(8.2 * SR)]), 0.0, delta=0.05)

    def test_the_melody_instrument_comes_back(self):
        """歌っているあいだは下げ、短い休みでは戻しきらず、長い休みでは、もとの大きさに戻る。"""
        got = me.held(LINES, [10.0, 10.0, 4.0], N, SR)
        at = lambda t: float(got[int(t * SR)])  # noqa: E731
        self.assertAlmostEqual(at(2.0), 10.0, delta=0.2)
        self.assertGreater(at(4.0), 5.0)
        self.assertLess(at(8.6), 2.0)
        self.assertAlmostEqual(at(11.0), 4.0, delta=0.2)
        self.assertGreaterEqual(float(got.min()), 0.0)
        self.assertLess(float(np.abs(np.diff(got)).max()) * SR, 60)                    # 1 秒に 60 dB より急には動かない (プツッと鳴らない)


class Parts(unittest.TestCase):
    def test_carving_only_lowers_the_word_range(self):
        backing = np.stack([np.pad(x, (0, N)) for x in noise(0.05)])                   # carve は 48 kHz
        voice = np.stack([np.pad(x, (0, N)) for x in noise(0.05, 1)])
        less = me.carve({"other": backing}, voice, backing, 5.0)["other"]
        was, now = ear.listen(backing), ear.listen(backing - less)
        on = slice(20, 300)
        change = ear.db(now.bands[on].mean(0)) - ear.db(was.bands[on].mean(0))
        self.assertLess(float(change[5:17].max()), -1.5)                               # 400 Hz〜5 kHz は下がる
        self.assertGreater(float(change.min()), -5.3)
        self.assertGreater(float(change[0]), -0.3)                                     # 低音は、そのまま
        self.assertLess(float(change.max()), 0.3)

    def test_reverb_steps_back_while_singing(self):
        got = me.breathing(np.stack([np.pad(x, (0, 2 * me.SR))[:7 * me.SR] for x in tone(220, 0.2, spans=((0.0, 3.0),))]))
        self.assertAlmostEqual(float(got[me.SR]), 0.6, delta=0.02)
        self.assertAlmostEqual(float(got[5 * me.SR]), 1.0, delta=0.02)

    def test_a_dark_song_keeps_its_voice_dark(self):
        """伴奏が暗い曲では、歌の明るさの目標も下げる。明るい曲でも、決めた目標より上げない。"""
        aim = me.AIMS["voice_bright"]
        self.assertEqual(me.aims_of(-6.0)["voice_bright"], aim)
        self.assertAlmostEqual(me.aims_of(-25.0)["voice_bright"].want, -22.0)


def studio(melody=0.06, loud=0.12, hum=0.01):
    """作った曲: 歌 (220 Hz)、同じ旋律を重ねるシンセ、別の和音を弾くピアノ、低音。"""
    voice = tone(220, loud, spans=SPANS, partials=48)
    synth, piano, bass = tone(220, melody), tone(262, 0.06, side=0.3), tone(55, 0.1, partials=3)
    crumbs = noise(hum, 3)
    stems = {"other": synth, "piano": piano, "bass": bass}
    backing = total(stems) + crumbs
    song = me.Song("song", {}, {"sections": [], "tempo": 120}, {"sections": []}, LINES, voice, [], backing, stems, pitch(220))
    quiet, late = np.zeros_like(voice), sum(np.roll(voice, int(s * SR), 1) * 0.3 for s in (0.2, 0.35, 0.5))
    desk = me.Desk(SR, voice, voice * 0.05, tone(221, loud, side=3.0, spans=SPANS, partials=48), late, late, quiet, np.ones(N, np.float32), {"alto": tone(165, loud, spans=SPANS[2:])}, {"alto": quiet}, backing, stems,
                   {"other": synth, "piano": quiet}, {"other": quiet, "piano": piano * 0.4})
    return song, desk


class Mixing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.song, cls.desk = studio()
        cls.faders, cls.rounds, cls.why = me.balance(cls.song, cls.desk)

    def test_reaches_the_level_and_the_melody_steps_back(self):
        first, last = self.rounds[0]["got"], self.rounds[-1]["got"]
        self.assertTrue(me.AIMS["level"].low <= last["level"] <= me.AIMS["level"].high, last)
        self.assertGreater(float(self.faders.tune.min()), 2.0)
        self.assertLess(last["unison"], float(self.why["raw"].unison.mean()) - 1.5)
        self.assertLessEqual(len(self.rounds[-1]["off"]), len(self.rounds[0]["off"]), first)

    def test_never_past_the_limits(self):
        """目標に届かなくても、かけすぎない。伴奏は、決めた量より痩せない。"""
        f = self.faders
        self.assertLessEqual(float(f.tune.max()), me.LIMITS["tune"])
        self.assertLessEqual(float(np.abs(f.lifts).max()), me.LIMITS["lift"])
        self.assertLessEqual(max(f.wide, f.space), me.LIMITS["wide"])
        self.assertLessEqual(max(float(x.max()) for x in f.carve.values()), 1.0)
        self.assertGreater(float(self.why["last"].thin.min()), -me.LIMITS["thin"] - 0.7)

    def test_the_tracks_add_up_to_the_song(self):
        """トラックを足すと、できた曲になる (DAW に並べても、同じ曲から始められる)。下げる量が 0 なら、伴奏は 1 サンプルも変わらない。"""
        voices, less = me.compose(self.song.lines, self.desk, self.faders)
        tracks = me.tracks_of(self.song.lines, self.desk, self.faders)
        self.assertEqual(list(tracks), ["lead", "space", "alto", "guide", "piano", "other", "bass", "rest"])
        np.testing.assert_allclose(total(tracks), total(voices) + self.desk.backing - total(less), atol=1e-6)
        up = {k: np.repeat(x, 2, 1) for k, x in tracks.items()}                         # master は 48 kHz
        mix, parts, note = me.master(up)
        self.assertLess(float(np.abs(total(parts) - mix).max()), 2e-3)
        self.assertLessEqual(note["glue"], me.LIMITS["glue"])
        self.assertLessEqual(float(np.abs(mix).max()), 10 ** (-0.9 / 20))
        still = me.Faders(LINES, ["other", "piano"])
        for k in still.carve:
            still.carve[k][:] = 0
        _, nothing = me.compose(self.song.lines, self.desk, still)
        self.assertLess(max(float(np.abs(x).max()) for x in nothing.values()), 1e-6)

    def test_the_guide_is_only_there_while_singing(self):
        """歌と同じ旋律を弾く音は、歌っているあいだだけ、1 本のトラックになる。消しても、歌の休む所の楽器は残る。"""
        got = me.tracks_of(self.song.lines, self.desk, self.faders)
        at = lambda t: slice(int(t * SR), int((t + 0.3) * SR))  # noqa: E731
        size = lambda x, t: float(np.abs(x[:, at(t)]).max())  # noqa: E731
        self.assertGreater(size(got["guide"], 2.0), 5 * size(got["other"], 2.0))
        self.assertLess(size(got["guide"], 13.6), 0.2 * size(got["other"], 13.6))

    def test_a_choir_room_is_the_same_split_or_whole(self):
        """コーラスの響きは、パートごとに分けても、足すと、まとめて作ったものと同じ。"""
        from produce import reverb
        parts = {"alto": np.repeat(tone(165, 0.1, spans=SPANS[:1]), 2, 1), "soprano": np.repeat(tone(330, 0.05, spans=SPANS[1:]), 2, 1)}
        np.testing.assert_allclose(total(me.choir_room(parts, 1.5)), reverb(total(parts), 1.5, 0.45, 0.030, 0.35, 5), atol=1e-6)

    def test_a_section_can_ease_one_part(self):
        """主役を隠したパートだけを、その区間だけ下げる。"""
        import copy
        eased = copy.copy(self.faders)
        eased.eased = {(2, "alto"): -6.0}
        was, now = (me.compose(LINES, self.desk, f)[0] for f in (self.faders, eased))
        at = slice(int(10 * SR), int(11 * SR))
        self.assertAlmostEqual(20 * np.log10(np.abs(now["alto"][:, at]).max() / np.abs(was["alto"][:, at]).max()), -6.0, delta=0.2)
        np.testing.assert_allclose(now["lead"], was["lead"])

    def test_names_the_instrument_that_hides_the_words(self):
        song, desk = studio(melody=0.02)
        loud = noise(0.35, 5)
        desk = desk._replace(stems={**desk.stems, "piano": loud}, backing=desk.backing + loud)
        known = ear.hear_all({"voice": desk.lead, "bed": desk.backing, **desk.stems}, SR)
        got = me.by_line(LINES, known["voice"], known["bed"], {k: known[k] for k in desk.stems}, desk.backing, song.f0, SR)
        self.assertEqual(set(got.hider), {"piano"})
        np.testing.assert_allclose(got.thin, 0, atol=1e-9)


class Files(unittest.TestCase):
    """書き出し。音は作らず、小さなファイルで。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        for target, name, value in ((me, "HERE", base), (make_song, "HERE", base), (make_song, "OLD", base / "v3"), (make_song, "OUTPUTS", base / "out")):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        (base / "a.wav").write_bytes(b"x")
        make_song.set_source("t", base / "a.wav", "[Verse 1]\nあ")
        self.base, self.made, self.of = base, base / "work" / "t" / "song_v6_ai", base / "work" / "t" / "song_v6"
        for folder in (self.made, self.of):
            folder.mkdir(parents=True)

    def mixed(self, text: bytes, sung: float) -> dict:
        """sung = 歌ができた時刻 (いまからの秒)"""
        for name in ("render.wav", "vocals.wav"):
            (self.made / name).write_bytes(text)
        (self.of / "render.wav").write_bytes(b"x")
        os.utime(self.of / "render.wav", (time.time() + sung,) * 2)

        def convert(command, **more):
            Path(command[-1]).write_bytes(Path(command[command.index("-i") + 1]).read_bytes())
        with mock.patch.object(me.subprocess, "run", convert):
            return me.export("t", "song_v6")

    def test_mixing_again_replaces_and_singing_again_keeps(self):
        """同じ歌を混ぜ直したら置き替わり、歌い直したあとなら、前の歌のものは日付をつけて残る。"""
        out = self.mixed(b"first", -60)
        self.assertEqual({out[k].read_bytes() for k in ("mix", "vocals", "wav")}, {b"first"})
        self.mixed(b"second", -60)
        self.assertEqual(sorted(p.read_bytes() for p in (self.base / "out").iterdir()), [b"second"] * 3)
        self.mixed(b"third", 60)
        self.assertEqual({out[k].read_bytes() for k in ("mix", "vocals", "wav")}, {b"third"})
        old = [p.name for p in (self.base / "out").iterdir() if p.read_bytes() == b"second"]
        self.assertEqual(len(old), 3)
        self.assertTrue(all(make_song.re.search(r"_v6_ai(_vocals)?_\d{4}-\d{4}\.(mp3|wav)$", x) for x in old), old)

    def test_remembers_what_was_moved(self):
        """歌い直したあとも、ミキサーで動かした音量で混ぜる (--keep)。選んだ候補は、前の歌のものなので使わない。アプリが渡した内容でも同じ。"""
        self.assertEqual(me.moves_for("t", "song_v6", keep=True), me.mix_desk.nothing())
        moves = {"tracks": {"lead": {"gain": 1.0}}, "blocks": {}, "takes": {"100": "take2"}}
        (self.made / "mix.json").write_text(json.dumps({"moves": moves, "sung": "first"}), encoding="utf-8")
        (self.base / "asked.json").write_text(json.dumps({"takes": {"100": "take3"}}), encoding="utf-8")
        with mock.patch.object(me, "sung_in", return_value="first"):
            self.assertEqual(me.moves_for("t", "song_v6", keep=True), moves)
            self.assertEqual(me.moves_for("t", "song_v6"), me.mix_desk.nothing())
            self.assertEqual(me.moves_for("t", "song_v6", self.base / "asked.json")["takes"], {"100": "take3"})
        with mock.patch.object(me, "sung_in", return_value="second"):
            self.assertEqual(me.moves_for("t", "song_v6", keep=True), {**moves, "takes": {}})
            self.assertEqual(me.moves_for("t", "song_v6", self.base / "asked.json"), me.mix_desk.nothing())


if __name__ == "__main__":
    unittest.main()
