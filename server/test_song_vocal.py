"""Tests for song_vocal_service.py and routers/song_vocal.py (the pipeline itself is tested in research/vocal_add_v4/test_make_song.py).

Run: server/venv/Scripts/python.exe server/test_song_vocal.py   (CPU only; writes to temp folders)
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import BackgroundTasks, HTTPException  # noqa: E402
from pydantic import ValidationError  # noqa: E402

import gpu_lease_holder  # noqa: E402
import lead_placement  # noqa: E402
import song_vocal_service as service  # noqa: E402
from core.jobs import WAITING, GpuBusy  # noqa: E402
from core.state import tasks  # noqa: E402
from routers import song_vocal as router  # noqa: E402
from routers import svs  # noqa: E402
from test_lead_placement import flat_song, phonemes_for, phrases  # noqa: E402

make_song = service.make_song


class Case(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        for target, name, value in ((make_song, "HERE", self.base / "v4"), (service.hear, "HERE", self.base / "v4"), (make_song, "OLD", self.base / "v3"), (make_song, "OUTPUTS", self.base / "outputs" / "song_vocal"),
                                    (service.settings, "output_dir", self.base / "outputs")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        before = dict(tasks)
        tasks.clear()
        self.addCleanup(lambda: (tasks.clear(), tasks.update(before)))
        self.audio = self.base / "曲 その1.wav"
        self.audio.write_bytes(b"RIFF")

    def make(self, name: str, version: int, chorus: bool = True, ok: bool = True, singer: str = "", band: str = "") -> None:
        """できあがった曲があることにする。"""
        folder = make_song.HERE / "work" / name / make_song.out_name(version, chorus, singer, band)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "check.json").write_text(json.dumps({"ok": ok, "checks": [{"key": "melody", "ok": ok}]}), encoding="utf-8")
        for path in make_song.files_of(name, version, chorus, singer, band).values():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")


class Songs(Case):
    def test_the_same_song_keeps_its_name_even_if_uploaded_again(self) -> None:
        first = service.prepare(self.audio, "[Verse 1]\nあ")
        again = self.base / "別の場所.wav"
        again.write_bytes(self.audio.read_bytes())
        self.assertEqual(service.prepare(again, "[Verse 1]\nあ\n"), first)
        self.assertRegex(first, service.NAME)
        self.assertEqual(service.title_of(first), "曲 その1")          # 題名は、はじめに付けたもののまま
        self.assertNotEqual(service.prepare(self.audio, "[Verse 1]\nい"), first)
        self.assertNotEqual(service.prepare(self.audio, "[Verse 1]\nあ", "Rock"), first)
        self.audio.unlink()
        make_song.seals(first)                                          # 元のファイルが消えても、写しで続けられる

    def test_another_key_is_another_song(self) -> None:
        plain, low = service.prepare(self.audio, "[Verse 1]\nあ"), service.prepare(self.audio, "[Verse 1]\nあ", key=-6)
        self.assertNotEqual(plain, low)
        self.assertEqual(service.prepare(self.audio, "[Verse 1]\nあ", key=-6), low)
        self.make(low, 6)
        found = service.songs()[0]
        self.assertEqual((found["song"], found["key"], Path(found["instrumental"]).read_bytes()), (low, -6, b"RIFF"))       # もう一度使うときは、もとの伴奏から
        self.assertEqual(router.instrumental(low).path, Path(found["instrumental"]))
        self.assertIn("_key-6_v6", found["versions"][0]["audio_url"])

    def test_a_song_made_the_old_way_is_made_anew_beside_it(self) -> None:
        """作り方が変わる前の曲を、同じ伴奏と歌詞でもう一度頼むと、別の曲として、新しい作り方で作る。前の曲は残り、すすめる知らせは消える。"""
        words = "[Verse 1]\nあ"
        old = service.prepare(self.audio, words, title="題")
        self.make(old, 6)
        beat = {"beats": 244, "misread": [1.0] * 114, "wrong": True}
        make_song.write(make_song.source_file(old).with_name("beat.json"), beat)
        self.assertEqual((service.songs()[0]["anew"], service.prepare(self.audio, words)), ("", old))            # いまの作り方の曲なら、同じ曲の続き
        make_song.write(make_song.source_file(old), {k: v for k, v in make_song.read(make_song.source_file(old)).items() if k != "method"})
        found = service.songs()[0]
        self.assertIn("47%", found["anew"])
        make_song.write(make_song.source_file(old).with_name("beat.json"), {**beat, "misread": [], "wrong": False})
        self.assertEqual(service.songs()[0]["anew"], "")                                                         # 前の作り方でも、拍が合っている曲には、すすめない
        make_song.write(make_song.source_file(old).with_name("beat.json"), beat)
        new = service.prepare(Path(found["instrumental"]), found["lyrics"], found["caption"], found["title"], found["key"])
        self.assertNotEqual(new, old)
        self.assertEqual((make_song.method_of(old), make_song.method_of(new), service.title_of(new)), (1, make_song.METHOD, "題"))
        self.assertEqual(service.prepare(self.audio, words), new)                                                # 2 度目からは、新しいほうの続き
        self.make(new, 6)
        self.assertEqual({s["song"]: s["anew"] for s in service.songs()}, {old: "", new: ""})

    def test_lists_each_voice_of_a_song(self) -> None:
        name = service.prepare(self.audio, "[Verse 1]\nあ")
        self.make(name, 6)
        make_song.write(make_song.steps_folder(name) / make_song.WANTED, {"version": 6, "chorus": True, "who": "metan"})
        self.assertEqual(service.songs()[0]["unfinished"], {"version": 6, "chorus": True, "singer": "metan", "band": ""})
        self.make(name, 6, singer="metan")
        found = service.songs()[0]
        self.assertEqual((sorted(r["singer"] for r in found["versions"]), found["unfinished"]), (["", "metan"], None))
        self.assertEqual(len({r["audio_url"] for r in found["versions"]}), 2)
        make_song.write(make_song.steps_folder(name) / make_song.WANTED, {"version": 6, "chorus": True})       # 歌声を選べるようになる前の記録
        self.assertIsNone(service.songs()[0]["unfinished"])

    def test_lists_each_backing_of_a_song(self) -> None:
        name = service.prepare(self.audio, "[Verse 1]\nあ")
        self.make(name, 6)
        make_song.write(make_song.steps_folder(name) / make_song.WANTED, {"version": 6, "chorus": True, "who": "", "band": "rock"})
        self.assertEqual(service.songs()[0]["unfinished"], {"version": 6, "chorus": True, "singer": "", "band": "rock"})          # 元の伴奏の版だけでは、済んだことにしない
        self.make(name, 6, band="rock")
        self.make(name, 6, singer="metan", band="rock2")
        (make_song.HERE / "work" / name / "song_v6_trial").mkdir()                                                                 # 手で作った別の名前のものは、一覧に出さない
        found = service.songs()[0]
        self.assertIsNone(found["unfinished"])
        self.assertEqual({(r["singer"], r["band"], r["band_name"], r["credit"]) for r in found["versions"]},
                         {("", "", "", "歌:コシラズ"), ("", "rock", "シンフォニックロック", "歌:コシラズ"), ("metan", "rock2", "シンフォニックロック（別の演奏 2）", "VOICEVOX:四国めたん")})
        self.assertEqual(len({r["audio_url"] for r in found["versions"]}), 3)
        self.make(name, 6, band="rock_own")
        self.assertEqual([r["band_name"] for r in service.songs()[0]["versions"] if r["band"] == "rock_own"], ["シンフォニックロック + 元の演奏"])

    def test_lists_what_is_made_and_what_stopped(self) -> None:
        name = service.prepare(self.audio, "[Verse 1]\nあ", title="題 #1")
        self.assertEqual(service.songs(), [])
        make_song.write(make_song.steps_folder(name) / make_song.WANTED, {"version": 4, "chorus": True})
        self.assertEqual([(s["title"], s["versions"], s["unfinished"]) for s in service.songs()], [("題 #1", [], {"version": 4, "chorus": True, "singer": "", "band": ""})])
        self.make(name, 4)
        self.make(name, 5, chorus=False, ok=False)
        found = service.songs()[0]
        self.assertIsNone(found["unfinished"])
        self.assertEqual({(v["version"], v["chorus"], v["ok"]) for v in found["versions"]}, {(4, True, True), (5, False, False)})
        self.assertRegex(found["versions"][0]["audio_url"], r"^/outputs/song_vocal/題_1_")

    def test_versions_and_the_default(self) -> None:
        self.assertEqual([v["number"] for v in service.versions() if v["default"]], [make_song.DEFAULT_VERSION])

    def test_the_singer_the_form_starts_with(self) -> None:
        """好まれた声が、はじめに選ばれている。その見本が無ければ、標準の歌声。"""
        with mock.patch.object(make_song, "VOICES", self.base):
            self.assertEqual([s["key"] for s in service.singers() if s["default"]], [""])
            (self.base / f"{service.DEFAULT_SINGER}.wav").write_bytes(b"x")
            self.assertEqual([(s["key"], s["ready"]) for s in service.singers() if s["default"]], [(service.DEFAULT_SINGER, True)])


class Running(Case):
    def fake(self, behave):
        """make_song.Runner の代わり。behave(runner) が中身。"""
        class Runner:
            def __init__(self, name, version, chorus, say=None, gpu=None, who="", band=""):
                self.steps = [make_song.Step("read", "採譜する", "gpu", 1, ()), make_song.Step("b", "歌う", "cpu", 1, ())]
                self.gpu, self.stopped, self.missed = gpu, threading.Event(), ""

            def cancel(self):
                self.stopped.set()

            def run(self):
                behave(self)
        return mock.patch.object(make_song, "Runner", Runner)

    def go(self, behave, version: int = 5) -> dict:
        name = service.prepare(self.audio, "[Verse 1]\nあ")
        service.new_task("t1", name, version, True)
        with self.fake(behave), mock.patch.object(make_song, "export", lambda name, version, chorus, who, band: self.make(name, version, chorus, singer=who, band=band)):
            service.run("t1", name, version, True)
        return tasks["t1"]

    @staticmethod
    def event(what="tick", ok=(), running=(), progress=10.0, title=None) -> dict:
        return {"what": what, "ok": set(ok), "running": list(running), "progress": progress, "left": 12.4, "title": title}

    def test_progress_and_result(self) -> None:
        seen = []

        def behave(r):
            r.say(self.event(running=[("read", "採譜する", 3.0)]))
            seen.append(json.loads(json.dumps(tasks["t1"])))
            lab = make_song.HERE / "work" / tasks["t1"]["song"] / "_lead" / "sheetsage" / service.hear.LEAD
            lab.parent.mkdir(parents=True)
            lab.write_text("0.0\t9.0\t67\t0\n", encoding="utf-8")
            r.say(self.event("done", ok=["read"], running=[("b", "歌う", 0.0)], progress=60))
            seen.append(json.loads(json.dumps(tasks["t1"])))
            r.say(self.event(ok=["read"], running=[("b", "歌う", 1.0)], progress=55))
        end = self.go(behave)
        self.assertEqual([(s["stage"], s["progress"], s["minutes_left"], [x["state"] for x in s["steps"]]) for s in seen],
                         [("採譜する", 10, 12, ["running", "todo"]), ("歌う", 60, 12, ["done", "running"])])
        self.assertEqual((seen[0].get("notice"), "もう歌が入っている" in seen[1]["notice"]), (None, True))         # 採譜が済んだら、すぐに知らせる
        self.assertEqual((end["status"], end["progress"], end["result"]["version"], end["result"]["ok"]), ("completed", 100, 5, True))

    def test_waiting_for_memory_is_shown(self) -> None:
        seen = []

        def behave(r):
            for waiting, more in ((True, ()), (True, (("c", "混ぜる", 1.0),)), (True, ()), (False, ())):
                r.say({**self.event(running=[("b", "歌う", 1.0), *more]), "waiting": waiting})
                seen.append(tasks["t1"]["stage"])
        self.go(behave)
        self.assertEqual(seen, [service.NO_ROOM, "歌う、混ぜる", service.NO_ROOM, "歌う"])
        self.assertTrue(service.NO_ROOM.startswith(service.WAITING))

    def test_words_that_will_not_fit_are_told_before_the_long_steps(self) -> None:
        seen = []

        def behave(r):
            score = make_song.OLD / "work" / f"fs_{tasks['t1']['song']}" / "lead_words" / "score.json"
            for ok, match in ((["read"], None), (["read", "score_words"], {"all": 0.7, "parts": [["Outro", 157.2, 0.4]]}), (["read", "score_words"], None)):
                if match:
                    make_song.write(score, {"match": match})
                r.say(self.event(ok=ok, running=[("b", "歌う", 0.0)]))
                seen.append(tasks["t1"]["notice"])
        self.go(behave)
        self.assertEqual((seen[0], "2:37 Outro（35%） で、文字の数" in seen[1], seen[2] == seen[1]), ("", True, True))

    def test_failure_is_shown_as_it_is(self) -> None:
        def behave(r):
            raise make_song.Failed("「楽譜を書く」で止まりました。字数が多すぎます")
        end = self.go(behave)
        self.assertEqual((end["status"], end["error"]), ("failed", "「楽譜を書く」で止まりました。字数が多すぎます"))

    def test_the_song_is_given_even_if_the_ai_mix_failed(self) -> None:
        def behave(r):
            r.say(self.event("missed", ok=["read"], title="混ぜ直す"))
            r.missed = "「混ぜ直す」だけができませんでした。メモリーが足りません"
        end = self.go(behave)
        self.assertEqual((end["status"], end["result"]["version"]), ("completed", 5))
        self.assertIn("メモリーが足りません\nもとの仕上げの曲はできています", end["missed"])
        tasks.clear()
        self.assertNotIn("missed", self.go(lambda r: None))

    def test_cancel_reaches_the_pipeline(self) -> None:
        def behave(r):
            tasks["t1"]["status"] = "cancelled"
            if not r.stopped.wait(5):
                raise AssertionError("止まらない")
            raise make_song.Stopped("止めました")
        end = self.go(behave)
        self.assertEqual((end["status"], "続きから" in end["stage"]), ("cancelled", True))

    def test_waits_for_another_app_instead_of_giving_up(self) -> None:
        tries, stages, runner = [], [], []
        both = [("a", "伴奏を分ける", 3.0), ("b", "歌う", 1.0)]

        @contextmanager
        def slot(task_id, purpose):
            tries.append(task_id)
            if len(tries) == 2:                                             # 待っているあいだにも、知らせは来る
                for running in (both[:1], both):
                    runner[0].say(self.event(running=running))
                    stages.append(tasks["t1"]["stage"])
            if len(tries) < 3:
                raise GpuBusy("remotion が使っています。終わってからもう一度お試しください。")
            yield

        def behave(r):
            runner.append(r)
            with r.gpu(r.steps[0]):
                r.say(self.event(running=both[:1]))
                stages.append(tasks["t1"]["stage"])
        with mock.patch.object(service, "gpu_slot", slot), mock.patch.object(service, "RETRY", 0.01):
            self.assertEqual(self.go(behave)["status"], "completed")
        self.assertEqual(len(tries), 3)
        self.assertTrue(stages[0].startswith(WAITING) and "自動で続けます" in stages[0] and "remotion" in stages[0] and "お試しください" not in stages[0], stages)
        self.assertEqual(stages[1:], ["伴奏を分ける、歌う", "伴奏を分ける"])      # 順番が来たら、待っている知らせは消える

    def test_the_lease_is_free_between_gpu_steps(self) -> None:
        self.assertIn(service.TASK_TYPE, gpu_lease_holder.SLOT_ONLY_TYPES)


class Api(Case):
    def setUp(self) -> None:
        super().setUp()
        self.ran = []
        self.in_the_way = ""
        for target, name, value in ((router, "missing_parts", lambda: []), (service, "run", lambda *a: self.ran.append(a)), (service.gpu_turn, "in_the_way", lambda need=9500: self.in_the_way)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self, **body) -> dict:
        """POST /start と同じ。背景の仕事は、その場で動かす。"""
        later = BackgroundTasks()
        got = router.start(router.StartRequest(**body), later)
        for job in later.tasks:
            job.func(*job.args)
        return got

    def refused(self, **body) -> int:
        with self.assertRaises(HTTPException) as seen:
            self.start(**body)
        return seen.exception.status_code

    def test_start_a_new_song_and_another_version(self) -> None:
        got = self.start(instrumental_url=str(self.audio), lyrics="[Verse 1]\nあ\n[Chorus]\nい", title="題")
        name = got["song"]
        self.assertEqual(self.ran, [(got["task_id"], name, make_song.DEFAULT_VERSION, True, "", "")])
        self.assertEqual(self.refused(song=name, version=3), 409)                        # 1 つずつ
        tasks[got["task_id"]]["status"] = "completed"
        self.start(song=name, version=3, chorus=False)
        self.assertEqual(self.ran[-1][1:], (name, 3, False, "", ""))

    def test_start_with_a_new_backing(self) -> None:
        self.assertEqual([b["key"] for b in router.health()["bands"]], ["", *make_song.BANDS])
        got = self.start(instrumental_url=str(self.audio), lyrics="[Chorus]\nあ", band="rock")
        self.assertEqual((self.ran[-1][1:], tasks[got["task_id"]]["band"]), ((got["song"], make_song.DEFAULT_VERSION, True, "", "rock"), "rock"))
        tasks[got["task_id"]]["status"] = "completed"
        self.start(song=got["song"], singer="husky", band="rock2")
        self.assertEqual(self.ran[-1][4:], ("husky", "rock2"))
        tasks[list(tasks)[-1]]["status"] = "completed"
        self.start(song=got["song"], band="rock2_own")
        self.assertEqual(self.ran[-1][4:], ("", "rock2_own"))
        self.assertEqual([self.refused(song=got["song"], band=b) for b in ("jazz", "rock1", "../rock", "_own", "jazz_own", "rock_own_own")], [400] * 6)

    def test_start_in_another_key(self) -> None:
        got = self.start(instrumental_url=str(self.audio), lyrics="[Chorus]\nあ", key=-6)
        self.assertEqual(make_song.read(make_song.source_file(got["song"]))["key"], -6)
        self.assertRaises(ValidationError, router.StartRequest, lyrics="あ", key=7)

    def test_a_character_s_voice(self) -> None:
        """選べる歌声の一覧、知らない歌声、VOICEVOX が入っていないとき。"""
        body = {"instrumental_url": str(self.audio), "lyrics": "[Chorus]\nあ"}
        for name in make_song.DESIGNS:
            (self.base / f"{name}.wav").write_bytes(b"x")
        samples = mock.patch.object(make_song, "VOICES", self.base)
        samples.start()
        self.addCleanup(samples.stop)
        with mock.patch.object(make_song, "ENGINE", self.audio):
            found = router.health()["singers"]
            self.assertEqual((found[0]["key"], found[0]["credit"], found[0]["ready"], found[0]["minutes"]), ("", "歌:コシラズ", True, 0))
            self.assertTrue(all(s["credit"] and s["terms"] for s in found))
            self.assertIn(("zundamon", "VOICEVOX:ずんだもん", True), [(s["key"], s["credit"], s["ready"]) for s in found])
            self.assertEqual(self.refused(**body, singer="nobody"), 400)
            self.start(**body, singer="zundamon")
        self.assertEqual(self.ran[-1][2:], (make_song.DEFAULT_VERSION, True, "zundamon", ""))
        tasks.clear()
        with mock.patch.object(make_song, "ENGINE", self.base / "no.exe"):
            self.assertEqual([s["key"] for s in router.health()["singers"] if s["ready"]], ["", *make_song.DESIGNS])      # 作った声は、VOICEVOX が要らない
            self.assertEqual(self.refused(**body, singer="zundamon"), 503)
            self.start(**body)                                                          # 標準の歌声は、いつでも作れる

    def test_refuses_what_cannot_work(self) -> None:
        sung = "[Chorus]\nあ"
        for body, code in (({"instrumental_url": str(self.audio), "lyrics": " "}, 400), ({"instrumental_url": "/outputs/no.wav", "lyrics": sung}, 404), ({"instrumental_url": "", "lyrics": sung}, 404),
                           ({"instrumental_url": str(self.audio), "lyrics": sung, "version": 9}, 400), ({"song": "sv_000000000000"}, 404), ({"song": "../x"}, 404),
                           ({"instrumental_url": __file__, "lyrics": sung}, 400)):
            self.assertEqual(self.refused(**body), code, body)
        self.assertEqual((self.ran, dict(tasks)), ([], {}))
        with mock.patch.object(router, "missing_parts", lambda: ["yue2"]):
            self.assertEqual(self.refused(instrumental_url=str(self.audio), lyrics="あ"), 503)
        self.assertRaises(ValidationError, router.StartRequest, lyrics="あ" * 9000)

    def test_says_so_if_the_gpu_will_not_be_free(self) -> None:
        """ACE-Step が GPU のメモリーを持ったままのときは、待たせずに知らせる。止めれば、そのまま始められる。"""
        words = {"instrumental_url": str(self.audio), "lyrics": "[Chorus]\nあ"}
        self.in_the_way = "ACE-Step が起動しているので、作れません"
        self.assertEqual(router.health()["busy"], self.in_the_way)
        with self.assertRaisesRegex(HTTPException, "ACE-Step"):
            self.start(**words)
        self.assertEqual((self.ran, dict(tasks), router.songs()), ([], {}, {"songs": []}))
        self.in_the_way = ""
        self.start(**words)
        self.assertEqual((len(self.ran), router.health()["busy"]), (1, ""))

    def test_a_chorus_needs_a_place_in_the_lyrics(self) -> None:
        """サビの見出しが無ければ、何分も動かす前に知らせる。コーラスなしなら作れる。"""
        words = {"instrumental_url": str(self.audio), "lyrics": "[Verse 1]\nあ\n[Pre-Chorus]\nい"}
        with self.assertRaisesRegex(HTTPException, "サビの見出し"):
            self.start(**words)
        self.assertEqual((self.ran, router.songs()), ([], {"songs": []}))
        got = self.start(**words, chorus=False)
        tasks[got["task_id"]]["status"] = "completed"
        self.assertEqual(self.refused(song=got["song"]), 400)                           # あとから「コーラスを付けて作る」を押したとき
        self.start(instrumental_url=str(self.audio), lyrics="[サビ]\nあ")

    def where(self, lyrics: str = "[Verse 1]\n" + "あかさたなはまら\n" * 4, song=None, slot=None, full=False, who=1, ask=None):
        """POST /where と同じ。伴奏は 40 小節ずっと同じ曲で、主旋律は 13 小節目からの 4 フレーズ。who = 主旋律が、声 (0) か楽器 (1) か。"""
        def transcribe(audio, turn=None):
            with turn:
                lab = service.hear.lead_heard(audio)
                lab.parent.mkdir(parents=True, exist_ok=True)
                lab.write_text("\n".join(f"{a}\t{b}\t{p}\t{who}" for a, b, p in phrases(13, 4)), encoding="utf-8")
            return lab
        voice = mock.Mock(voice=mock.Mock(phonemes_for=phonemes_for))
        with mock.patch.object(lead_placement, "analyze_file", lambda path, other_half=False: song or flat_song(40)), mock.patch.object(svs, "svs_service", voice), \
                mock.patch.object(service, "gpu_slot", slot or (lambda *a, **k: nullcontext())), mock.patch.object(service.hear, "lead_of_audio", transcribe), \
                mock.patch.object(service, "make_room", side_effect=GpuBusy("GPU のメモリーが空きません") if full else None):
            return ask() if ask else router.where(router.WhereRequest(instrumental_url=str(self.audio), lyrics=lyrics))

    def test_where_the_lyrics_will_be_sung(self) -> None:
        got = self.where()
        self.assertEqual((got["tuned"], got["bpm"], got["duration"], got["notice"], [(s["label"], s["start"]) for s in got["sections"]]), (True, 120, 80.0, "", [("Verse 1", 26.0)]))

    def test_a_long_note_read_in_pieces_can_be_joined_from_the_screen(self) -> None:
        """のばした音が、同じ高さの短い音の続きに読まれている曲。聴いて確かめる所を示し、押すと 1 つの長い音になり、別の曲として作る。戻せる。"""
        words, asked = "[Verse 1]\nあ", {"instrumental_url": str(self.audio)}
        with self.assertRaisesRegex(HTTPException, "まだ主旋律を"):
            router.hold(router.HoldRequest(**asked, on=True))
        self.assertIsNone(self.where()["hold"])                                                  # 疑わしい所の無い曲では、何も出さない
        lab = service.hear.lead_heard(self.audio)
        pieces = [(16.0 + 2 * k + 0.25 * i, 60 + k % 5 if i < 5 else 70 + i) for k in range(20) for i in range(8)]
        lab.write_text("".join(f"{at}\t{at + 0.25}\t{p}\t1\n" for at, p in pieces), encoding="utf-8")
        for gap, seems in ((None, ""), (service.WHOLE - 0.1, "one"), ((service.WHOLE + service.TORN) / 2, ""), (service.TORN + 0.1, "many"), (OSError("読めない"), "")):
            service._torn.cache_clear()
            with mock.patch.object(service.hear, "torn", side_effect=[gap]):                      # 測った見込みを添える。測れなくても、選べる
                self.assertEqual(service.held_notes(self.audio)["seems"], seems)
        with mock.patch.object(service.hear, "lead_of_audio", lambda audio, turn=None: lab), mock.patch.object(service.hear, "torn", return_value=None):
            service._torn.cache_clear()
            first = service.held_notes(self.audio)
            plain = service.prepare(self.audio, words)
            self.assertEqual((first["on"], len(first["at"]), first["at"][0] % 2), (False, 5, 0.0))
            self.assertEqual(router.hold(router.HoldRequest(**asked, on=True)), {"on": True})
            self.assertEqual((service.held_notes(self.audio), len(lab.read_text(encoding="utf-8").splitlines())), ({"on": True, "at": [], "seems": ""}, 80))         # 5 つが 1 つに、残りの 3 つはそのまま
            joined = service.prepare(self.audio, words)
            self.assertNotEqual(joined, plain)
            router.hold(router.HoldRequest(**asked, on=False))
            self.assertEqual((service.held_notes(self.audio), service.prepare(self.audio, words)), (first, plain))

    def test_a_wide_melody_is_told_with_a_key_that_fits(self) -> None:
        self.assertIsNone(self.where()["key"])
        with mock.patch.object(service.song_key, "suggest", return_value={"steps": -6, "now": 0.2}) as asked:
            self.assertEqual(self.where()["key"], {"steps": -6, "now": 0.2})
        lead, spans = asked.call_args.args
        self.assertEqual((len(lead) > 10, spans), (True, [(26.0, 42.0)]))
        with mock.patch.object(service.song_key, "suggest", side_effect=AssertionError):       # 主旋律を読めないとき
            self.assertIsNone(self.where(full=True)["key"])

    def test_how_many_letters_fit_before_writing(self) -> None:
        got = self.where(ask=lambda: router.melody(router.MelodyRequest(instrumental_url=str(self.audio))))
        rows = [line for part in got["parts"] for line in part["lines"] if line["notes"]]
        self.assertEqual((got["bpm"], got["bars"], len(rows), got["audio_url"].startswith("/")), (120, 2, 4, True))
        with self.assertRaises(HTTPException) as seen:                                      # GPU がふさがっていて、主旋律を読めない
            self.where(full=True, ask=lambda: router.melody(router.MelodyRequest(instrumental_url=str(self.audio))))
        self.assertRegex(seen.exception.detail, "主旋律を読めませんでした")

    def test_says_so_if_the_audio_is_already_sung(self) -> None:
        got = self.where(who=0)
        self.assertIn("もう歌が入っている", got["notice"])
        self.assertEqual([s["start"] for s in got["sections"]], [26.0])                    # 声の旋律にも合わせて置く
        with self.assertRaises(HTTPException) as seen:                                      # 断るときも、いちばん大事な理由を添える
            self.where(who=0, song=replace(flat_song(40), strong=0.0))
        self.assertRegex(seen.exception.detail, "小節の頭が決まりません.*もう歌が入っている")

    def test_the_position_is_shown_even_if_the_gpu_is_busy(self) -> None:
        def busy(*a, **k):
            raise GpuBusy("ほかの作業が使っています")
        for got in (self.where(slot=busy), self.where(full=True)):              # ほかの作業の順番か、メモリーがいっぱい
            self.assertEqual((got["tuned"], len(got["sections"])), (False, 1))
        with mock.patch.object(service.hear, "lead_of_audio", side_effect=SystemExit("採譜できませんでした")), mock.patch.object(service, "gpu_slot"):
            self.assertIsNone(service.lead_of(self.audio))

    def test_says_why_the_lyrics_cannot_be_placed(self) -> None:
        for lyrics, song, why in (("[Verse 1]\n" + "あかさた\n" * 4, flat_song(2), "収まりません"), ("[Verse 1]\nあ", replace(flat_song(40), strong=0.0), "4 拍子")):
            with self.assertRaises(HTTPException) as seen:
                self.where(lyrics, song)
            self.assertEqual(seen.exception.status_code, 400)
            self.assertIn(why, seen.exception.detail)

    def test_the_instrumental_of_a_song_can_be_heard(self) -> None:
        name = service.prepare(self.audio, "[Verse 1]\nあ")
        kept = Path(router.instrumental(name).path)
        self.assertEqual((kept.read_bytes(), router._listen_url(kept)), (b"RIFF", f"/api/song-vocal/instrumental/{name}"))
        self.assertEqual(router._listen_url(service.settings.upload_dir / "a b" / "曲.mp3"), "/uploads/a b/曲.mp3")
        kept.unlink()
        for bad in (name, "sv_000000000000", "../x"):
            with self.assertRaises(HTTPException) as seen:
                router.instrumental(bad)
            self.assertEqual(seen.exception.status_code, 404)

    def test_health_and_songs(self) -> None:
        got = router.health()
        self.assertEqual((got["ready"], [v["number"] for v in got["versions"]], got["task_id"]), (True, sorted(make_song.VERSIONS), None))
        self.assertEqual(router.songs(), {"songs": []})


if __name__ == "__main__":
    unittest.main()
