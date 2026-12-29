"""time_ear.py の確かめ。数秒で終わる。  server/venv test_time_ear.py"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import time_ear as t

UNIT = 0.125                                              # 120 BPM の 16 分 (秒)


def index(at: float) -> int:
    return round(at / UNIT)


def score(*words: tuple, line: int = 0) -> dict:
    """words = (文字の並び, [始まりの 16 分, …])。最後の文字は 2 つ分のばす。"""
    notes = []
    for text, starts in words:
        notes += [{"kana": c, "start": u * UNIT, "end": (u + 1) * UNIT, "line": line, "pitch": 60, "word_end": k == len(text) - 1} for k, (c, u) in enumerate(zip(text, starts))]
    return {"sections": [{"notes": notes}]}


class LateWords(unittest.TestCase):
    def test_a_word_after_the_strong_note_is_late(self) -> None:
        """旋律は 8 (拍の頭) から始まるのに、言葉は、その次の弱い 16 分から。"""
        tune = {0, 2, 4, 8, 9, 12}
        late, words = t.late_words(score(("さかな", (0, 2, 4)), ("うみ", (9, 12))), tune, index)
        self.assertEqual(([(round(x.at, 3), x.word, x.by) for x in late], words), ([(9 * UNIT, "うみ", 1)], 2))
        self.assertEqual(t.late_words(score(("さかな", (0, 2, 4)), ("うみ", (8, 12))), tune, index)[0], [])

    def test_what_is_not_late(self) -> None:
        self.assertEqual(t.late_words(score(("さかな", (0, 2, 4)), ("うみ", (9, 12))), {0, 2, 4, 9, 12}, index)[0], [])            # 旋律そのものが、弱い所から始まる
        self.assertEqual(t.late_words(score(("さかな", (0, 2, 4)), ("うみ", (14, 16))), {0, 2, 4, 8, 14, 16}, index)[0], [])       # 間をあけて、次の節回しから入る
        held = score(("さかな", (0, 2, 4)), ("うみ", (9, 12)))
        held["sections"][0]["notes"].insert(3, {"kana": "ー", "start": 8 * UNIT, "end": 9 * UNIT, "line": 0, "pitch": 62, "word_end": False})
        self.assertEqual(t.late_words(held, {0, 2, 4, 8, 9, 12}, index)[0], [])                                                # 前の文字をのばして、その音も歌っている
        odd = {1, 3, 5, 9, 10, 13}                                                                                              # 拍を 16 分 1 つずらして読んでいる曲
        self.assertEqual(len(t.late_words(score(("さかな", (1, 3, 5)), ("うみ", (10, 13))), odd, index)[0]), 1)


class Beat(unittest.TestCase):
    def plan(self, times: np.ndarray, tempo: float) -> dict:
        fine = np.interp(np.arange(4 * len(times) - 3) / 4, np.arange(len(times)), times)
        half = len(fine) // 8 * 4
        return {"tempo": tempo, "sections": [{"times": list(fine[:half + 1])}, {"times": list(fine[half + 32:])}]}        # あいだの 8 拍は、歌が無い

    def test_a_machine_a_player_and_a_change_of_tempo(self) -> None:
        n = np.arange(200)
        straight = t.beat_of(self.plan(0.3 + n * 60 / 128, 127.6))                                                          # 読んだテンポが少し違っていても、拍を数え違えない
        self.assertEqual((straight["bpm"], straight["straight"]), (128.0, True))
        player = t.beat_of(self.plan(0.3 + n * 0.72 + 0.04 * np.sin(n / 9), 60 / 0.72))
        self.assertFalse(player["straight"])
        self.assertLess(player["high"] / player["low"], 1 + t.SAME)
        change = t.beat_of(self.plan(0.3 + np.concatenate([[0], np.cumsum(np.where(n[1:] < 100, 60 / 138, 60 / 119))]), 128.0))
        self.assertGreater(change["high"] / change["low"], 1 + t.SAME)
        said = [t.told({"beat": b, "voices": {}}, None, {}, {})[0]["did"] for b in (straight, player, change)]
        self.assertIn("128.00 BPM", said[0])
        self.assertIn("揺れる", said[1])
        self.assertIn("速さの変わる", said[2])


class Misread(unittest.TestCase):
    """歌を置いた拍 (計画) と、伴奏から読み直した拍を比べる。"""
    BEAT = 60 / 128
    TRUE = 0.3 + np.arange(200) * BEAT

    def plan(self, times: np.ndarray, tempo: float = 128.0) -> dict:
        return {"tempo": tempo, "sections": [{"times": list(np.interp(np.arange(4 * len(times) - 3) / 4, np.arange(len(times)), times))}]}

    def test_a_grid_that_wanders_is_found(self) -> None:
        away = np.zeros(200)
        away[60:100] = self.BEAT / 4                                                                                        # 40 拍のあいだ、16 分 1 つ遅く読んでいた (曲 15)
        bad = t.misread(self.plan(self.TRUE + away), self.TRUE, 128.0)
        self.assertEqual(len(bad), 40)
        self.assertAlmostEqual(bad[0], float(self.TRUE[60] + self.BEAT / 4), delta=0.02)
        self.assertEqual(t.misread(self.plan(self.TRUE + 0.01 * np.sin(np.arange(200))), self.TRUE, 128.0), [])              # 10 ミリ秒の揺れは、読み違いではない

    def test_another_way_of_counting_is_not_a_mistake(self) -> None:
        self.assertEqual(t.misread(self.plan(self.TRUE + self.BEAT / 2), self.TRUE, 128.0), [])                              # 裏を表と読んだ
        self.assertEqual(t.misread(self.plan(self.TRUE), self.TRUE[::2], 64.0), [])                                          # 速い曲を、半分の速さで読んだ


class Told(unittest.TestCase):
    FOUND = {"beat": {"bpm": 128.0, "low": 128.0, "high": 128.0, "straight": True}, "late": [], "words": 85,
             "voices": {"lead": {"off": 0.01, "notes": 300, "clear": 1.0}, "alto A": {"off": 0.05, "notes": 100, "clear": 1.0}, "soprano A": {"off": 0.09, "notes": 100, "clear": 1.0}}}

    def test_the_memo_says_what_was_heard(self) -> None:
        self.assertAlmostEqual(t.together(self.FOUND), 0.07)
        rows = {x["what"]: x["did"] for x in t.told(self.FOUND, 0.57, {"other": 0, "bass": -3}, {"other": "シンセ", "bass": "ベース"})}
        self.assertIn("コーラス 93% (合わせる前は 43%)", rows["歌の入り"])
        self.assertIn("遅れて入る言葉はない", rows["歌の入り"])
        self.assertIn("シンセ 0・ベース −3 セント", rows["楽器の音程"])
        self.assertIn("ぴったり同じ", {x["what"]: x["did"] for x in t.told(self.FOUND, None, {"other": 0}, {})}["楽器の音程"])

    def test_an_old_song_without_a_ruler(self) -> None:
        old = {**self.FOUND, "voices": {"lead": self.FOUND["voices"]["lead"]}}
        self.assertIsNone(t.together(old))
        self.assertNotIn("コーラス", {x["what"]: x["did"] for x in t.told(old, None, {}, {})}["歌の入り"])
        self.assertEqual([x["what"] for x in t.told({**old, "voices": {}}, None, {}, {})], ["テンポと拍"])

    def test_tuning_of_each_instrument(self) -> None:
        at = np.arange(22050 * 6) / 22050
        tone = lambda cents: sum(0.1 * np.sin(2 * np.pi * 220 * 2 ** ((k + cents / 100) / 12) * at) for k in (0, 3, 7, 12))[None].astype(np.float32)  # noqa: E731
        got = t.tunings({"guitar": tone(12), "other": tone(0), "bass": tone(0) * 1e-3, "drums": tone(30)}, 22050)
        self.assertEqual(set(got), {"guitar", "other"})                                                                      # ほとんど鳴っていない楽器と、ドラムは見ない
        self.assertAlmostEqual(got["guitar"], 12, delta=2)
        self.assertAlmostEqual(got["other"], 0, delta=1)


class Study(unittest.TestCase):
    def test_the_same_voices_are_measured_once(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base, keep = Path(temp), Path(temp) / "v" / "timing.json"
            (base / "cs_s").mkdir()
            (base / "cs_s" / "plan.json").write_text(json.dumps({"tempo": 120.0, "sections": [{"bar": 0, "times": [UNIT * u for u in range(65)], "start": 0.0, "end": 8.0}]}), encoding="utf-8")
            (base / "score.json").write_text(json.dumps(score(("さかな", (0, 2, 4)), ("うみ", (9, 12)))), encoding="utf-8")
            (base / "voice.wav").write_bytes(b"x")
            paths = (base / "voice.wav", base / "score.json", base / "voice.wav")
            with mock.patch.object(t, "V3", base), mock.patch.object(t, "pulse_of", return_value=None), mock.patch.object(t, "sounds_of", return_value={"lead": paths}), mock.patch.object(t, "starts", return_value={"off": 0.0, "notes": 5, "clear": 1.0}) as measured, \
                    mock.patch("follow_lead.lead_of", return_value=[(u * UNIT, (u + 1) * UNIT, 60) for u in (0, 2, 4, 8, 9, 12)]):
                first = t.study("s", "best", keep)
                self.assertEqual((first["words"], len(first["late"])), (2, 1))
                self.assertEqual(t.study("s", "best", keep), json.loads(keep.read_text(encoding="utf-8")))
                self.assertEqual(measured.call_count, 1)
                os.utime(base / "voice.wav", (1, 1))                                                                       # 歌い直した
                t.study("s", "best", keep)
                self.assertEqual(measured.call_count, 2)


if __name__ == "__main__":
    unittest.main()
