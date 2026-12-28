"""台帳 (ledger.py) のテスト。作った数字だけを使う。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ledger
from ledger import Row, Song, advice, alike, gather, song_of, spare, voice_of, weak


def check(key: str, value: float, line, ok: bool = True) -> dict:
    return {"key": key, "value": value, "line": line, "ok": ok}


def row(task: str, pitch: float, syllable: float = 0.3, **values) -> Row:
    """values = 項目: (値, 線)"""
    return Row(task, "song_v6", "標準", Song(pitch, syllable, 3.0), {k: check(k, *v) for k, v in values.items()})


class Ledger(unittest.TestCase):
    def test_the_shape_of_a_score(self):
        """高さは長さで重みを付けたまん中。1 文字の長さは、のばす印 (ー) まで入れて数える。つまる音 (っ) は 1 文字に数えない。"""
        note = lambda kana, mora, a, b, p: {"kana": kana, "mora": mora, "start": a, "end": b, "pitch": p}  # noqa: E731
        score = {"sections": [{"notes": [note("か", 0, 0.0, 0.5, 60), note("ー", 0, 0.5, 2.0, 64), note("ぜ", 1, 2.0, 2.4, 72), note("っ", 2, 2.4, 2.5, 72)]}]}
        got = song_of(score)
        self.assertEqual(got.pitch, 64.0)
        self.assertAlmostEqual(got.syllable, (2.0 + 0.4) / 2)
        self.assertAlmostEqual(got.dense, 2 / 2.5)

    def test_how_much_is_left_to_the_line(self):
        self.assertAlmostEqual(spare(check("words", 0.015, 0.03)), 0.5)
        self.assertAlmostEqual(spare(check("melody", 0.9, 0.8)), 0.5)
        self.assertLess(spare(check("buzz", 20.4, 18.0, False)), 0)
        self.assertEqual((spare(check("flips", 0, 0)), spare(check("phrase", 2, 0, False))), (1.0, -1.0))
        self.assertIsNone(spare(check("loud", -14.0, -14.0)))
        self.assertLess(spare(check("loud", -20.0, -14.0, False)), 0)

    def test_the_weakest_first(self):
        rows = [row("a", 60, words=(0.01, 0.03), buzz=(19.0, 18.0)), row("b", 60, words=(0.029, 0.03), buzz=(12.0, 18.0)), row("c", 60, words=(0.0, 0.03))]
        self.assertEqual([(key, failed, tight, count) for key, failed, tight, count, _ in weak(rows)], [("buzz", 1, 0, 2), ("words", 0, 1, 3)])

    def test_songs_like_this_one(self):
        """高さの近い曲から、1 曲 1 つ (新しい版)。その曲自身は数えない。そこで線に近かった項目だけを知らせる。"""
        rows = [row("low", 57, noise=(0.15, 0.16)), row("mid", 60, noise=(0.15, 0.16)), row("mid", 60, noise=(0.14, 0.16)), row("me", 60, noise=(0.5, 0.16)), row("high", 72, noise=(0.0, 0.16))]
        self.assertEqual([r.task for r in alike(Song(60, 0.3, 3), rows, 2, "me")], ["mid", "low"])
        self.assertEqual(alike(Song(60, 0.3, 3), rows, 1, "me")[0].checks["noise"]["value"], 0.14)
        with mock.patch.object(ledger, "NEAR", 2):
            self.assertEqual(len(advice(Song(60, 0.3, 3), rows, "me")), 1)
        self.assertEqual(advice(Song(72, 0.3, 3), [row("high", 72, noise=(0.0, 0.16)), row("high2", 71, noise=(0.01, 0.16))]), [])

    def test_the_voice_is_read_from_the_folder(self):
        self.assertEqual([voice_of(v) for v in ("best_pro_flow_e", "best_flow_e", "comp_pro_flow_e_again", "best_words_e", "")], ["pro", "標準", "pro", "標準", "標準"])

    def test_words_that_are_misheard(self):
        """言葉ごとに、聞き違えられた文字の割合。行の中の、違って聞こえた言葉だけが悪くなる。漢字の読みの違い (灯を = あかりを・とうを) は、聞き違いではない。"""
        note = lambda kana, end=False, line=0: {"kana": kana, "word_end": end, "line": line}  # noqa: E731
        score = {"sections": [{"notes": [note("ほ"), note("の"), note("お", True), note("ま"), note("う"), note("ー", True), note("と", line=1), note("う", line=1), note("お", True, 1)]}]}
        self.assertEqual(ledger.words_of(score), {0: ["ほのお", "まう"], 1: ["とうお"]})
        self.assertEqual(ledger.share_missed(["ほのお", "まう"], "ほのまう"), [1 / 3, 0])
        with tempfile.TemporaryDirectory() as folder:
            work, scores = Path(folder) / "work", Path(folder) / "scores"
            (scores / "fs_a" / "lead_flow").mkdir(parents=True)
            (scores / "fs_a" / "lead_flow" / "score.json").write_text(json.dumps(score), encoding="utf-8")
            for seed, text in ((1, "ほのまう"), (2, "炎舞う")):
                take = work / "a" / f"voice_base_vc_pro_flow_e_s{seed}"
                take.mkdir(parents=True)
                rows = [{"line": 0, "want": "ほのおまう", "text": text}, {"line": 1, "want": "とうお", "text": "灯を"}, {"line": 1, "want": "まえのかし", "text": "前の歌詞"}, {"line": 0, "want": "ほのおまう"}]
                (take / "comp_small.json").write_text(json.dumps({"lines": rows}), encoding="utf-8")
            found = ledger.hearing(work, scores)
        self.assertEqual({w: (h.times, round(h.missed, 3)) for w, h in found.items()}, {"ほのお": (2, 0.167), "まう": (2, 0.0), "とうお": (2, 0.0)})
        self.assertEqual(found["ほのお"].lines, [("ほのまう", 1)])

    def test_old_trials_are_left_out(self):
        with tempfile.TemporaryDirectory() as folder:
            for at, name in enumerate(("song_v6_pro", "r5_c", "song_v5")):
                made = Path(folder) / "sv_x" / name / "check.json"
                made.parent.mkdir(parents=True)
                made.write_text(json.dumps({"voice": "best_pro_flow_e", "checks": [check("words", 0.0, 0.03)]}), encoding="utf-8")
                os.utime(made, (1000 - at, 1000 - at))
            self.assertEqual([(r.name, r.song) for r in gather(Path(folder))], [("song_v5", None), ("song_v6_pro", None)])


if __name__ == "__main__":
    unittest.main()
