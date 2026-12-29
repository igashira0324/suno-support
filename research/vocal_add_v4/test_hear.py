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


class TornTest(unittest.TestCase):
    def test_a_held_note_has_no_break_and_a_struck_one_has(self) -> None:
        """同じ採譜 (8 分の連打) でも、のばした音がキックのたびに引っ込んでいるだけなら途切れは無く、打ち直していれば途切れる。"""
        import numpy as np
        import soundfile
        step, sr = 15 / 64, 22050
        t = np.arange(int(20 * sr)) / sr
        tone = sum(np.sin(2 * np.pi * 440 * k * t) / k for k in (1, 2, 3)) * 0.2
        ducked = 1 - 0.75 * np.exp(-(t % (2 * step)) / 0.09)                    # 拍の頭で 12 dB 下がって戻る
        struck = np.minimum(1, (t % step) / 0.005) * np.exp(-(t % step) / 0.09)
        runs = [(69, [(k * step, (k + 1) * step) for k in range(80)])]
        with tempfile.TemporaryDirectory() as folder:
            gaps = []
            for shape in (ducked, struck):
                soundfile.write(Path(folder) / "a.wav", tone * shape, sr)
                gaps.append(hear.torn(Path(folder) / "a.wav", runs))
            self.assertLess(gaps[0], 1.0)
            self.assertGreater(gaps[1], 3.0)
            self.assertIsNone(hear.torn(Path(folder) / "a.wav", [(69, runs[0][1][:20])]))         # 少なければ、何も言わない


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


class KeptMap(unittest.TestCase):
    """曲の地図は、伴奏と採譜が前と同じときだけ使い回す。採譜を lead_fix.py で直したあとに、古い拍の地図で置かないように。"""

    def test_a_map_is_kept_only_for_the_same_audio_and_sheet(self) -> None:
        import map_check
        from lead_placement import Heard
        made = []
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(map_check, "map_of", lambda path, lead: made.append(path) or len(made)):
            audio, kept = Path(temp) / "a.wav", Path(temp) / "map.pkl"
            audio.write_bytes(b"RIFF one")
            sheet, moved = Heard([(0.0, 1.0, 60)]), Heard([(0.0, 1.0, 60)])
            moved.beats = ((0.5, 1),)
            maps = [map_check.cached_map(str(audio), kept, lead=x) for x in (sheet, sheet, moved, moved, Heard([(0.0, 1.0, 62)]))]
            self.assertEqual(maps, [1, 1, 2, 2, 3])
            self.assertEqual(map_check.cached_map(str(audio), kept), 3)                  # 採譜を渡さなければ、残してあるものを使う
            audio.write_bytes(b"RIFF two")
            self.assertEqual(map_check.cached_map(str(audio), kept), 4)


if __name__ == "__main__":
    unittest.main()
