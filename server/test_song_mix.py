"""Tests for song_mix_service.py and its route (the mixing itself is tested in research/vocal_add_v4/test_mix_engineer.py).

Run: server/venv/Scripts/python.exe server/test_song_mix.py   (CPU only; writes to temp folders)
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import BackgroundTasks, HTTPException  # noqa: E402

import song_mix_service as mixing  # noqa: E402
import song_vocal_service as service  # noqa: E402
from core.state import tasks  # noqa: E402
from routers import song_vocal as router  # noqa: E402
from test_song_vocal import Case, make_song  # noqa: E402


MOVES = {"tracks": {"lead": {"gain": -2.0}}, "blocks": {"alto": {"203": 1.5}}, "takes": {}}


class MixCase(Case):
    def setUp(self) -> None:
        super().setUp()
        self.name = service.prepare(self.audio, "[Verse 1]\nあ")
        self.make(self.name, 6, singer="pro")
        self.work = make_song.HERE / "work" / self.name
        self.base = self.work / "song_v6_pro"
        (self.base / "mix.json").write_text("{}", encoding="utf-8")
        (self.base / "render.wav").write_bytes(b"x")
        (self.work / "_stems").mkdir()
        (self.work / "_stems" / "piano.wav").write_bytes(b"x")

    def mixed(self, moves=None, tracks=False) -> None:
        """混ぜ直したものがあることにする。"""
        folder = self.work / "song_v6_pro_ai"
        folder.mkdir(exist_ok=True)
        for name, what in (("memo.json", {"says": [{"what": "歌の大きさ", "did": "下げた", "why": "前に出ていた"}], "lines": []}), ("check.json", {"ok": True, "checks": []}), ("mix.json", {"moves": moves or {}})):
            (folder / name).write_text(json.dumps(what), encoding="utf-8")
        files = mixing.mix_engineer.files_of(self.name, "song_v6_pro")
        for key in ("mix", "vocals", "wav"):
            files[key].write_bytes(b"x")
        if tracks:
            files["tracks"].mkdir()


class Results(MixCase):
    def test_sits_beside_the_song_it_was_made_from(self) -> None:
        self.assertIsNone(router.songs()["songs"][0]["versions"][0]["mix"])
        self.mixed({"tracks": {"lead": {"gain": 1.0}}, "blocks": {}, "takes": {}})
        only, = router.songs()["songs"][0]["versions"]                       # AI ミックスは、別の版としては並ばない
        self.assertTrue(only["mix"]["audio_url"].endswith("_v6_pro_ai.mp3"))
        self.assertTrue(only["audio_url"].endswith("_v6_pro.mp3"))
        self.assertEqual((only["mix"]["moves"]["tracks"], only["mix"]["desk"]), ({"lead": {"gain": 1.0}}, False))
        self.assertEqual((only["mix"]["says"][0]["what"], only["mix"]["tracks"], only["mix"]["old"]), ("歌の大きさ", None, False))

    def test_says_so_if_the_song_was_made_again(self) -> None:
        self.mixed(tracks=True)
        later = time.time() + 60
        os.utime(self.base / "render.wav", (later, later))
        found = mixing.result_of(self.name, 6, True, "pro")
        self.assertTrue(found["old"])
        self.assertTrue(found["tracks"].endswith("_v6_pro_ai_tracks"))

    def test_a_new_backing_has_none(self) -> None:
        """新しい伴奏の版は、できたときから同じ手順で仕上げてある。"""
        self.mixed()
        self.assertIsNone(mixing.result_of(self.name, 6, True, "pro", "rock"))


class Running(MixCase):
    def run_with(self, code: str, found=None) -> dict:
        tasks["t"] = {"status": "processing", "progress": 0, "stage": "準備中"}
        with mock.patch.object(mixing, "command", return_value=[sys.executable, "-X", "utf8", "-c", code]), mock.patch.object(mixing, "result_of", return_value=found), \
                mock.patch.object(make_song, "ROOT", self.work), mock.patch.object(mixing.logger, "exception"):
            mixing.run("t", self.name, 6, True, "pro", MOVES, False)
        return tasks["t"]

    def test_the_command(self) -> None:
        got = mixing.command(self.name, 6, True, "pro", Path("moves.json"), True)
        self.assertEqual(got[-6:], [self.name, "--of", "song_v6_pro", "--moves", "moves.json", "--tracks"])
        self.assertEqual(mixing.command(self.name, 6, False, "", Path("moves.json"), False)[-5:], [self.name, "--of", "song_v6_solo", "--moves", "moves.json"])

    def test_what_was_moved_reaches_the_program(self) -> None:
        """初めての AI ミックスでは、置き場所のフォルダも、まだ無い。"""
        self.run_with("print('ok')", {"audio_url": ""})
        self.assertEqual(json.loads((self.work / "song_v6_pro_ai" / "moves.json").read_text(encoding="utf-8")), MOVES)

    def test_progress_and_result(self) -> None:
        got = self.run_with("print('    1.2 秒   14 %  歌の音作りをしています'); print('    3.0 秒         音作り: {}')", {"audio_url": "/outputs/x.mp3"})
        self.assertEqual((got["status"], got["progress"], got["result"]["audio_url"]), ("completed", 100, "/outputs/x.mp3"))
        seen = []
        with mock.patch.object(mixing, "finish", side_effect=lambda task, status, **more: seen.append((status, tasks[task]["progress"], tasks[task]["stage"]))):
            self.run_with("print('    1.2 秒   14 %  歌の音作りをしています'); print('    3.0 秒         音作り: {}')", {"audio_url": ""})
        self.assertEqual(seen, [("completed", 14, "歌の音作りをしています")])           # 細かい記録は、画面に出さない

    def test_failure_is_shown_as_it_is(self) -> None:
        got = self.run_with("print('読み込みました'); raise SystemExit('できあがった歌がありません')")
        self.assertEqual((got["status"], got["error"]), ("failed", "できあがった歌がありません"))

    def test_cancel_stops_the_program(self) -> None:
        threading.Timer(1.5, lambda: tasks["t"].update(status="cancelled")).start()
        began = time.time()
        got = self.run_with("import time; print('    0.1 秒    2 %  並べています', flush=True); time.sleep(60)")
        self.assertLess(time.time() - began, 20)
        self.assertEqual((got["status"], got["stage"]), ("cancelled", "止めました"))


class Route(MixCase):
    def ask(self, **more):
        return router.mix(router.MixRequest(**{"song": self.name, "version": 6, "singer": "pro", **more}), BackgroundTasks())

    def refused(self, status: int, **more) -> str:
        with self.assertRaises(HTTPException) as found:
            self.ask(**more)
        self.assertEqual(found.exception.status_code, status)
        return found.exception.detail

    def test_starts_and_only_one_at_a_time(self) -> None:
        got = self.ask(moves=MOVES, tracks=True)
        self.assertEqual((tasks[got["task_id"]]["song"], tasks[got["task_id"]]["mixing"]), (self.name, True))
        self.assertIn("別の歌付与", self.refused(409))

    def test_refuses_what_cannot_work(self) -> None:
        self.refused(400, moves={"tracks": {"trumpet": {"gain": 1}}})
        self.refused(400, moves={"tracks": {"lead": {"gain": 7}}})
        self.refused(400, moves={"blocks": {"lead": {"100": float("nan")}}})
        self.refused(400, version=99)
        self.refused(400, singer="../x")
        self.refused(404, song="sv_000000000000")
        self.assertIn("まだできていません", self.refused(409, singer="husky"))
        (self.work / "_stems" / "piano.wav").unlink()
        self.assertIn("楽器ごと", self.refused(409))
        self.assertFalse([t for t in tasks.values() if t.get("status") == "processing"])


if __name__ == "__main__":
    unittest.main()
