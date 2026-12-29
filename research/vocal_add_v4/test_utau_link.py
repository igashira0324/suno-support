"""Tests for utau_link.py (reading a score back from OpenUtau). No models, no songs: the score is made up and everything is written to a temp folder.

Run (in this folder): ../../server/venv/Scripts/python.exe -X utf8 -m unittest test_utau_link
"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf
import yaml

import make_song
import utau_link as link

TASK = "sv_0123456789ab"
WORDS = [[("か", 60, 2), ("ぜ", 62, 2), ("ー", 64, 2), ("が", 62, 1), ("っ", 62, 1), ("た", 60, 4)], [("お", 67, 4), ("を", 65, 2), ("ん", 64, 2), ("ー", 62, 4)]]      # (文字, 高さ, 16 分の数)


def plan_of(second_bar: float = 2.0) -> dict:
    """2 区間の曲。1 つ目は 120 BPM、2 つ目の 1 小節は second_bar 秒。"""
    unit = second_bar / 16
    return {"tempo": 120.0, "duration": 12.0, "sections": [
        {"label": "Verse 1", "bar": 2, "start": 3.0, "end": 5.0, "times": [3.0 + k * 0.125 for k in range(16)], "lines": []},
        {"label": "Chorus", "bar": 3, "start": 5.0, "end": 5.0 + second_bar, "times": [5.0 + k * unit for k in range(17)], "lines": []}]}


def score_of(plan: dict) -> dict:
    sections, mora = [], 0
    for k, (sec, words) in enumerate(zip(plan["sections"], WORDS), 1):
        unit, at, notes = sec["times"][1] - sec["times"][0], sec["times"][0] + 0.0123, []
        for i, (kana, pitch, length) in enumerate(words):
            mora += kana != "ー"
            vowel = {"か": ["k", "a"], "ぜ": ["z", "e"], "が": ["g", "a"], "っ": ["cl"], "た": ["t", "a"], "お": ["o"], "を": ["o"], "ん": ["N"]}
            phonemes = vowel[kana] if kana != "ー" else [notes[-1]["phonemes"][-1]]
            notes.append({"start": round(at, 4), "end": round(at + length * unit, 4), "pitch": pitch, "kana": kana, "phonemes": phonemes, "mora": mora, "line": k * 100, "word_end": i == len(words) - 1 or (k, i) == (1, 2)})
            at += length * unit
        sections.append({"section": k, "label": sec["label"], "start": sec["start"], "end": sec["end"], "notes": notes})
    return {"duration": plan["duration"], "sections": sections, "match": {"all": 1.0, "parts": [["Verse 1", 3.0, 1.0], ["Chorus", 5.0, 1.0]]}, "lyrics": [["風が 経った"], ["音"]]}


class Case(unittest.TestCase):
    bar = 2.0

    def setUp(self) -> None:
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        for target, name, value in ((link, "HERE", self.home), (link, "V3", self.home / "v3"), (make_song, "OUTPUTS", self.home / "out"), (make_song, "OLD", self.home / "old")):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.plan = {**plan_of(self.bar), "instrumental": str(self.home / "song.wav")}
        self.score = score_of(self.plan)
        sf.write(self.home / "song.wav", np.zeros((4000, 2), np.float32), 8000)
        link.write(link.V3 / f"cs_{TASK}" / "plan.json", self.plan)
        link.write(link.score_file(TASK, "flow"), self.score)
        link.write(self.home / "work" / TASK / "_lead" / "song.json", {"late": 0.0123})
        lead = [(n["start"], n["end"], n["pitch"]) for n in link.notes_of(self.score["sections"])]
        link.write(self.home / "work" / TASK / "_lead" / "melody_checked.json", lead)
        make_song.write(make_song.source_file(TASK), {"title": "風 の歌", "instrumental": str(self.home / "song.wav"), "lyrics": "[Verse 1]\n風が 経った\n[Chorus]\n音"})
        import follow_lead
        patch = mock.patch.object(follow_lead, "HERE", self.home)
        patch.start()
        self.addCleanup(patch.stop)
        self.path = link.export(TASK, "flow")

    def change(self, edit) -> None:
        """OpenUtau で直して保存したことにする。edit(パートのリスト, プロジェクト)"""
        project = link.load(self.path)
        edit(project["voice_parts"], project)
        self.path.write_text(yaml.safe_dump(project, allow_unicode=True), encoding="utf-8")

    def seal(self) -> str:
        return link.seal_of(TASK, "flow", link.source_of(TASK))

    def used(self) -> list:
        link.use(TASK, "flow")
        link.apply(TASK, "flow")
        return link.read(link.score_file(TASK, "flow"))["sections"]


class There(Case):
    def test_the_project(self) -> None:
        self.assertEqual(self.path.name, "風_の歌_01234567_flow.ustx")
        project = link.load(self.path)
        self.assertEqual([p["name"] for p in project["voice_parts"]], ["Verse 1", "Chorus"])
        self.assertEqual([n["lyric"] for n in project["voice_parts"][0]["notes"]], ["か", "ぜ", "+", "が", "っ", "た"])
        self.assertTrue((self.path.parent / link.BACKING).exists())
        self.assertEqual(project["tempos"], [{"position": 0, "bpm": 120.0}])
        # 曲の小節の最初の音 (3.0123 秒) が、OpenUtau の小節線に来る。伴奏は、そのぶん (12 ティック) だけ手前に置かれる
        beat = link.Beat([(0, 120.0)], project["wave_parts"][0]["position"])
        self.assertEqual((beat.tick(3.0123) % 1920, beat.tick(3.0) % 1920), (0, 1920 - 12))
        self.assertAlmostEqual(beat.second(beat.tick(3.0)), 3.0, 3)
        self.assertEqual([(p["position"] + n["position"]) % link.GRID for p in project["voice_parts"] for n in p["notes"]], [0] * 10)

    def test_nothing_changed(self) -> None:
        self.assertEqual(link.state(TASK, "flow"), {"path": str(self.path), "changed": 0, "edits": [], "used": True, "problem": ""})
        self.assertEqual(link.use(TASK, "flow"), {"changed": 0})
        self.assertEqual(self.seal(), "")
        self.assertEqual(link.edited([link.Row(*r) for r in link.read(link.base_file(TASK, "flow"))["rows"]], link.read(link.base_file(TASK, "flow"))), self.score["sections"])      # 1 ミリ秒も動かない


class Changing(There):
    """途中でテンポの変わる曲でも、同じように往復できる。"""
    bar = 1.75

    def test_the_project(self) -> None:
        project = link.load(self.path)
        self.assertEqual([round(t["bpm"], 1) for t in project["tempos"]], [120.0, 137.1, 120.0])      # 歌う区間のあとは、曲のテンポに戻る
        base = link.read(link.base_file(TASK, "flow"))
        beat = link.Beat([tuple(t) for t in base["tempos"]], base["at"])
        for n in link.notes_of(self.score["sections"]):
            self.assertAlmostEqual(beat.second(beat.tick(n["start"])), n["start"], 2)
        self.assertLessEqual(-beat.tick(5.0) % 1920, link.GRID // 2)            # 曲の小節の頭は、小節線のすぐ手前
        self.assertLessEqual(abs(beat.tick(6.75) - beat.tick(5.0) - 1920), 2)


class Edits(Case):
    def test_pitch(self) -> None:
        def edit(parts, _):
            parts[1]["notes"][0]["tone"] = 69
        self.change(edit)
        now = link.state(TASK, "flow")
        self.assertEqual((now["changed"], now["used"], now["problem"]), (1, False, ""))
        got = link.use(TASK, "flow")
        self.assertEqual((got["changed"], got["before"]), (1, 1.0))
        self.assertAlmostEqual(got["match"], 1 - 4 / 25, 1)                    # 主旋律から外れたぶん、一致の見込みが下がる
        self.assertTrue(link.state(TASK, "flow")["used"])
        link.apply(TASK, "flow")
        score = link.read(link.score_file(TASK, "flow"))
        want = copy.deepcopy(self.score["sections"])
        want[1]["notes"][0]["pitch"] = 69
        self.assertEqual(score["sections"], want)                              # ほかの音は、1 つも変わらない
        self.assertEqual((score["edited"]["changed"], score["lyrics"]), (1, self.score["lyrics"]))
        self.assertTrue(self.seal().startswith("utau "))

    def test_dragged_with_the_mouse(self) -> None:
        """OpenUtau は、引っぱった音の頭を手前の目盛りに吸い付ける。目盛りに乗っていない音でも、上下に引っぱっただけなら、始まりは変わらない。"""
        score = copy.deepcopy(self.score)
        score["sections"][1]["notes"][1]["start"] = score["sections"][1]["notes"][0]["end"] = 5.5123 + 0.0417      # 「を」だけ、16 分の目盛りから 40 ティック遅い
        link.write(link.score_file(TASK, "flow"), score)
        link.export(TASK, "flow")
        clean = self.path.read_bytes()
        for unit in (120, 60, 30):                                             # 見ている広さで変わる
            with self.subTest(unit):
                self.path.write_bytes(clean)

                def drag(parts, _):
                    for part, k in ((0, 0), (1, 1)):
                        note = parts[part]["notes"][k]
                        note["position"], note["tone"] = (parts[part]["position"] + note["position"]) // unit * unit - parts[part]["position"], note["tone"] + 2
                self.change(drag)
                want = copy.deepcopy(score["sections"])
                want[0]["notes"][0]["pitch"] += 2
                want[1]["notes"][1]["pitch"] += 2
                now = link.state(TASK, "flow")
                self.assertEqual([(x["clock"], x["kana"], x["did"]) for x in now["edits"]], [("0:03.0", "か", "高さ +2 半音"), ("0:05.6", "を", "高さ +2 半音")])
                rows = link.read_project(link.load(self.path), link.read(link.base_file(TASK, "flow")))
                self.assertEqual(link.edited(rows, link.read(link.base_file(TASK, "flow"))), want)

    def test_moved_on_purpose(self) -> None:
        """わざと目盛り 1 つ動かした音は、元に戻さない。"""
        def edit(parts, _):
            parts[0]["notes"][5]["position"] += 60
            parts[1]["notes"][0]["position"] -= 60
        self.change(edit)
        now = link.state(TASK, "flow")
        self.assertEqual([(x["kana"], x["did"]) for x in now["edits"]], [("た", "始まりを 0.06 秒遅く"), ("お", "始まりを 0.06 秒早く")])
        self.assertAlmostEqual(self.used()[1]["notes"][0]["start"], 5.0123 - 0.0625, 3)

    def test_told_in_words(self) -> None:
        def edit(parts, _):
            a, b = parts[0]["notes"], parts[1]["notes"]
            a[1]["tone"], a[2]["tone"] = 64, 62                                # 「ぜー」の 2 つの音
            a[5]["duration"] -= 120
            b[0]["duration"] = 240
            b.insert(1, {**copy.deepcopy(b[0]), "position": b[0]["position"] + 240, "tone": 69, "lyric": "+"})
        self.change(edit)
        self.assertEqual([(x["at"], x["kana"], x["did"]) for x in link.state(TASK, "flow")["edits"]],
                         [(3.26, "ぜー", "高さ +2・−2 半音"), (4.01, "た", "0.12 秒短く"), (5.01, "お", "2 つの音に分けた。高さ G4→A4")])

    def test_a_note_added_by_a_click(self) -> None:
        """ペンの道具で何もない所をクリックすると、「a」という音が増える。消し方を知らせる。"""
        def edit(parts, _):
            parts[1]["notes"].insert(1, {**copy.deepcopy(parts[1]["notes"][0]), "position": 240, "duration": 60, "lyric": "a"})
        self.change(edit)
        problem = link.state(TASK, "flow")["problem"]
        self.assertIn("「a」が増えています", problem)
        self.assertIn("右クリックして「音符を削除」", problem)

    def test_length_split_and_join(self) -> None:
        def edit(parts, _):
            a, b = parts[0]["notes"], parts[1]["notes"]
            del a[2]                                                           # 「ぜー」の、のばす音を消して、
            a[1]["duration"] = 480                                             # 「ぜ」を長くする
            b[0]["duration"] = 240                                             # 「お」を 2 つの高さに分ける
            b.insert(1, {**copy.deepcopy(b[0]), "position": b[0]["position"] + 240, "tone": 69, "lyric": "ー"})
        self.change(edit)
        a, b = (s["notes"] for s in self.used())
        self.assertEqual([(n["kana"], n["pitch"], n["word_end"]) for n in a[:3]], [("か", 60, False), ("ぜ", 62, True), ("が", 62, False)])      # 言葉の切れ目は、のばす音から文字へ移る
        self.assertAlmostEqual(a[1]["end"], a[2]["start"], 3)
        self.assertEqual([(n["kana"], n["pitch"], n["phonemes"]) for n in b[:3]], [("お", 67, ["o"]), ("ー", 69, ["o"]), ("を", 65, ["o"])])
        self.assertEqual((b[1]["mora"], b[1]["line"]), (b[0]["mora"], b[0]["line"]))
        self.assertAlmostEqual(b[1]["start"], 5.0123 + 0.25, 3)

    def test_small_tsu_goes_with_the_note_before(self) -> None:
        def edit(parts, _):
            parts[0]["notes"][3]["tone"] = 65
        self.change(edit)
        a = self.used()[0]["notes"]
        self.assertEqual([(n["kana"], n["pitch"]) for n in a[3:5]], [("が", 65), ("っ", 65)])

    def test_words_cannot_change(self) -> None:
        def edit(parts, _):
            parts[0]["notes"][0]["lyric"] = "は"
            del parts[1]["notes"][2]
        self.change(edit)
        now = link.state(TASK, "flow")
        self.assertIn("0:03.0 の「か」が「は」に変わっています", now["problem"])
        self.assertIn("「ん」がなくなっています", now["problem"])
        self.assertRaises(link.Broken, link.use, TASK, "flow")
        self.assertEqual(self.seal(), "")

    def test_same_words_in_another_spelling(self) -> None:
        def edit(parts, _):
            parts[0]["notes"][0].update(lyric="カ[k a]", tone=59)
            parts[1]["notes"][1]["lyric"] = "お"
        self.change(edit)
        self.assertEqual(link.state(TASK, "flow")["problem"], "")
        self.assertEqual(self.used()[1]["notes"][1]["kana"], "を")

    def test_what_cannot_be_sung(self) -> None:
        def short(parts, _):
            parts[0]["notes"][1]["position"] = parts[0]["notes"][0]["position"] + 20
        self.change(short)
        self.assertIn("短すぎます", link.state(TASK, "flow")["problem"])

        def high(parts, _):
            parts[0]["notes"][1]["position"] = parts[0]["notes"][0]["position"] + 240
            parts[0]["notes"][1]["tone"] = 100
        self.change(high)
        self.assertIn("高すぎて", link.state(TASK, "flow")["problem"])

    def test_backing_or_tempo_moved(self) -> None:
        def wave(_, project):
            project["wave_parts"][0]["position"] += 480
        self.change(wave)
        self.assertIn("伴奏の位置", link.state(TASK, "flow")["problem"])

        def tempo(_, project):
            project["wave_parts"][0]["position"] -= 480
            project["tempos"][0]["bpm"] = 100
        self.change(tempo)
        self.assertIn("テンポ", link.state(TASK, "flow")["problem"])

        def gone(_, project):                                                  # 伴奏を消して、歌だけで直していても、かまわない
            project["wave_parts"], project["tempos"][0]["bpm"] = [], 120
        self.change(gone)
        self.assertEqual(link.state(TASK, "flow")["problem"], "")

    def test_not_a_project(self) -> None:
        self.path.write_text("{", encoding="utf-8")
        self.assertIn("読めません", link.state(TASK, "flow")["problem"])


class Files(Case):
    def louder(self, tone: int = 69) -> None:
        def edit(parts, _):
            parts[1]["notes"][0]["tone"] = tone
        self.change(edit)

    def test_opening_again_keeps_the_edit(self) -> None:
        self.louder()
        before = self.path.read_bytes()
        self.assertEqual(link.export(TASK, "flow"), self.path)
        self.assertEqual(self.path.read_bytes(), before)
        self.used()                                                            # 歌い直したあと (score.json も、直したもの)
        self.assertEqual(link.export(TASK, "flow"), self.path)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(link.state(TASK, "flow")["used"])

    def test_lost_file_comes_back_with_the_edit(self) -> None:
        self.louder()
        self.used()
        self.path.unlink()
        self.assertIsNone(link.state(TASK, "flow"))
        link.export(TASK, "flow")
        now = link.state(TASK, "flow")
        self.assertEqual((now["changed"], now["used"], now["problem"]), (1, True, ""))

    def test_back_to_the_first_score(self) -> None:
        self.louder()
        link.use(TASK, "flow")
        old = link.reset(TASK, "flow")
        self.assertTrue(old.exists())                                          # 直したものは、消さない
        self.assertFalse(self.path.exists())
        self.assertEqual((self.seal(), link.state(TASK, "flow")), ("", None))

    def test_new_words_make_a_new_project(self) -> None:
        """楽譜が書き直されて合わなくなったら、直したファイルは残して、新しく書き出す。"""
        self.louder()
        score = copy.deepcopy(self.score)
        score["sections"][0]["notes"][0]["pitch"] = 59
        link.write(link.score_file(TASK, "flow"), score)
        link.export(TASK, "flow")
        self.assertEqual(link.state(TASK, "flow")["changed"], 0)
        self.assertEqual(len(list(self.path.parent.glob("*.ustx"))), 2)

    def test_an_old_score_without_the_match(self) -> None:
        """旋律との一致が書かれていない、古い楽譜でも開ける (その場で測る)。"""
        link.write(link.score_file(TASK, "flow"), {k: x for k, x in self.score.items() if k != "match"})
        link.base_file(TASK, "flow").unlink()
        link.export(TASK, "flow")
        self.assertEqual(link.read(link.base_file(TASK, "flow"))["match"]["all"], 1.0)

    def test_new_lyrics_by_command(self) -> None:
        """同じ名前のまま歌詞を直したら (コマンドでだけできる)、前に直した楽譜は使わない。戻せば、また使う。"""
        self.louder()
        link.use(TASK, "flow")
        self.assertTrue(self.seal())
        given = make_song.read(make_song.source_file(TASK))
        make_song.write(make_song.source_file(TASK), {**given, "lyrics": "[Verse 1]\n別の言葉"})
        self.assertEqual((self.seal(), link.state(TASK, "flow"), link.use(TASK, "flow"), link.apply(TASK, "flow")), ("", None, {"changed": 0}, 0))
        link.export(TASK, "flow")
        self.assertEqual(link.state(TASK, "flow")["changed"], 0)
        self.assertEqual(len(list(self.path.parent.glob("*.ustx"))), 2)                     # 直したファイルは、消えない

    def test_a_file_in_another_shape(self) -> None:
        """OpenUtau が新しくなって書き方が変わっても、止まらずに知らせる。"""
        path = link.export(TASK, "flow")
        for old, new in (("lyric:", "text:"), ("tone: ", "tone: x"), ("tracks:", "tracks: 5\nold_tracks:")):
            with self.subTest(old):
                whole = path.read_text(encoding="utf-8-sig")
                path.write_text(whole.replace(old, new), encoding="utf-8-sig")
                self.assertIn("読めません", link.state(TASK, "flow")["problem"])
                path.write_text(whole, encoding="utf-8-sig")

    def test_a_record_from_before_the_mark(self) -> None:
        """指紋の無い古い記録は、無いものとして書き出し直す。"""
        base = link.read(link.base_file(TASK, "flow"))
        link.write(link.base_file(TASK, "flow"), {k: x for k, x in base.items() if k != "source"})
        self.assertIsNone(link.state(TASK, "flow"))
        link.export(TASK, "flow")
        self.assertEqual(link.state(TASK, "flow")["changed"], 0)

    def test_the_first_score_changed_under_the_edit(self) -> None:
        """採譜を直すと、はじめの楽譜が変わる。直した楽譜を黙って重ねずに、知らせて止まる。"""
        self.louder()
        link.use(TASK, "flow")
        self.assertEqual((link.apply(TASK, "flow"), link.apply(TASK, "flow")), (1, 1))      # 2 度かけても同じ
        score = copy.deepcopy(self.score)
        score["sections"][0]["notes"][1]["pitch"] = 50
        link.write(link.score_file(TASK, "flow"), score)
        self.assertRaises(link.Broken, link.apply, TASK, "flow")
        self.assertEqual(link.read(link.score_file(TASK, "flow")), score)

    def test_only_one_window(self) -> None:
        with mock.patch.object(link, "is_open", return_value=True), mock.patch.object(link, "OPENUTAU", self.path), mock.patch.object(link.os, "startfile", create=True) as start:
            self.assertRaises(link.Broken, link.show, self.path)
            start.assert_not_called()


class Making(Case):
    """make_song.py は、使うと決めた楽譜があるときだけ、楽譜の工程からやり直す。"""

    def step(self):
        with mock.patch.object(make_song, "HERE", self.home), mock.patch.object(make_song, "sample_seal", return_value=""):
            return next(s for s in make_song.steps_of(TASK, 6) if s.key == "score_flow")

    def test_the_step(self) -> None:
        first = self.step()
        self.assertEqual((len(first.chains[0]), first.seal), (1, ""))

        def edit(parts, _):
            parts[1]["notes"][0]["tone"] = 69
        self.change(edit)
        self.assertEqual(self.step(), first)                                   # OpenUtau で保存しただけでは、変わらない
        link.use(TASK, "flow")
        now = self.step()
        self.assertEqual((len(now.chains[0]), now.seal), (2, self.seal()))
        self.assertEqual(now.chains[0][1][-3:], ("apply", "--rule", "flow"))
        link.reset(TASK, "flow")
        self.assertEqual(self.step(), first)


if __name__ == "__main__":
    unittest.main()
