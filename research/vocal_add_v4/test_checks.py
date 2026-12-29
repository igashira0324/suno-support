"""できを確かめる道具 (check_song.py・noise_check.py・phrase_check.py・judge.py・voice_sample.py) と、声の変換・取り出し (v3 の voice_swap.py・flash_fit.py) の確かめ。作り物の音を使う。数秒。  server/venv test_checks.py"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

import buzz_check
import check_song
import choir_fill
import choir_mend
import comp
import judge
import noise_check
import phrase_check
import time_check
import top_band
import voice_sample

sys.path.append(str(Path(__file__).resolve().parents[1] / "vocal_add_v3"))
import flash_fit  # noqa: E402
import flash_pick  # noqa: E402
import flash_words  # noqa: E402
import frame_times  # noqa: E402
import voice_swap  # noqa: E402

SR = 48000


def note(line: int, start: float, end: float, pitch: int = 69, kana: str = "あ", phonemes=("a",), word_end: bool = False) -> dict:
    return {"line": line, "start": start, "end": end, "pitch": pitch, "kana": kana, "phonemes": list(phonemes), "word_end": word_end}


def voice(seconds: float, hz: float = 440.0, noise: float = 0.0) -> np.ndarray:
    """倍音のある音。noise = 雑音の大きさ (音に対して)"""
    t = np.arange(int(seconds * SR)) / SR
    y = sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 20))
    return (0.2 * y + 0.2 * noise * np.random.default_rng(1).standard_normal(len(t))).astype(np.float32)


class Windows(unittest.TestCase):
    def test_a_line_does_not_reach_into_the_next(self):
        lines = {1: [note(1, 1.0, 2.0)], 2: [note(2, 2.2, 3.0)], 3: [note(3, 5.0, 6.0)]}
        w = judge.windows(lines)
        self.assertAlmostEqual(w[1][0], 0.7)
        self.assertLessEqual(w[1][1], 2.1)                                            # 次の行の子音 (音の頭より 0.1 秒早い) も入れない
        self.assertAlmostEqual(w[2][0], 2.0)
        self.assertAlmostEqual(w[2][1], 3.3)
        self.assertAlmostEqual(w[3][0], 4.7)


class Heard(unittest.TestCase):
    def test_old_readings_are_not_used_again(self):
        spans = {"1": [0.7, 2.1]}
        with tempfile.TemporaryDirectory() as folder:
            kept, take = Path(folder) / "comp_small.json", Path(folder) / "render.wav"
            take.write_bytes(b"")
            os.utime(take, (1000, 1000))
            self.assertFalse(comp.heard_before(kept, take, spans))                    # まだ聴いていない
            kept.write_text(json.dumps({"cer": 0, "lines": []}), encoding="utf-8")
            self.assertFalse(comp.heard_before(kept, take, spans))                    # 範囲の決まりが変わる前の結果
            kept.write_text(json.dumps({"cer": 0, "lines": [], "spans": spans}), encoding="utf-8")
            self.assertTrue(comp.heard_before(kept, take, spans))
            kept.write_text(json.dumps({"cer": 0.5, "lines": [{"line": 0, "want": "ひとりで", "heard": "いちにんで", "err": 4}], "spans": spans}), encoding="utf-8")
            self.assertFalse(comp.heard_before(kept, take, spans))                    # 聞き取った文を残していない
            kept.write_text(json.dumps({"cer": 0.5, "lines": [{"line": 0, "want": "ひとりで", "heard": "いちにんで", "err": 4, "text": "一人で"}], "spans": spans}), encoding="utf-8")
            self.assertTrue(comp.heard_before(kept, take, spans))
            again = judge.recount(json.loads(kept.read_text(encoding="utf-8")))
            self.assertEqual((again["cer"], again["lines"][0]["heard"]), (0, "ひとりで"))                                         # 読みは、いまの辞書で数え直す
            self.assertFalse(comp.heard_before(kept, take, {"1": [0.7, 2.3]}))        # 楽譜が変わった
            later = kept.stat().st_mtime + 10
            os.utime(take, (later, later))
            self.assertFalse(comp.heard_before(kept, take, spans))                    # テイクを歌い直した

    def test_says_when_a_line_was_misheard(self):
        heard = lambda *errors: {"lines": [{"line": i, "want": "ひとりで", "text": "一人へ", "err": err} for i, err in enumerate(errors, 1)]}  # noqa: E731
        said = check_song.misheard({"turbo": heard(1, 0, 0), "small": heard(0, 2, 0)}, [note(1, 5.0, 6.0, 60), note(1, 6.0, 7.0, 60), note(2, 65.0, 66.0, 60), note(3, 70.0, 71.0, 60)])
        self.assertEqual(said, ["1:05 「ひとりで」が「一人へ」と聞こえる", "0:05 「ひとりで」が「一人へ」と聞こえる"])                       # 誤りの多い行から


class Noise(unittest.TestCase):
    def test_finds_where_it_is_noisy(self):
        y = np.r_[voice(2), voice(2, noise=1.0)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.wav"
            sf.write(path, y, SR)
            np.save(path.with_suffix(".f0.npy"), np.full(401, 440.0))
            got = noise_check.share_by_line(path, {1: [note(1, 0.0, 1.9)], 2: [note(2, 2.1, 3.9)]})
        self.assertLess(got[1], 0.05)
        self.assertGreater(got[2], 0.9)

    def test_silence_is_not_noise(self):
        ratio = noise_check.between(np.r_[voice(1), np.zeros(SR, np.float32)], SR, np.r_[np.full(100, 440.0), np.zeros(100)], 100)
        self.assertTrue(np.isnan(ratio[110:]).all())
        self.assertEqual(noise_check.spots(ratio[:, 1]), [])


class Phrases(unittest.TestCase):
    def study(self, notes: list, silent: list, how=phrase_check.study) -> dict:
        y = voice(notes[-1]["end"] + 0.5)
        for a, b in silent:
            y[int(a * SR):int(b * SR)] = 0
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.wav"
            sf.write(path, y, SR)
            return how(path, {"sections": [{"notes": notes}]})

    def test_a_break_inside_a_word_and_a_breath_between_lines(self):
        notes = [note(1, 0.0, 1.0), note(1, 1.0, 2.0, word_end=True), note(2, 2.0, 3.0), note(2, 3.0, 4.0, word_end=True), note(3, 4.0, 5.0)]
        r = self.study(notes, [(0.9, 1.1), (1.8, 2.0)])                                # 1 つ目は言葉の途中、2 つ目は行のあいだ
        self.assertEqual([(x[0], x[2]) for x in r["long"]], [(1, 1.0)])
        self.assertEqual(self.study(notes, [(0.9, 1.1), (1.8, 2.0)], phrase_check.clear_breaks), {1: 1})      # テイクを選ぶときの減点
        self.assertEqual([x[0] for x in r["tight"]], [3])
        self.assertEqual(r["runs"][0], (3.0, 2.0))                                    # 2 行目の頭から、3 行目の終わりまで続く

    def test_a_line_that_runs_into_the_next_is_found_only_where_the_score_rests(self):
        notes = [note(1, 0.0, 1.0, word_end=True), note(2, 1.3, 2.0, word_end=True), note(3, 2.3, 3.0, word_end=True), note(4, 3.1, 4.0)]
        y = voice(4.5)
        y[int(1.0 * SR):int(1.3 * SR)] = 0                                             # 1 → 2 は休む。2 → 3 は続けて歌う。3 → 4 は、楽譜にも休みが無い
        with tempfile.TemporaryDirectory() as folder:
            sf.write(Path(folder) / "a.wav", y, SR)
            self.assertEqual(+phrase_check.breathless(Path(folder) / "a.wav", {"sections": [{"notes": notes}]}), {2: 1})

    def test_an_early_entry_after_an_interlude_is_still_a_breath(self):
        """間奏のあとの歌い出しが、楽譜より少し早く、前の音より大きくても、間奏は「続けて歌っている」に数えない。"""
        notes = [note(1, 0.0, 1.0, word_end=True), note(2, 6.0, 7.0)]
        y = voice(7.5)
        y[int(1.0 * SR):int(5.8 * SR)] = 0
        y[int(5.8 * SR):] *= 2
        with tempfile.TemporaryDirectory() as folder:
            sf.write(Path(folder) / "a.wav", y, SR)
            r = phrase_check.study(Path(folder) / "a.wav", {"sections": [{"notes": notes}]})
        self.assertLess(r["runs"][0][0], 1.5)

    def test_stops_need_a_short_silence(self):
        notes = [note(1, 0.0, 1.0), note(1, 1.0, 2.0, kana="か", phonemes=("k", "a"))]
        self.assertEqual(self.study(notes, [(0.89, 1.0)])["long"], [])                # か行の前の 0.11 秒は、発音のうち
        self.assertEqual(len(self.study(notes, [(0.80, 1.0)])["long"]), 1)


class Conversion(unittest.TestCase):
    def test_long_breaks_are_not_converted_and_come_back_as_silence(self):
        """変換には、歌のある所だけを渡す。戻すと、歌は元の時刻に、短い息継ぎもそのまま、長い休みは無音になる。"""
        y = np.concatenate([np.zeros(5 * SR), voice(3), np.zeros(SR), voice(2), np.zeros(20 * SR), voice(4), np.zeros(3 * SR)]).astype(np.float32)
        short, kept = voice_swap.without_breaks(y, SR)
        self.assertEqual(len(kept), 2)                                                # 1 秒の間では切らない
        self.assertLess(len(short) / SR, 12.5)
        back = voice_swap.put_back(short, SR, kept, len(y))
        self.assertEqual(len(back), len(y))
        self.assertLess(np.abs(back - y).max(), 1e-6)
        lower = voice_swap.put_back(short[::2], SR // 2, kept, len(y) // 2)           # 変換した声は、元とサンプリング周波数が違う
        self.assertLess(np.abs(lower - y[::2]).max(), 0.35)                           # 1 サンプルのずれまで

    def test_a_voice_without_breaks_or_without_a_sound(self):
        for y in (voice(3), np.zeros(SR, np.float32)):
            short, kept = voice_swap.without_breaks(y, SR)
            self.assertEqual((len(kept), len(short)), (1, len(y)))


    def test_the_converted_voice_does_not_run_ahead(self):
        """特徴の列は、実際の長さより 1 コマ多い。全体へ引きのばさず、時刻で選ぶ。引きのばすと、曲の終わりで 20 ms 早くなる。"""
        hop = 512 / 44100
        for seconds in (12, 95, 260):
            count = int(seconds / hop)
            at = (np.arange(count) + 0.5) * hop
            words = frame_times.nearest(count, hop, frame_times.WORDS, seconds * 50 + 1)
            late = at - (words + 0.5) / 50                                            # 言葉の 1 コマは、20 ms の区間を表す
            pitch = at - frame_times.nearest(count, hop, frame_times.PITCH, seconds * 100 + 1) / 100
            for gap in (late, pitch):
                self.assertLess(abs(gap[:200].mean()), 0.001)
                self.assertLess(abs(gap[-200:].mean()), 0.001)
                self.assertLess(np.abs(gap).max(), 0.0101)
        self.assertEqual(frame_times.nearest(10, 0.02, frame_times.WORDS, 4).tolist(), [0, 1, 2, 3, 3, 3, 3, 3, 3, 3])      # 列が短ければ、最後のコマを使う


class Timing(unittest.TestCase):
    def test_a_voice_that_runs_ahead_is_found_though_its_mean_is_zero(self):
        """はじめは 10 ミリ秒遅く、終わりは 10 ミリ秒早い歌。平均は 0 でも、はじめと終わりのずれが分かる。"""
        rate, rng = time_check.SR, np.random.default_rng(1)
        t = np.arange(100 * rate) / rate
        def sing(at):
            y, r = np.zeros(len(t)), np.random.default_rng(2)
            for begin in np.arange(0.5, 99, 0.3):                                     # 0.3 秒ごとに、高さと響きの違う音
                hz, size, on = r.uniform(200, 500), r.uniform(0.3, 1.0), at(begin)
                k = slice(int(on * rate), int((on + r.uniform(0.12, 0.28)) * rate))
                y[k] += size * sum(np.sin(2 * np.pi * hz * h * t[k]) / h for h in range(1, 8))
            return (y + 0.002 * rng.standard_normal(len(t))).astype(np.float32)
        true, ahead = sing(lambda x: x), sing(lambda x: x + 0.010 - 0.020 * x / 100)
        found = time_check.lags(true, ahead)
        begin, end = time_check.ends(found)
        self.assertEqual(len(found), 5)
        self.assertAlmostEqual(begin, 8, delta=2)
        self.assertAlmostEqual(end, -8, delta=2)
        self.assertEqual(time_check.lags(true, true), [0] * 5)
        self.assertEqual(time_check.lags(np.zeros_like(true), true), [None] * 5)       # 歌の無い所は測らない


class TopBand(unittest.TestCase):
    def test_only_the_high_band_is_replaced_at_the_old_level(self):
        """6 kHz から下は元の歌のまま、上は替えた歌の中身で、大きさは元の歌に合わせる。元の歌が黙っている所には、何も足さない。"""
        t = np.arange(3 * SR) / SR
        on = (t < 2.0).astype(float)
        now = (0.3 * np.sin(2 * np.pi * 500 * t) + 0.02 * np.sin(2 * np.pi * 8000 * t)) * on
        other = 0.3 * np.sin(2 * np.pi * 510 * t) + 0.05 * np.sin(2 * np.pi * 9000 * t)
        got = top_band.swap(np.stack([now, now], 1), other[:, None], SR)
        self.assertEqual(got.shape, (3 * SR, 2))
        part = lambda x, hz, a, b: 2 * abs(np.mean(x[int(a * SR):int(b * SR)] * np.exp(-2j * np.pi * hz * t[int(a * SR):int(b * SR)])))  # noqa: E731
        self.assertAlmostEqual(part(got[:, 0], 500, 0.5, 1.5), 0.3, delta=0.001)
        self.assertLess(part(got[:, 0], 510, 0.5, 1.5), 0.001)                        # 下の帯に、替えた歌は混ざらない
        self.assertLess(part(got[:, 0], 8000, 0.5, 1.5), 0.002)                       # 上の帯の、元の歌は 10 分の 1 も残らない
        self.assertAlmostEqual(part(got[:, 0], 9000, 0.5, 1.5), 0.02, delta=0.002)
        self.assertLess(np.abs(got[int(2.2 * SR):int(2.9 * SR)]).max(), 0.001)


class ChoirVoice(unittest.TestCase):
    def test_the_voice_is_taken_out_again_after_singing_again(self):
        """歌詞や楽譜を直してコーラスを歌い直したのに、前に取り出した声を使うと、古いコーラスが混ざる。"""
        def separate(music: Path, into: Path):
            into.mkdir(exist_ok=True)
            shutil.copy(music, into / "voice.wav")
            return types.SimpleNamespace(vocal_path=into / "voice.wav", model_key="", seconds=0, warnings="")
        import librosa  # noqa: F401 - patch.dict は、中で読み込んだ部品も消す。音声の部品は、2 度読み込むと落ちる
        import soxr  # noqa: F401
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            music, vocals = folder / "music.wav", folder / "vocals.wav"
            sf.write(str(music), np.stack([voice(1)] * 2, 1), SR)
            sf.write(str(vocals), np.zeros(SR), SR)
            os.utime(music, (1000, 1000))
            os.utime(vocals, (2000, 2000))
            with mock.patch.dict(sys.modules, separation=types.SimpleNamespace(separate_vocals=separate)), mock.patch("flash_song.Lease", contextlib.nullcontext), \
                    contextlib.redirect_stdout(None):
                self.assertEqual(np.abs(sf.read(str(flash_fit.take_voice(folder)))[0]).max(), 0)        # 前に取り出したものを使う
                os.utime(music, (3000, 3000))                                                          # 歌わせ直した
                self.assertGreater(np.abs(sf.read(str(flash_fit.take_voice(folder)))[0]).max(), 0.1)


class ChoirWords(unittest.TestCase):
    """コーラスが、主役と違う言葉を歌わない (曲 16 の終わりで、アルトの片方が、前のサビの歌詞をもう一度歌っていた)。"""

    def test_a_line_is_wrong_only_when_every_model_misheard_it(self):
        heard = lambda *errs: {"lines": [{"line": k, "want": "あいうえお", "err": e} for k, e in enumerate(errs, 100)]}  # noqa: E731
        self.assertEqual(flash_words.wrong_lines({"file": "vocal.wav", "large-v3-turbo": heard(0, 5, 5, 1), "small": heard(5, 5, 0, 2)}), {101})
        self.assertEqual(flash_words.wrong_lines({"file": "vocal.wav"}), set())
        unclear = {"small": heard(0, 2, 3)}
        self.assertEqual((flash_words.wrong_lines(unclear), flash_words.wrong_lines(unclear, check_song.OTHER)), ({101, 102}, {102}))        # 選ぶときは不明瞭な行も避け、検査では数えない

    def test_only_the_missing_voices_are_sung_again(self):
        """左右で 1 本ずつ使うので、正しいテイクは 2 本要る。1 本しか無い行は 1 回、1 本も無い行は 2 回歌い直す。"""
        self.assertEqual(choir_fill.lacking([{3, 4}, {4}, {3, 4, 2}], [1, 2, 3, 4]), [[3, 4], [4]])
        self.assertEqual(choir_fill.lacking([set(), {1}, set()], [1, 2]), [[], []])
        score = {"duration": 9.0, "sections": [{"section": 1, "notes": [note(100, 1, 2), note(101, 2, 3)]}, {"section": 2, "notes": [note(200, 5, 6)]}]}
        self.assertEqual([[n["line"] for n in s["notes"]] for s in choir_fill.only(score, [101])["sections"]], [[101]])
        self.assertEqual(choir_fill.only(score, [])["sections"], [])

    def test_wrong_words_are_never_chosen_to_avoid_the_same_take(self):
        """左がテイク 2 を使った行で、ほかの 2 本が違う言葉を歌っているとき。右は、歌い直した 4 本目を使う。それも無ければ、違う言葉より、左と同じテイク。"""
        wrong, same = np.array([[0, 1, 1, 0], [0, 0, 0, 0], [0, 1, 1, 0], [0, 0, 0, 0]], float), np.array([[0, 0, 0, 0], [1, 1, 1, 1], [0, 0, 0, 0], [0, 0, 0, 0]], float)
        here = wrong * (1 + flash_pick.OTHER_WORDS) + same
        here[3, [0, 3]] = np.inf                                                  # 4 本目が歌ったのは、まん中の 2 行だけ
        move = np.where(np.eye(4, dtype=bool), 0.0, 0.3)
        self.assertEqual(flash_pick.way_through(here, move)[1:3], [3, 3])
        self.assertEqual(flash_pick.way_through(here[:3], move[:3, :3])[1:3], [1, 1])

    def test_the_finished_choir_is_checked(self):
        """できたコーラスの聞き取りがあれば、違う言葉の行を数え、どこかを言う。記録が無い声は数えない。"""
        with tempfile.TemporaryDirectory() as t, mock.patch.object(check_song, "V3", Path(t) / "vocal_add_v3" / "work"):
            for name, errs in (("flow_altoAv", (0, 0)), ("flow_altoBv", (0, 4))):
                folder = check_song.V3 / "fs_x" / name
                folder.mkdir(parents=True)
                (folder / "score.json").write_text(json.dumps({"sections": [{"notes": [note(100, 1, 2), note(101, 3, 4), note(101, 4, 5)]}]}), encoding="utf-8")
                (folder / "words.json").write_text(json.dumps({"file": "vocal.wav", "small": {"lines": [{"line": 100 + k, "want": "あいうえお", "err": e} for k, e in enumerate(errs)]}}), encoding="utf-8")
            self.assertEqual(check_song.other_words("x", ["flow_altoAv", "flow_altoBv", "voice_t0.65"]), ([(3, "flow_altoBv")], 4))


class ChoirMend(unittest.TestCase):
    """雑音を取る変換でぼやけた行だけを、変換し直した声に替える (曲 12 のソプラノ)。"""
    SR = 8000

    def voice(self, spans, size=0.5, seconds=8.0):
        t = np.arange(int(seconds * self.SR)) / self.SR
        return np.sin(2 * np.pi * 300 * t).astype(np.float32) * size * np.array([any(a <= x < b for a, b in spans) for x in t], np.float32)

    def rows(self, *lines):
        """{行: tune.off_by の形の 1 音}"""
        return {k: [({"line": k}, a, b, 0.0)] for k, a, b in lines}

    def test_lines_are_joined_only_where_the_voice_rests(self):
        """101 と 102 のあいだは声が続くので、まとめて 1 つ。離れた 103 は、行の前後に少し足した所まで。"""
        y = self.voice([(1.0, 1.9), (2.0, 4.0), (6.0, 7.0)])
        found = choir_mend.blocks_of(self.rows((100, 1.0, 1.9), (101, 2.0, 3.0), (102, 3.0, 4.0), (103, 6.0, 7.0)), y, self.SR)
        self.assertEqual([b.lines for b in found], [(100,), (101, 102), (103,)])
        self.assertTrue(1.9 <= found[0].end == found[1].start <= 2.0)
        self.assertAlmostEqual(found[2].start, 6.0 - choir_mend.EDGE)

    def test_a_seam_has_to_be_quiet_in_both_voices(self):
        """歌い直した声が、もとの声の切れ目をまたいで歌っているときは、そこでは切らない。"""
        old, new = self.voice([(1.0, 1.9), (2.0, 3.0)]), self.voice([(1.0, 3.0)])
        rows = self.rows((100, 1.0, 1.9), (101, 2.0, 3.0))
        self.assertEqual([b.lines for b in choir_mend.blocks_of(rows, old, self.SR)], [(100,), (101,)])
        self.assertEqual([b.lines for b in choir_mend.blocks_of(rows, np.maximum(np.abs(old), np.abs(new)), self.SR)], [(100, 101)])

    def test_only_the_blurred_lines_change(self):
        """渡す音の中での位置が合い、その行だけが替わり、大きさは前の声のまま。つなぎ目で段がつかない。"""
        now, b = self.voice([(1, 2), (4, 5)]), choir_mend.Block(3.88, 5.12, (101,))
        clip, begins = choir_mend.clip_of(now, self.SR, [choir_mend.Block(0.88, 2.12, (100,)), b])
        self.assertAlmostEqual(begins[1], (1.24 + 2 * choir_mend.AROUND + choir_mend.GAP) + choir_mend.AROUND, places=3)
        out = choir_mend.swapped(now, -0.6 * clip, self.SR, b, begins[1])
        i, j = int(4.1 * self.SR), int(4.9 * self.SR)
        np.testing.assert_allclose(out[i:j], -now[i:j], atol=0.01)
        np.testing.assert_array_equal(out[:int(3.8 * self.SR)], now[:int(3.8 * self.SR)])
        self.assertLess(np.abs(np.diff(out)).max(), 1.2 * np.abs(np.diff(now)).max())

    def test_the_words_of_the_whole_block_count(self):
        heard = {m: {"lines": [{"line": 101, "err": 1}, {"line": 102, "err": 2}, {"line": 103, "err": 9}]} for m in choir_mend.MODELS}
        self.assertEqual(choir_mend.errors(heard, (101, 102)), 6)

    def test_nothing_to_mend_ends_at_once(self):
        """ぼやけた行が無ければ、GPU にも声にも触らず、記録だけを残す。"""
        with tempfile.TemporaryDirectory() as t, mock.patch.object(choir_mend, "V3", Path(t)), mock.patch.object(sys, "argv", ["choir_mend.py", "x", "--rule", "flow"]), contextlib.redirect_stdout(io.StringIO()):
            for v in choir_mend.VOICES:
                (Path(t) / "fs_x" / f"flow_{v}v").mkdir(parents=True)
                (Path(t) / "fs_x" / f"flow_{v}v" / "words.json").write_text(json.dumps({m: {"lines": [{"line": 100, "want": "あいうえお", "err": 1}]} for m in choir_mend.MODELS}), encoding="utf-8")
            choir_mend.main()
            self.assertEqual((Path(t) / "fs_x" / "flow_mend.json").read_text(encoding="utf-8"), "[]")


class Pitch(unittest.TestCase):
    notes = [note(1, 0.0, 0.5, 60), note(1, 0.5, 1.0, 62), note(1, 1.0, 1.5, 64), note(2, 1.5, 2.0, 65)]

    def hz(self, *pitches) -> np.ndarray:
        return np.repeat([440 * 2 ** ((p - 69) / 12) if p else 0.0 for p in pitches], 50)

    def test_off_and_missing_notes(self):
        off, mute = check_song.off_notes(self.hz(60, 62.7, 64.2, 0), 100, self.notes)
        self.assertEqual(([x[3] for x in off], [x[0] for x in mute]), ([0.7], [2]))

    def test_the_melody_counted_by_notes(self):
        """音から音へ移るあいだは外れても、音の数では数える。ほとんど外れた音と、促音・声の無い音は、別に扱う。"""
        notes = [note(1, 0.0, 0.2), note(1, 0.2, 0.4), note(1, 0.4, 0.6, kana="っ"), note(1, 0.6, 0.8), note(1, 0.8, 1.0)]
        same, sung = np.ones(100, bool), np.full(100, 69.0)
        same[20:28] = False                                                             # 2 つめの音は、移るあいだだけ外れている
        same[62:75] = False                                                             # 4 つめは、ほとんど別の高さ
        same[80:], sung[80:] = False, np.nan                                            # 5 つめは、声が出ていない
        self.assertAlmostEqual(check_song.right_notes(same, sung, 100, notes), 2 / 3)
        self.assertEqual(check_song.right_notes(same, sung, 100, []), 0.0)

    def test_the_melody_left_unsung_between_lines(self):
        """行のあいだで、旋律が鳴っているのに黙っている時間。旋律も休んでいる所と、2 行しかない区間は数えない。"""
        sung = [note(1, 0.0, 1.0), note(2, 2.0, 3.0), note(3, 4.0, 5.0)]
        found = check_song.unsung([{"label": "サビ", "notes": sung}, {"label": "短い", "notes": sung[:2]}], [(0.0, 1.8, 60), (3.0, 3.2, 62), (4.0, 9.0, 64)])
        self.assertEqual([(round(share, 3), begin, label) for share, begin, label, _ in found], [(0.2, 0.0, "サビ")])
        self.assertEqual([(t, round(m, 2)) for t, m in found[0][3]], [(1.0, 0.8), (3.0, 0.2)])

    def test_a_voice_that_flips(self):
        self.assertEqual(check_song.flips(self.hz(60, 62, 64, 65), 100, self.notes), [])
        self.assertEqual([x[0] for x in check_song.flips(self.hz(60, 74, 64, 65), 100, self.notes)], [1])


class Buzz(unittest.TestCase):
    def test_lines_over_the_soft_limit(self):
        """行ごとに、線をどれだけ超えたか。落ち着いた所が少ない行は、数えない。"""
        when, gap = np.arange(0, 3, 0.1), np.r_[np.full(10, 12.0), np.full(10, 25.0), np.full(10, 40.0)]
        when[23:] += 9                                                                 # 3 行目には、3 コマしか残らない
        lines = {100: [{"start": 0.0, "end": 0.95}], 101: [{"start": 0.95, "end": 1.95}], 102: [{"start": 1.95, "end": 2.95}]}
        with mock.patch.object(buzz_check, "frames", lambda path, limit: (when, None, {(6000, 9000): gap})):
            self.assertEqual(buzz_check.by_line(Path("x.wav"), lines), {100: 0.0, 101: 1.0, 102: 0.0})

    def test_the_line_belongs_to_the_voice(self):
        """利用者が選んだ声 (プロ・深み) と、キャラクターの声だけ、線をゆるめる。名前の途中に同じつづりがあるだけの声は、ゆるめない。"""
        line = lambda *a: check_song.buzz_line(*a)[0]  # noqa: E731
        self.assertEqual([line("voice_pro_e"), line("pro"), line("voice_e"), line("voice_prologue"), line("voice_diva_e")],
                         [21.0, 21.0, check_song.BUZZ, check_song.BUZZ, check_song.BUZZ])
        self.assertEqual(line("voice_zundamon", True), check_song.BUZZ_CHARACTER)


class OnTheBeat(unittest.TestCase):
    """声の歌い始めが拍に乗っているか (check_song.in_time)。"""
    LEAD = {"off": 0.02, "notes": 300, "clear": 1.0, "worst": []}

    def rows(self, voices: dict, late: tuple = (), **more) -> list:
        import time_ear
        with mock.patch.object(time_ear, "study", return_value={"voices": voices, "late": list(late), "words": 85, **more}):
            return check_song.in_time("曲", "best", Path("無い.json"))

    def test_a_loose_choir_is_found_and_said_where(self):
        loose = {"off": 0.57, "notes": 200, "clear": 1.0, "worst": [[50.1, "こ", 62]]}
        tight = {"off": 0.05, "notes": 200, "clear": 1.0, "worst": [[70.0, "の", 31]]}
        bad, = self.rows({"lead": self.LEAD, "alto A": loose, "soprano A": loose})
        self.assertEqual((bad["key"], bad["ok"]), ("timing", False))
        self.assertIn("コーラス 57%", bad["said"])
        self.assertEqual(len(bad["where"]), 2)
        self.assertIn("「こ」 +62 ミリ秒", bad["where"][0])
        good, = self.rows({"lead": self.LEAD, "alto A": tight, "soprano A": tight})
        self.assertEqual((good["ok"], good["where"]), (True, []))

    def test_a_misread_beat_is_found_and_said_where(self):
        bad, _ = self.rows({"lead": self.LEAD}, beats=244, misread=[60.0 + 0.47 * k for k in range(80)] + [120.0 + 0.47 * k for k in range(34)])
        self.assertEqual((bad["key"], bad["ok"], bad["where"]), ("grid", False, ["1:00〜1:37", "2:00〜2:15"]))
        good, _ = self.rows({"lead": self.LEAD}, beats=391, misread=[159.5, 159.8, 160.1])
        self.assertTrue(good["ok"])

    def test_old_songs_and_late_words_do_not_fail(self):
        """前の作り方の曲には、コーラスの物差しが無い。遅れて入る言葉は、書くだけ。"""
        only, = self.rows({"lead": self.LEAD}, late=((50.1, "この", 1),))
        self.assertTrue(only["ok"])
        self.assertNotIn("コーラス", only["said"])
        self.assertIn("1 / 85", only["said"])
        self.assertEqual(self.rows({}), [])


class Sample(unittest.TestCase):
    def test_clean_and_correct_lines_from_the_low_side(self):
        rows = [(70, 0, 5, -18, 0), (62, 5, 10, -3, 0), (63, 10, 15, -17, 2), (64, 15, 20, -16, 0), (66, 20, 25, -15, 0)]
        self.assertEqual(voice_sample.pick(rows, seconds=9), [3, 4])
        self.assertEqual(voice_sample.pick(rows, high=True, seconds=9), [0, 4])
        self.assertEqual(voice_sample.pick([(5.0, 0, 5, -6.0, 0), (15.0, 5, 10, -14.0, 0)], seconds=5, quiet=voice_sample.BREATHY), [0])      # 息の多い、自然な行を捨てない
        self.assertEqual(voice_sample.pick(rows, seconds=16), [3, 4, 0, 1])           # 足りなければ、言葉の正しい行、雑音の少ない行の順


if __name__ == "__main__":
    unittest.main()
