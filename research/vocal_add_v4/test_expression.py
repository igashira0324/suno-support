"""singing_style.py・ornament.py・air.py・phrase_check.py・legato.py・tune.py・keep_clear.py・flash_lead.py・mixdown.py・noise_check.py の確かめ。15 秒ほど。  server/venv test_expression.py"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3"), str(HERE.parents[1] / "server")]
import air  # noqa: E402
import chorus_check  # noqa: E402
import flash_lead  # noqa: E402
import judge  # noqa: E402
import keep_clear  # noqa: E402
import legato  # noqa: E402
import mixdown  # noqa: E402
import noise_check  # noqa: E402
import ornament as orn  # noqa: E402
import phrase_check  # noqa: E402
import tune  # noqa: E402
from singing_style import Style  # noqa: E402

SR = 24000


def note(start, end, pitch, line=100, kana="か", phonemes=("k", "a"), word_end=False):
    return {"start": start, "end": end, "pitch": pitch, "line": line, "kana": kana, "phonemes": list(phonemes), "word_end": word_end}


def song(notes, kind="chorus"):
    return {"sections": [{"section": 1, "label": "x", "start": notes[0]["start"], "end": notes[-1]["end"], "notes": notes}]}, [kind], [0]


def tone(score, seconds, vibrato=0.0):
    """楽譜どおりの高さで鳴る、倍音のある音。返すのは (波形, f0, 1 秒あたりのコマ数)"""
    t = np.arange(int(seconds * SR)) / SR
    pitch, on = np.zeros(len(t)), np.zeros(len(t))
    for n in score["sections"][0]["notes"]:
        k = (t >= n["start"]) & (t < n["end"])
        pitch[k], on[k] = n["pitch"] + vibrato * np.sin(2 * np.pi * 5.8 * t[k]), 1
    hz = np.where(on > 0, 440 * 2 ** ((pitch - 69) / 12), 0)
    phase = 2 * np.pi * np.cumsum(hz) / SR
    y = sum(np.sin(m * phase) / m for m in range(1, 12)) * on * 0.1
    return y.astype(np.float32), hz[:: SR // 100], 100.0


def heard(y, a, b):
    """a〜b 秒の高さ (MIDI) を 10 ms ごとに。"""
    import librosa
    f = librosa.yin(y, fmin=120, fmax=900, sr=SR, frame_length=1024, hop_length=SR // 100)
    return 69 + 12 * np.log2(f[int(a * 100):int(b * 100)] / 440)


class StyleTest(unittest.TestCase):
    notes = [note(1.0, 1.3, 60), note(1.3, 1.6, 64), note(1.6, 2.8, 67, word_end=True), note(3.6, 3.9, 62), note(3.9, 4.9, 60, word_end=True)]

    def test_same_seed_same_design(self):
        a, b, c = (Style(*song(self.notes), seed=s).marks for s in (1, 1, 2))
        self.assertEqual(a, b)
        self.assertNotEqual(json.dumps(a), json.dumps(c))

    def test_only_the_wanted_ornaments(self):
        """use で絞っても、残した飾りの場所は変わらない。こぶしとフォールは入らない。"""
        every, few = (Style(*song(self.notes), seed=3, often=1.5, **k) for k in ({}, {"use": ("vibrato", "scoop")}))
        self.assertEqual(few.marks, [m for m in every.marks if m["kind"] in ("vibrato", "scoop")])
        self.assertTrue({m["kind"] for m in every.marks} - {"vibrato", "scoop"})
        self.assertFalse([n for n in few.notes if {"turn", "fall", "over", "dip"} & set(n)])

    def test_long_notes_get_vibrato_and_short_ones_do_not(self):
        s = Style(*song(self.notes), seed=1)
        self.assertEqual([m["at"] for m in s.marks if m["kind"] == "vibrato"], [1.6, 3.9])
        t = np.arange(0, 6, 0.005)
        for n in s.notes:                                                     # ほかの飾りは外して、揺れだけを見る
            for k in ("scoop", "turn", "fall", "over", "dip"):
                n.pop(k, None)
        x = s.pitch(t, np.full(len(t), 67.0)) - 67.0
        self.assertLess(np.abs(x[(t > 1.0) & (t < 1.6)]).max(), 1e-6)
        late = x[(t > 2.2) & (t < 2.7)]
        self.assertGreater(late.max(), 0.35)
        self.assertLess(late.max(), 0.95)
        self.assertAlmostEqual(float(late.mean()), 0.0, delta=0.12)            # 揺れの中心は、音の高さのまま

    def test_louder_in_the_middle_and_fading_at_the_end(self):
        s = Style(*song(self.notes), seed=1)
        t = np.arange(0, 6, 0.005)
        g = s.gain(t)
        self.assertGreater(g[int(2.0 / .005)], g[int(1.02 / .005)])
        self.assertLess(g[int(2.78 / .005)], g[int(2.2 / .005)] - 6)

    def test_quiet_sections_are_softer(self):
        soft, strong = (Style(*song(self.notes, k), seed=1) for k in ("verse", "chorus"))
        t = np.arange(1.0, 2.6, 0.005)
        self.assertLess(soft.gain(t).mean(), strong.gain(t).mean() - 2)
        self.assertLess(soft.tension(t).mean(), strong.tension(t).mean())


class OrnamentTest(unittest.TestCase):
    def test_the_voice_follows_the_design(self):
        score, kinds, keys = song(StyleTest.notes)
        y, f0, rate = tone(score, 6.0)
        style = Style(score, kinds, keys, seed=1)
        out, shift = orn.ornament(y[:, None], SR, f0, rate, style, loud=0.0)
        self.assertEqual(out.shape, (len(y), 1))
        got = heard(out[:, 0], 1.75, 2.45)
        want = 67 + shift[int(1.75 / orn.STEP):int(2.45 / orn.STEP):2]
        n = min(len(got), len(want))
        self.assertLess(np.median(np.abs(got[:n] - want[:n])), 0.15)
        self.assertGreater(np.ptp(got), 0.6)

    def test_time_comes_back_in_the_rests(self):
        """音程を動かすとずれる時間は小さく、次のフレーズの頭までに戻る。"""
        shift = np.zeros(1000)
        shift[100:140] = -2.0
        drift = orn.warp(shift, [450])
        self.assertLess(np.abs(drift).max(), 0.03)
        self.assertGreater(np.abs(drift[399]), 0.005)
        self.assertEqual(np.abs(drift[450:]).max(), 0.0)

    def test_the_end_of_a_word_keeps_its_pitch(self):
        """音程が取れなくなったあとに小さく残る語尾 (0.1 秒) の高さが、ずれた時間を戻すときに跳ね上がらない。"""
        notes = [note(1.0, 2.0, 67, word_end=True), note(2.6, 3.4, 64, word_end=True)]
        score, kinds, keys = song(notes)
        y, _, _ = tone({"sections": [{"notes": [{**notes[0], "end": 2.1}, notes[1]]}]}, 4.0)
        y[int(2.0 * SR):int(2.1 * SR)] *= 0.15
        _, f0, rate = tone(score, 4.0)                                           # 音程の測りでは、語尾は「声なし」
        style = Style(score, kinds, keys, seed=1)
        style.pitch = lambda t, base: base - 2.0 * ((t > 1.0) & (t < 1.2))       # 頭だけ 2 半音下げる = 時間が 0.02 秒ずれる
        out, _ = orn.ornament(y[:, None], SR, f0, rate, style, loud=0.0)
        self.assertLess(np.abs(heard(out[:, 0], 2.02, 2.08) - 67).max(), 0.3)
        self.assertLess(np.abs(heard(out[:, 0], 2.7, 3.3) - 64).max(), 0.1)
        np.testing.assert_allclose(out[int(2.5 * SR):int(3.9 * SR), 0], y[int(2.5 * SR):int(3.9 * SR)], atol=1e-4)      # 次のフレーズは、元の時刻のまま

    def test_natural_vibrato_is_left_alone(self):
        score, kinds, keys = song(StyleTest.notes)
        _, f0, rate = tone(score, 6.0, vibrato=0.4)
        style = Style(score, kinds, keys, seed=1)
        self.assertEqual(orn.keep_natural(style, f0, rate)["vibrato"], 2)
        _, f0, rate = tone(score, 6.0)
        style = Style(score, kinds, keys, seed=1)
        self.assertEqual(orn.keep_natural(style, f0, rate)["vibrato"], 0)

    def test_notes_move_to_where_they_are_sung(self):
        score, _, _ = song(StyleTest.notes)
        late = {"sections": [{**score["sections"][0], "notes": [{**n, "start": n["start"] + 0.05, "end": n["end"] + 0.05} for n in score["sections"][0]["notes"]]}]}
        _, f0, rate = tone(late, 6.0)
        got = [n["start"] for n in orn.as_sung(score, f0, rate)["sections"][0]["notes"]]
        for a, n in zip(got, score["sections"][0]["notes"]):
            self.assertAlmostEqual(a, n["start"] + 0.05, delta=0.021)


    def test_ornaments_end_before_the_voice_does(self):
        """次の子音で声が先に切れる音では、こぶしやフォールを、声が終わる手前に収める。"""
        notes = [note(1.0, 2.0, 67), note(2.0, 2.4, 65, kana="し", phonemes=("sh", "i")), note(2.4, 3.4, 64, word_end=True)]
        score, kinds, keys = song(notes)
        _, f0, rate = tone(score, 5.0)
        f0[int(1.8 * rate):int(1.96 * rate)] = 0                                # 「し」の子音のあいだ。1.96 からは「い」の出だし
        f0[int(3.2 * rate):] = 0                                                # 最後の音も、楽譜より早く終わる
        f0[int(1.4 * rate)] = 0                                                 # 一瞬だけ音程が取れなかった所では、切らない
        sung = orn.as_sung(score, f0, rate)
        got = sung["sections"][0]["notes"]
        self.assertAlmostEqual(got[0]["sung"], 1.8, delta=0.02)
        self.assertAlmostEqual(got[2]["sung"], 3.2, delta=0.02)
        for seed in range(12):
            style = Style(sung, kinds, keys, seed=seed, often=2.0)
            t = np.arange(0, 5, 0.005)
            x = style.pitch(t, np.full(len(t), 66.0)) - 66.0
            for n in style.notes:
                if "turn" in n and n["turn"]["at"] > n["start"] + 0.3:
                    self.assertLess(n["turn"]["at"] + 0.13, n["sung"])
                    self.assertGreater(x[(t > n["turn"]["at"]) & (t < n["turn"]["at"] + 0.09)].max(), 0.8)
                    self.assertLess(x[(t > n["sung"] - 0.06) & (t < n["sung"])].max(), 0.9)          # 残るのは、ビブラートの揺れだけ
                if "fall" in n:
                    self.assertLess(x[int((n["sung"] - 0.01) / 0.005)], -1.2)


class AirTest(unittest.TestCase):
    def test_breath_only_where_there_is_voice(self):
        score, _, _ = song(StyleTest.notes)
        y, f0, rate = tone(score, 6.0)
        n = air.breathe(y, SR, f0, rate, air=1.0) - y
        level = lambda a, b: np.sqrt(np.mean(n[int(a * SR):int(b * SR)] ** 2))  # noqa: E731
        self.assertGreater(level(1.7, 2.7), 20 * level(3.0, 3.5))

    def test_whisper_lowers_the_voice_and_adds_breath(self):
        score, _, _ = song(StyleTest.notes)
        y, f0, rate = tone(score, 6.0)
        out = air.breathe(y, SR, f0, rate, air=0.0, spans=[(1.0, 2.8)])
        S = lambda x, a, b: np.abs(np.fft.rfft(x[int(a * SR):int(b * SR)] * np.hanning(int(b * SR) - int(a * SR))))  # noqa: E731
        f = np.fft.rfftfreq(int(2.7 * SR) - int(1.8 * SR), 1 / SR)
        k = int(np.argmin(np.abs(f - 440 * 2 ** (-2 / 12))))
        self.assertLess(S(out, 1.8, 2.7)[k - 3:k + 4].max(), 0.6 * S(y, 1.8, 2.7)[k - 3:k + 4].max())
        self.assertAlmostEqual(float(np.abs(out[int(4.2 * SR):int(4.8 * SR)] - y[int(4.2 * SR):int(4.8 * SR)]).max()), 0.0, places=4)


class PhraseTest(unittest.TestCase):
    notes = [note(1.0, 1.4, 67, kana="て", phonemes=("t", "e")), note(1.4, 1.8, 69, kana="ら", phonemes=("r", "a"), word_end=True),
             note(1.8, 2.2, 67), note(2.2, 2.6, 65, word_end=True), note(3.0, 3.6, 64, line=101, word_end=True)]

    def broken(self, gap=0.15, second=0.09):
        """1.4 秒の手前 gap 秒と、2.2 秒 (か行) の手前 second 秒を無音にした歌。"""
        score, _, _ = song(self.notes)
        y, _, _ = tone(score, 5.0)
        for end, long in ((1.4, gap), (2.2, second)):
            y[int((end - long) * SR):int(end * SR)] = 0
        return y, score

    def test_time_does_not_drift(self):
        """44.1 kHz の 200 秒目の音が、200 秒目に見える (5 ms を整数のサンプル数に丸めると 0.45 秒ずれる)。"""
        y = np.zeros(44100 * 202, np.float32)
        y[44100 * 200: 44100 * 201] = 0.1
        e = phrase_check.loudness(y, 44100)
        self.assertEqual(int(np.flatnonzero(e > -40)[0]), 200 * 200)

    def test_only_real_breaks_are_counted(self):
        import soundfile as sf
        with tempfile.TemporaryDirectory() as d:
            for gap, cuts in ((0.15, ["て|ら"]), (0.03, [])):
                y, score = self.broken(gap)
                sf.write(f"{d}/x.wav", y, SR)
                got = phrase_check.study(Path(d) / "x.wav", score)
                self.assertEqual([c[1] for c in got["cut"]], cuts)              # か行の前の 90 ms は、発音のためのつまり
                self.assertEqual((got["inside"], got["lines"], got["tight"]), (2, 1, []))

    def test_breaks_are_joined_and_the_rest_is_untouched(self):
        y, score = self.broken(second=0.14)
        out, done = legato.join(y, SR, score)
        self.assertEqual([d["kana"] for d in done], ["て|ら", "か|か"])
        self.assertEqual(len(out), len(y))
        e = phrase_check.loudness(out, SR)
        self.assertGreater(e[int(1.26 * 200):int(1.39 * 200)].min(), e[int(1.1 * 200)] - 12)
        self.assertLess(np.median(np.abs(heard(out, 1.27, 1.37) - 67)), 0.3)
        a, b = phrase_check.silence(e, *score["sections"][0]["notes"][2:4])
        self.assertTrue(0.03 < b - a < 0.08, b - a)                              # か行の前は、短いつまりを残す
        for a, b in ((0.0, 1.0), (1.42, 1.85), (2.22, 5.0)):
            np.testing.assert_array_equal(out[int(a * SR):int(b * SR)], y[int(a * SR):int(b * SR)])


    def test_only_loud_breaths_are_lowered(self):
        score, _, _ = song(StyleTest.notes)                                      # 2.8〜3.6 秒が休み
        y, f0, rate = tone(score, 6.0)
        rng = np.random.default_rng(0)
        for a, b, size in ((3.0, 3.3, 0.10), (3.52, 3.6, 0.05), (5.2, 5.5, 0.004)):    # 大きな息、か行の子音、小さな息
            y[int(a * SR):int(b * SR)] += (size * rng.standard_normal(int(b * SR) - int(a * SR))).astype(np.float32)
        out, many = legato.breaths(y, SR, score, f0, rate)
        level = lambda x, a, b: 10 * np.log10(np.mean(x[int(a * SR):int(b * SR)] ** 2))  # noqa: E731
        self.assertLess(level(out, 3.05, 3.25), level(out, 1.7, 2.7) - 13)
        self.assertEqual(many, 1)
        for a, b in ((1.0, 2.8), (3.54, 4.9), (5.2, 5.5)):
            self.assertAlmostEqual(level(out, a, b), level(y, a, b), delta=0.1)


    def test_only_too_quiet_lines_are_raised(self):
        notes = [note(1.0 + k, 1.8 + k, 65, line=100 + k, word_end=True) for k in range(5)]
        score, _, _ = song(notes)
        y, _, _ = tone(score, 7.0)
        for k, db in ((1, -5), (3, -13)):                                        # 少し小さい行と、小さすぎる行
            y[int((0.9 + k) * SR):int((1.9 + k) * SR)] *= 10 ** (db / 20)
        out, up = legato.lift(y, SR, score)
        self.assertEqual(list(up), [103])
        self.assertAlmostEqual(up[103], 6.0, delta=0.3)
        np.testing.assert_allclose(out[int(1.0 * SR):int(3.6 * SR)], y[int(1.0 * SR):int(3.6 * SR)], atol=1e-6)


class TuneTest(unittest.TestCase):
    def test_only_wrong_notes_move(self):
        """1 つの音だけを 2 半音低く歌った歌。その音だけが楽譜の高さに戻り、時刻は動かず、ほかの行はそのまま。"""
        notes = [note(1.0, 1.4, 64), note(1.4, 1.8, 67), note(1.8, 2.4, 65, word_end=True), note(3.0, 3.8, 62, line=101, word_end=True)]
        score, _, _ = song(notes)
        sung, _, _ = song([{**n, "pitch": n["pitch"] - (2 if n["start"] == 1.4 else 0)} for n in notes])
        y, f0, rate = tone(sung, 5.0)
        out, fixed = tune.tune(y, SR, score, f0, rate)
        self.assertEqual([(f["at"], f["off"]) for f in fixed], [(1.4, -2.0)])
        self.assertEqual(len(out), len(y))
        for a, b, pitch in ((1.1, 1.3, 64), (1.52, 1.7, 67), (1.95, 2.3, 65)):
            self.assertAlmostEqual(float(np.median(heard(out, a, b))), pitch, delta=0.12)
        np.testing.assert_array_equal(out[int(2.7 * SR):], y[int(2.7 * SR):])

    def test_joined_lines_have_no_hole_and_both_corrections_stay(self):
        """間を置かずに続く 2 行。高さを直す道具は、出だしの 0.05 秒が消える。前の行の終わりに、その穴を残さない (曲 15〜17 の「つながりが悪い」)。"""
        notes = [note(1.0, 1.6, 64, 100), note(1.6, 2.4, 67, 100, word_end=True), note(2.4, 3.0, 65, 101), note(3.0, 3.8, 62, 101, word_end=True)]
        score, _, _ = song(notes)
        sung, _, _ = song([{**n, "pitch": n["pitch"] + {1.6: 0.6, 3.0: -0.6}.get(n["start"], 0)} for n in notes])
        y, f0, rate = tone(sung, 5.0)
        out, fixed = tune.tune(y, SR, score, f0, rate)
        self.assertEqual([f["at"] for f in fixed], [1.6, 3.0])
        level = lambda x: np.sqrt(np.convolve(x ** 2, np.ones(SR // 100) / (SR // 100), "same"))[int(1.05 * SR):int(3.75 * SR)]  # noqa: E731
        self.assertLess(float(np.abs(20 * np.log10(level(out) / level(y))).max()), 4.0)
        for a, b, pitch in ((1.75, 2.35, 67), (2.5, 2.9, 65), (3.15, 3.7, 62)):       # 前の行の最後の音は、終わりまで直っている
            self.assertLess(float(np.abs(heard(out, a, b) - pitch).max()), 0.15)

    def test_the_seam_is_where_the_voice_is_still(self):
        """次の行に外れた音が無く、間が 0.1 秒しか無いとき。つなぎ目は間の中に置き、次の行の声には触らない。"""
        notes = [note(1.0, 1.6, 64, 100), note(1.6, 2.4, 67, 100, word_end=True), note(2.5, 3.1, 65, 101), note(3.1, 3.9, 62, 101, word_end=True)]
        score, _, _ = song(notes)
        sung, _, _ = song([{**n, "pitch": n["pitch"] + (0.6 if n["start"] == 1.6 else 0)} for n in notes])
        y, f0, rate = tone(sung, 5.0)
        out, fixed = tune.tune(y, SR, score, f0, rate)
        self.assertEqual([f["at"] for f in fixed], [1.6])
        np.testing.assert_array_equal(out[int(2.52 * SR):], y[int(2.52 * SR):])
        self.assertLess(float(np.abs(heard(out, 1.75, 2.3) - 67).max()), 0.15)

    def test_a_hole_left_by_the_tool_is_counted(self):
        """数えるのは、直したために途切れた所だけ。もともとの休みと、少し小さくなった所は数えない。"""
        y, _, _ = tone(song([note(1.0, 2.0, 64, 100), note(2.5, 3.5, 67, 101, word_end=True)])[0], 5.0)
        cut = y.copy()
        cut[int(1.5 * SR):int(1.53 * SR)] = 0
        cut[int(3.0 * SR):int(3.05 * SR)] *= 0.5
        self.assertEqual(tune.holes(y, y, SR), [])
        self.assertEqual([round(t, 1) for t in tune.holes(y, cut, SR)], [1.5])


class KeepClearTest(unittest.TestCase):
    def test_other_readings_of_the_same_word_are_not_errors(self):
        wrong = lambda want, text: judge.compare(want, text)["err"]  # noqa: E731
        for want, text in (("からだのなか", "身体の中"), ("つるぎのまい", "剣の舞"), ("みなものつき", "水面の月"), ("ほどけないいと", "解けない糸"), ("とわのひかりえ", "永遠の光へ"), ("とわにうごかない", "永久に動かない"),
                           ("あおいみやこが", "青い都が"), ("ゆめをだきしめ", "夢を抱きしめ"), ("ふえのね", "笛の音"), ("あめのあとも", "雨の後も"), ("くらいとうお", "暗い灯を"), ("ひもおふりほどき", "紐を降りほどき"),
                           ("はしっていく", "走ってゆく"), ("およいでゆく", "泳いで行く"), ("もっとゆける", "もっと行ける"), ("さあおきろ", "さぁ起きろ"), ("さあ", "さー"), ("かてん", "カーテン"), ("みみずがいる", "みみづがいる"),
                           ("ふねではしおくぐる", "船で橋をくぐる"), ("えきへとつづくみち", "駅へと続く道"), ("まちのほうえ", "街の方へ")):       # 書いてある「へ」「は」は、え・わ のことも、書いたとおりのこともある
            self.assertEqual(wrong(want, text), 0, (want, text))
        self.assertEqual(wrong("ほどけないいと", "解ける糸"), 2)            # 読みを直しても、違う言葉は数える
        self.assertEqual(wrong("ゆきがまう", "このまま"), 4)
        self.assertGreater(wrong("ふえのこえ", "笛の音"), 0)
        self.assertEqual(wrong("ありがとう", "ありまとま"), 2)
        self.assertEqual(wrong("あい", "あいうえおかき"), 2)             # 1 行の誤りは、その行の長さまで
        self.assertEqual((wrong("あい", ""), judge.compare("つるぎのまい", "剣の舞")["heard"]), (2, "つるぎのまい"))

    def test_the_nearest_reading_is_found_over_the_whole_line(self):
        """語ごとに近い読みを選ぶのでなく、行の全体でいちばん近くなる組み合わせ。同じなら、いつもの読み。"""
        self.assertEqual(judge.nearest("あかさ", [("あ", "あか"), ("さ", "かさ")]), (0, "あかさ"))
        self.assertEqual(judge.nearest("あかさた", [("か", "あ"), ("さた", "かさ")]), (1, "かさた"))
        self.assertEqual(judge.nearest("あ", [("い", "う")]), (1, "い"))
        self.assertEqual(judge.nearest("", [("い",)])[0], 0)

    def test_only_lines_that_got_worse_go_back(self):
        words = lambda *err: {"file": "vocal.wav", "m": {"cer": 0, "lines": [{"line": 100 + k, "want": "かきくけこ", "heard": "かきくけこ"[: 5 - e]} for k, e in enumerate(err)]}}  # noqa: E731
        self.assertEqual(keep_clear.worse_lines(words(0, 3, 1), words(0, 0, 0)), [101])
        more = {"m": {"lines": [{"line": 100, "want": "かきくけこ", "heard": "かきくけこさしすせそ"}, {"line": 101, "want": "かきくけこ", "heard": "さしすせそかきくけこ"}]}}
        self.assertEqual(keep_clear.errors(more), {100: 0, 101: 5})                  # 行のあとに書き足された言葉は数えない
        notes = [note(1.0 + k, 1.8 + k, 65, line=100 + k, word_end=True) for k in range(3)]
        score, _, _ = song(notes)
        a, b = np.full(5 * SR, 0.1, np.float32), np.full(5 * SR, 0.5, np.float32)
        y = keep_clear.swap(a, b, SR, score, [101])
        self.assertEqual(len(y), len(a))
        np.testing.assert_allclose(y[: int(1.87 * SR)], 0.1, atol=1e-6)
        np.testing.assert_allclose(y[int(1.93 * SR):int(2.87 * SR)], 0.5, atol=1e-5)
        np.testing.assert_allclose(y[int(2.93 * SR):], 0.1, atol=1e-6)


class SmoothTest(unittest.TestCase):
    def test_moving_the_pitch_adds_no_buzz(self):
        """高い倍音 (6 kHz) を軽いビブラートで動かしても、5 ミリ秒きざみのざらつき (±200 Hz の横の音) が出ない。"""
        sr, t = 48000, np.arange(int(3 / orn.STEP)) * orn.STEP
        drift = orn.warp(0.15 * np.sin(2 * np.pi * 6 * t), [])
        y = orn.play(np.sin(2 * np.pi * 6000 * np.arange(3 * sr) / sr)[:, None].astype(np.float32), sr, drift, [])[sr // 2:-sr // 2, 0]
        power = np.abs(np.fft.rfft(y * np.hanning(len(y)))) ** 2
        away = np.abs(np.fft.rfftfreq(len(y), 1 / sr) - 6000)
        self.assertLess(10 * np.log10(power[(away > 150) & (away < 1000)].sum() / power[away <= 150].sum()), -55)


class NoiseTest(unittest.TestCase):
    def test_finds_where_the_voice_is_dirty(self):
        """軽いビブラートのある澄んだ声では何も見つからず、雑音を混ぜた所だけが見つかる。ささやきの息を足した所は、数字がはっきり悪くなる。"""
        y, f0, rate = tone({"sections": [{"notes": [note(0.3, 3.7, 64)]}]}, 4.0, vibrato=0.3)
        rng, t = np.random.default_rng(0), np.arange(len(y)) / SR
        ratio = lambda x: noise_check.between(x.astype(np.float32), SR, f0, rate)[:, 1]  # noqa: E731
        y = y + 1e-5 * rng.standard_normal(len(y))
        self.assertEqual(noise_check.spots(ratio(y)), [])
        found = noise_check.spots(ratio(y + 0.1 * rng.standard_normal(len(y)) * ((t > 1.5) & (t < 2.5))))
        self.assertTrue(found)
        self.assertTrue(all(1.4 <= a and b <= 2.6 for a, b in found), found)
        whisper = ratio(air.breathe(y.astype(np.float32), SR, f0, rate, air=0.0, spans=[(1.5, 2.5)], whisper=0.8))
        self.assertGreater(np.nanmedian(whisper[160:240]), np.nanmedian(whisper[60:140]) + 10)


class PlacesTest(unittest.TestCase):
    score = {"sections": [{"section": 1, "notes": [note(2.0, 3.0, 60, line=100), note(3.4, 4.0, 60, line=101)]}, {"section": 2, "notes": [note(8.0, 9.0, 60, line=200)]}]}
    sections = [{"kind": "verse", "start": 2.0, "end": 5.0}, {"kind": "chorus", "start": 8.0, "end": 10.0}]

    def level(self, where, *times):
        g = mixdown.places(where, self.sections, self.score, 14 * mixdown.SR)
        return [round(20 * float(np.log10(g[int(x * mixdown.SR)] + 1e-6))) for x in times]

    def test_backing_voices_come_in_only_where_they_are_asked(self):
        self.assertEqual(self.level("1=-6,101=-12,2=0", 1.0, 2.5, 3.7, 6.5, 8.5, 12.0), [-120, -6, -12, -120, 0, -120])
        self.assertEqual(self.level("101=-3", 2.5, 3.7, 8.5), [-120, -3, -120])

    def test_without_a_plan_only_the_chorus(self):
        self.assertEqual(self.level("", 2.5, 3.7, 8.5, 10.4, 12.0), [-120, -120, 0, 0, -120])

    def test_a_double_must_not_be_the_take_the_lead_uses(self):
        """サビだけで重ねる声が、主役のサビと同じテイクなら知らせる。主役が別の区間で使っているだけなら、かまわない。"""
        job = {"takes": ["a", "b", "c"], "chosen": {"100": 0, "101": 1, "200": 2}}
        chorus = mixdown.places("", self.sections, self.score, 14 * mixdown.SR)
        self.assertEqual([mixdown.twins(job, name, self.score, chorus) for name in "abcd"], [[], [], [200], []])
        self.assertEqual(mixdown.twins({}, "a", self.score, chorus), [])


class ChorusTest(unittest.TestCase):
    def test_the_lead_is_the_tune_people_hear(self):
        """歌全体から読み取った高さが、4 分の 1 の時間だけアルトになっている。声の無い所は数えない。"""
        whole = np.r_[np.full(75, 67.2), np.full(25, 62.0), np.full(20, np.nan)]
        got = chorus_check.heard(whole, np.full(120, 67.0), {"alto": np.full(120, 62.0), "soprano": np.full(120, 71.0)}, np.ones(120, bool))
        self.assertEqual(got, (0.75, "alto", 0.25))

    def test_a_noisy_voice_counts_only_as_loud_as_it_is_mixed(self):
        clean, dirty, one = (np.full(50, 0.01), np.full(50, 1.0)), (np.full(50, 0.5), np.full(50, 1.0)), np.ones(50)
        self.assertAlmostEqual(float(chorus_check.together([(*clean, one)])[0]), -20.0, 1)
        self.assertAlmostEqual(float(chorus_check.together([(*clean, one), (*dirty, one)])[0]), -5.9, 1)
        self.assertAlmostEqual(float(chorus_check.together([(*clean, one), (*dirty, 0.1 * one)])[0]), -18.3, 1)


class PhrasingTest(unittest.TestCase):
    def test_a_little_louder_at_the_peak_and_softer_at_the_end(self):
        """抑揚は音量だけ。ひかえめ (0.3) なら、いちばん大きい所と小さい所の差は 6 dB に収まり、急に変わらない (10 ミリ秒に 0.5 dB まで)。"""
        notes = StyleTest.notes
        plan = {"family": 0, "tempo": 110, "sections": [{"kind": "chorus", "transpose": 0, "times": [notes[0]["start"]]}]}
        db = 20 * np.log10(mixdown.phrasing({"sections": [{"start": 1.0, "end": 4.9, "notes": notes}]}, plan, 6 * mixdown.SR, 0.3))
        at = lambda x: db[int(x * mixdown.SR)]  # noqa: E731
        self.assertGreater(at(2.2), at(1.05) + 0.5)                  # 高く長い音 (フレーズの山) は、歌い出しより大きい
        self.assertGreater(at(2.2), at(2.78) + 1.0)                  # 終わりでは引く
        self.assertLess(db.max() - db.min(), 6)
        self.assertLess(np.abs(np.diff(db[:: mixdown.SR // 100])).max(), 0.5)


class FlashScoreTest(unittest.TestCase):
    def test_the_written_score_keeps_every_note(self):
        """弱起・移調・省いた間奏があっても、書いた ABC を読み直すと元の音に戻る。小節の対応も合う。"""
        unit = 60 / 120 / 4
        when = lambda bar, u: (bar * 16 + u) * unit  # noqa: E731
        sec = lambda bar, bars, up, kind: {"label": kind, "kind": kind, "bar": bar, "bars": bars, "transpose": up, "chords": [["G", "D"]] * bars, "start": when(bar, 0), "end": when(bar + bars, 0),  # noqa: E731
                                           "times": [when(bar, u) for u in range(bars * 16 + 1)], "lines": [{"text": "あ", "morae": []}]}
        plan = {"tempo": 120.0, "key": "G", "key_name": "G major", "family": 7, "duration": when(24, 0), "sections": [sec(4, 2, 0, "verse"), sec(14, 2, 1, "chorus")]}
        notes = [(4, 0, 4, 67), (4, 4, 2, 66), (4, 8, 12, 64), (13, 12, 4, 68), (14, 0, 8, 70), (14, 8, 8, 73)]
        rows = [{**note(when(b, u) - 0.03, when(b, u + n) - 0.03, p), "line": 100 if b < 10 else 200} for b, u, n, p in notes]
        score = {"lyrics": [["やま"], ["うみ"]], "sections": [{"section": 1, "notes": rows[:3]}, {"section": 2, "notes": rows[3:]}]}
        with tempfile.TemporaryDirectory() as d:
            old, flash_lead.V3 = flash_lead.V3, Path(d)
            try:
                for folder, name, data in (("cs_t", "plan.json", plan), ("fs_t/x", "score.json", score)):
                    (Path(d) / folder).mkdir(parents=True)
                    (Path(d) / folder / name).write_text(json.dumps(data), encoding="utf-8")
                got = flash_lead.write_score("t", "x", -0.03, gap=2, lead=2)      # 音が合わなければ、ここで止まる
            finally:
                flash_lead.V3 = old
        self.assertEqual(got["shown"], [2, 3, 4, 5, 6, 7, 13, 14, 15, 16][:len(got["shown"])])
        self.assertEqual([n["pitch"] for n in got["notes"]], [p for *_, p in notes])
        self.assertEqual([n["score"] for n in got["notes"]], [32, 36, 40, 6 * 16 + 12, 7 * 16, 7 * 16 + 8])
        self.assertEqual(got["lyrics"], "[Verse]\nやま\n\n[Chorus]\nうみ")


if __name__ == "__main__":
    unittest.main()
