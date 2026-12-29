"""Tests for song_desk_service.py and its routes (the numbers themselves are tested in research/vocal_add_v4/test_mix_desk.py).

Run: server/venv/Scripts/python.exe server/test_song_desk.py   (CPU only; writes to temp folders)
"""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
from fastapi import FastAPI  # noqa: E402

import song_desk_service as desks  # noqa: E402
from routers import song_vocal as router  # noqa: E402
from test_song_mix import MixCase  # noqa: E402

SR, LONG = 48000, 7.0
LINES = [desks.mix_engineer.Line(100, 1.0, 3.0, "一行め", "Verse 1", "verse"), desks.mix_engineer.Line(101, 3.5, 6.0, "二行め", "Verse 1", "verse")]


def ask(app: FastAPI, path: str, **query) -> SimpleNamespace:
    """サーバーを立てずに、GET を 1 回だけ頼む (FastAPI の TestClient には、入れていない httpx が要る)。"""
    got = SimpleNamespace(status=0, headers={}, body=b"")

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(part):
        if part["type"] == "http.response.start":
            got.status, got.headers = part["status"], {k.decode(): v.decode() for k, v in part["headers"]}
        else:
            got.body += part.get("body", b"")
    asyncio.run(app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http", "path": path, "raw_path": path.encode(),
                     "query_string": urlencode(query).encode(), "root_path": "", "headers": [], "client": ("test", 1), "server": ("test", 80)}, receive, send))
    return got


class Desk(MixCase):
    def setUp(self) -> None:
        super().setUp()
        self.mixed()
        self.folder = self.work / "song_v6_pro_ai" / "desk"
        self.tracks = {k: (np.random.default_rng(i).standard_normal((2, int(LONG * SR))) * 0.1).astype(np.float32) for i, k in enumerate(("lead", "piano"))}
        self.made = desks.mix_desk.write(self.folder, self.tracks, LINES, {"voice": 1}, {"100": [{"number": 1, "name": "a", "used": True}, {"number": 2, "name": "b", "used": False}]}, {})
        self.app = FastAPI()
        self.app.include_router(router.router)

    def get(self, path: str = "", **more) -> SimpleNamespace:
        return ask(self.app, f"/api/song-vocal/desk{path}", **{"song": self.name, "version": 6, "chorus": True, "singer": "pro", **more})

    def test_opens(self) -> None:
        moves = {"tracks": {"lead": {"gain": 1.0}}, "blocks": {}, "takes": {}}
        (self.folder.parent / "mix.json").write_text(json.dumps({"moves": moves}), encoding="utf-8")
        got = json.loads(self.get().body)
        self.assertEqual((got["moves"], got["stamp"], [t["key"] for t in got["tracks"]]), (moves, self.made["stamp"], ["lead", "piano"]))
        self.assertNotIn("file", got["tracks"][0])
        self.assertNotIn("made", got)
        self.assertEqual([b["id"] for b in got["blocks"]], ["100", "101"])

    def test_sound_comes_in_pieces(self) -> None:
        got = [self.get("/sound", stamp=self.made["stamp"], at=k) for k in range(4)]
        self.assertEqual({(r.status, r.headers["content-type"], r.headers["cache-control"]) for r in got}, {(200, "application/octet-stream", "no-store")})
        whole = np.concatenate([np.frombuffer(r.body, "<i2").reshape(2, 2, -1) for r in got], 2) * self.made["scale"] / 32768
        np.testing.assert_allclose(whole, np.stack(list(self.tracks.values())), atol=2e-4)
        self.assertEqual(len(self.get("/power", stamp=self.made["stamp"]).body), int(LONG * 10) * 3 * 4)

    def test_another_take_of_one_line(self) -> None:
        """行の前後の、移るあいだまでを、いまの歌の同じ所に合わせて作る。"""
        seen = {}

        def sound(task, name, start, end, mixed, tempo, chorus, like):
            seen.update(name=name, start=start, end=end, tempo=tempo, chorus=chorus)
            return like * 0.5
        plan = desks.make_song.OLD / "work" / f"cs_{self.name}" / "plan.json"
        plan.write_text(json.dumps({"tempo": 120}), encoding="utf-8")
        with mock.patch.object(desks.mix_takes, "line_sound", sound):
            got = self.get("/take", stamp=self.made["stamp"], line="101", take="b")
            self.assertEqual(got.status, 409)                                             # その行の候補には無い
            got = self.get("/take", stamp=self.made["stamp"], line="100", take="b")
        edge = self.made["edges"][0][1]
        self.assertEqual((got.status, seen["name"], seen["start"], round(seen["end"], 3), seen["tempo"], seen["chorus"]), (200, "b", 0.0, edge, 120, False))
        data = np.frombuffer(got.body, "<i2").reshape(2, -1) * self.made["scale"] / 32768
        np.testing.assert_allclose(data, self.tracks["lead"][:, :data.shape[1]] * 0.5, atol=2e-4)

    def test_refuses(self) -> None:
        self.assertEqual(self.get(song="sv_000000000000").status, 404)
        self.assertEqual(self.get(version=99).status, 400)
        self.assertEqual(self.get(singer="../x").status, 400)
        self.assertEqual(self.get(singer="").status, 409)                            # その版の AI ミックスは無い
        self.assertEqual(self.get("/sound", stamp="1", at=0).status, 409)            # 開いているあいだに、新しくなった
        self.assertEqual(self.get("/sound", stamp=self.made["stamp"], at=-1).status, 422)
        next(self.folder.glob("lead.*.flac")).unlink()
        desks._read.clear()
        self.assertIn("まだありません", json.loads(self.get().body)["detail"])

    def test_the_card_knows(self) -> None:
        self.assertTrue(router.songs()["songs"][0]["versions"][0]["mix"]["desk"])
        (self.folder / "desk.json").unlink()
        self.assertFalse(router.songs()["songs"][0]["versions"][0]["mix"]["desk"])


if __name__ == "__main__":
    unittest.main()
