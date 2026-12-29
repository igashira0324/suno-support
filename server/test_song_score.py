"""Tests for song_score_service.py and its route (reading and writing the OpenUtau project is tested in research/vocal_add_v4/test_utau_link.py).

Run: server/venv/Scripts/python.exe server/test_song_score.py   (CPU only; writes to temp folders; OpenUtau is never started)
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import HTTPException  # noqa: E402

import song_score_service as scores  # noqa: E402
import song_vocal_service as service  # noqa: E402
from routers import song_vocal as router  # noqa: E402
from test_song_vocal import Case, make_song  # noqa: E402

link = scores.utau_link


class ScoreCase(Case):
    def setUp(self) -> None:
        super().setUp()
        self.name = service.prepare(self.audio, "[Verse 1]\nあ")
        self.make(self.name, 6, singer="pro")
        for target, name, value in ((link, "HERE", make_song.HERE), (link, "V3", make_song.OLD / "work"), (scores, "_seen", {}), (scores, "ready", lambda: True)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def found(self, **state):
        """utau_link が、この様子だと答えることにする。"""
        return mock.patch.object(link, "state", return_value={"path": "x.ustx", "changed": 0, "used": True, "problem": "", **state} if state is not None else None)


class State(ScoreCase):
    def ask(self, done=(), **more):
        with mock.patch.object(make_song, "finished", return_value=set(done)):
            return scores.state_of(self.name, 6, True, "pro", **more)

    def test_none_until_it_is_opened(self) -> None:
        self.assertIsNone(self.ask())
        self.assertIsNone(router.songs()["songs"][0]["versions"][0]["score"])

    def test_sung_only_if_the_song_was_made_from_it(self) -> None:
        with self.found(changed=3, used=False):
            self.assertEqual(self.ask(["mix_song_v6_pro"])["sung"], False)                  # 直しただけで、使うと決めていない
        scores._seen.clear()
        with self.found(changed=3):
            self.assertEqual(self.ask()["sung"], False)                                     # 決めたが、歌い直しの途中
            self.assertEqual(self.ask(["mix_song_v6"])["sung"], False)                      # ほかの歌声の版だけが、できている
            self.assertEqual(self.ask(["mix_song_v6_pro"]), {"path": "x.ustx", "changed": 3, "used": True, "problem": "", "sung": True})

    def test_not_for_a_new_backing_or_without_openutau(self) -> None:
        with self.found(changed=1):
            self.assertIsNone(self.ask(band="rock"))
            with mock.patch.object(scores, "ready", return_value=False):
                self.assertIsNone(self.ask())

    def test_the_backing_is_gone(self) -> None:
        """伴奏のファイルを消した曲があっても、曲の一覧は出る。"""
        path = link.project_file(self.name, "flow")
        path.parent.mkdir(parents=True)
        path.write_text("x", encoding="utf-8")
        with mock.patch.object(make_song, "seals", side_effect=make_song.Failed("伴奏が見つかりません")):
            self.assertIsNone(scores.state_of(self.name, 6, True, "pro"))

    def test_one_unreadable_record_does_not_stop_the_list(self) -> None:
        path = link.project_file(self.name, "flow")
        path.parent.mkdir(parents=True)
        path.write_text("x", encoding="utf-8")
        with mock.patch.object(link, "state", side_effect=KeyError("source")), self.assertLogs("SunoArchitect.SongScore", "ERROR"):
            self.assertIsNone(scores.state_of(self.name, 6, True, "pro"))

    def test_reads_again_only_when_a_file_changed(self) -> None:
        path = link.project_file(self.name, "flow")
        with self.found(changed=1) as state:
            self.ask(), self.ask()
            self.assertEqual(state.call_count, 1)
            path.parent.mkdir(parents=True)
            path.write_text("x", encoding="utf-8")
            self.ask()
            self.assertEqual(state.call_count, 2)


class Route(ScoreCase):
    def ask(self, do: str, **more):
        return router.score(router.ScoreRequest(**{"song": self.name, "version": 6, "do": do, **more}))

    def refused(self, status: int, do: str, **more) -> str:
        with self.assertRaises(HTTPException) as found:
            self.ask(do, **more)
        self.assertEqual(found.exception.status_code, status)
        return found.exception.detail

    def test_open(self) -> None:
        with mock.patch.object(link, "export", return_value=Path("a.ustx")) as export, mock.patch.object(link, "show") as show:
            self.assertEqual(self.ask("open"), {"path": "a.ustx"})
            export.assert_called_once_with(self.name, "flow")
            show.assert_called_once_with(Path("a.ustx"))
            show.side_effect = link.Broken("OpenUtau がもう開いています")
            self.assertIn("もう開いています", self.refused(409, "open"))
        self.assertIn("まだできていません", self.refused(409, "open"))                      # 楽譜の無い曲

    def test_use_and_first(self) -> None:
        with mock.patch.object(link, "use") as use, mock.patch.object(link, "reset") as reset:
            self.ask("use", version=4)
            use.assert_called_once_with(self.name, "loose")
            reset.assert_not_called()
            self.ask("first")
            reset.assert_called_once_with(self.name, "flow")
            service.new_task("t", self.name, 6, True, "pro")                                # 作っている途中の楽譜は、替えない
            self.assertIn("途中", self.refused(409, "use"))
            self.assertIn("途中", self.refused(409, "first"))

    def test_refuses_what_is_not_there(self) -> None:
        self.refused(404, "open", song="sv_000000000000")
        self.refused(400, "open", version=99)


if __name__ == "__main__":
    unittest.main()
