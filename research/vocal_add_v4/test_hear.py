"""hear.py の、伴奏の中身ごとに残して使い回す所のテスト。モデルは使わない。

    server/venv/Scripts/python.exe research/vocal_add_v4/test_hear.py
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "vocal_add_v3"), str(Path(__file__).resolve().parents[2] / "server")]

import hear  # noqa: E402


class Kept(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        patcher = mock.patch.object(hear, "HERE", self.base)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.audio, self.again = self.base / "a.wav", self.base / "別の名前.wav"
        for path in (self.audio, self.again):
            path.write_bytes(b"RIFF same")
        self.runs, self.turns = [], []

    @contextmanager
    def turn(self):
        self.turns.append("in")
        yield
        self.turns.append("out")

    def tool(self, ok: bool = True):
        def run(command, **kw):
            self.runs.append(command)
            into = Path(command[command.index("--output") + 1])
            into.mkdir(parents=True)
            (into / ("score.abc" if not ok else hear.LEAD)).write_text("0.0\t0.5\t67\n", encoding="utf-8")
            return SimpleNamespace(stdout="", stderr="メモリが足りません")
        return mock.patch.object(hear.subprocess, "run", run)

    def test_the_same_audio_is_heard_once(self) -> None:
        with self.tool():
            first = hear.lead_of_audio(self.audio, self.turn())
            self.assertEqual(hear.lead_of_audio(self.again, self.turn()), first)
        self.assertEqual((len(self.runs), self.turns, first), (1, ["in", "out"], hear.lead_heard(self.again)))
        self.assertEqual([p.name for p in first.parent.parent.iterdir()], ["sheetsage"])       # 途中の置き場所は残らない

    def test_a_failure_says_why_and_can_be_tried_again(self) -> None:
        with self.tool(ok=False), self.assertRaisesRegex(SystemExit, "メモリが足りません"):
            hear.lead_of_audio(self.audio, self.turn())
        with self.tool():
            self.assertTrue(hear.lead_of_audio(self.audio, self.turn()).exists())

    def test_another_song_with_the_same_instrumental_borrows_it(self) -> None:
        with self.tool(), mock.patch.object(hear, "instrumental_of", lambda task: self.audio if task == "one" else self.again):
            hear.lead_of_audio(self.audio, self.turn())
            hear.transcribe("two")
        self.assertEqual(len(self.runs), 1)
        borrowed = hear.lead_folder("two") / "sheetsage" / hear.LEAD
        self.assertTrue(borrowed.samefile(hear.lead_heard(self.audio)))                       # 場所を取らない (ハードリンク)
        borrowed.unlink()
        self.assertTrue(hear.lead_heard(self.audio).exists())                                 # 片方を消しても残る

    def test_a_file_swapped_under_the_same_name_is_heard_again(self) -> None:
        """歌入りの音源だと分かって、同じ名前のまま、歌の無いものに差し替えたとき。"""
        split = lambda audio, out: [(out.mkdir(parents=True, exist_ok=True), (out / f"{s}.wav").write_bytes(audio.read_bytes())) for s in hear.STEMS]  # noqa: E731
        stems = self.base / "work" / "one" / "_stems"
        with self.tool(), mock.patch.object(hear, "instrumental_of", lambda task: self.audio), mock.patch.object(hear, "separate", split), mock.patch("gpu_turn.Lease", self.turn):
            for heard in (1, 1, 2, 2):
                if heard == 2:
                    self.audio.write_bytes(b"RIFF other")
                hear.split("one")
                hear.transcribe("one")
                self.assertEqual((len(self.runs), (stems / "bass.wav").read_bytes()), (heard, self.audio.read_bytes()))
                (stems / "lead.wav").write_bytes(b"made from the stems")
            self.assertFalse(hear.replaced(stems, self.audio))
            self.assertTrue(hear.heard("one", "split") and hear.heard("one", "read"))         # 借りるだけなので、GPU の順番は要らない
            self.audio.write_bytes(b"RIFF third")
            self.assertFalse(hear.heard("one", "split") or hear.heard("one", "read"))
            self.audio.write_bytes(b"RIFF other")
            (stems / hear.FROM).unlink()                                                       # 印のない、前に作ったものは、そのまま使う
            self.assertFalse(hear.replaced(stems, self.again))
            hear.split("one")
        self.assertEqual((stems / "lead.wav").read_bytes(), b"made from the stems")


if __name__ == "__main__":
    unittest.main()
