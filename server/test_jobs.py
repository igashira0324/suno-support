"""Tests for core/jobs.py, core/utils.py, core/cors.py and the Vocal Studio transcription cache.

Run: server/venv/Scripts/python.exe server/test_jobs.py   (CPU only; writes to temp folders)
"""

from __future__ import annotations

import asyncio
import io
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import core.jobs as jobs  # noqa: E402
import core.utils as utils  # noqa: E402
from core.state import tasks  # noqa: E402


def wait_until(ready, seconds: float = 5.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ready():
            return True
        time.sleep(0.01)
    return False


class GpuSlotTest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.object(jobs, "POLL_SECONDS", 0.02)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.slot = jobs.GpuSlot()
        for name in ("a", "b"):
            tasks[name] = {"status": "processing", "stage": "before"}
            self.addCleanup(tasks.pop, name, None)

    def hold(self) -> tuple[threading.Event, threading.Thread]:
        inside, leave = threading.Event(), threading.Event()

        def run():
            with self.slot("a"):
                inside.set()
                leave.wait(5)
        thread = threading.Thread(target=run)
        thread.start()
        self.assertTrue(inside.wait(2))
        self.addCleanup(leave.set)
        return leave, thread

    def test_second_job_waits_and_says_so(self) -> None:
        leave, first = self.hold()
        got = threading.Event()
        second = threading.Thread(target=lambda: self.slot("b").__enter__() or got.set())
        second.start()
        self.assertTrue(wait_until(lambda: tasks["b"]["stage"] == jobs.WAITING))
        self.assertEqual(self.slot.holder, "a")
        self.assertFalse(got.is_set())
        leave.set()
        self.assertTrue(got.wait(2))
        self.assertEqual(tasks["b"]["stage"], "before")
        first.join()

    def test_says_when_the_step_is_over(self) -> None:
        over = []
        self.slot.released = lambda name: over.append((name, self.slot.holder))
        with self.slot("a"):
            with self.slot("a", purpose="inner step"):
                pass
            self.assertEqual(over, [], "the job still has the GPU")
        self.assertEqual(over, [("a", None)])

    def test_cancel_while_waiting(self) -> None:
        self.hold()
        seen = []

        def run():
            try:
                with self.slot("b"):
                    seen.append("ran")
            except InterruptedError:
                seen.append("cancelled")
        thread = threading.Thread(target=run)
        thread.start()
        self.assertTrue(wait_until(lambda: tasks["b"]["stage"] == jobs.WAITING))
        tasks["b"]["status"] = "cancelled"
        thread.join(2)
        self.assertEqual(seen, ["cancelled"])

    def test_no_wait_is_refused_and_leaves_the_slot_alone(self) -> None:
        self.hold()
        with self.assertRaises(jobs.GpuBusy):
            with self.slot(wait=False):
                pass
        self.assertEqual(self.slot.holder, "a")

    def test_same_thread_may_ask_again(self) -> None:
        with self.slot("a"):
            with self.slot("a"):
                self.assertEqual(self.slot.holder, "a")
            self.assertEqual(self.slot.holder, "a")
        self.assertIsNone(self.slot.holder)

    def test_waits_for_acestep_and_respects_the_lease(self) -> None:
        answers = [True, True, False]
        self.slot.other_gpu_work = lambda: answers.pop(0) if answers else False
        with self.slot("a"):
            self.assertEqual(answers, [])
        self.slot.claim = lambda purpose: f"{purpose}: another project has it"
        with self.assertRaisesRegex(jobs.GpuBusy, "another project"):
            with self.slot("a"):
                self.fail("must not run")
        self.assertIsNone(self.slot.holder)
        with self.slot._lock:      # released
            pass

    def test_run_on_gpu_reports_a_refusal(self) -> None:
        with mock.patch.object(jobs, "gpu_slot", self.slot):
            self.slot.claim = lambda purpose: "busy elsewhere"
            jobs.run_on_gpu("a", lambda: self.fail("must not run"))
            self.assertEqual((tasks["a"]["status"], tasks["a"]["error"]), ("failed", "busy elsewhere"))

    def test_run_on_gpu_never_leaves_a_job_running(self) -> None:
        def claim(purpose: str) -> None:
            raise PermissionError("the lease file is open elsewhere")
        with mock.patch.object(jobs, "gpu_slot", self.slot), mock.patch.object(jobs.logger, "exception"):
            self.slot.claim = claim
            jobs.run_on_gpu("a", lambda: self.fail("must not run"))
        self.assertEqual(tasks["a"]["status"], "failed")
        self.assertIsNone(self.slot.holder)

    def test_finish_does_not_hide_a_cancel(self) -> None:
        jobs.finish("a", "completed", result=1)
        self.assertEqual(tasks["a"]["status"], "completed")
        tasks["b"]["status"] = "cancelled"
        jobs.finish("b", "completed", result=1)
        self.assertEqual(tasks["b"]["status"], "cancelled")
        self.assertNotIn("result", tasks["b"])


class FinishedJobsTest(unittest.TestCase):
    def test_saved_once_updated_when_changed_and_found_after_a_restart(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            store = jobs.FinishedJobs(Path(d) / "jobs", keep=2)
            with mock.patch.dict(tasks, {"t1": {"status": "completed", "result": {"歌": 1}}, "t2": {"status": "processing"}}, clear=True):
                self.assertEqual(store.save_new(), 1)
                self.assertEqual(store.save_new(), 0)
                tasks["t1"]["result"] = {"歌": 2}
                self.assertEqual(store.save_new(), 1)
            again = jobs.FinishedJobs(Path(d) / "jobs")
            self.assertEqual(again.load("t1")["result"], {"歌": 2})
            self.assertIsNone(again.load("t2"))
            self.assertIsNone(again.load("../t1"))
            with mock.patch.dict(tasks, {}, clear=True), mock.patch.object(jobs, "finished_jobs", again):
                self.assertEqual(jobs.find_job("t1")["status"], "completed")
                self.assertIsNone(jobs.find_job("nothing"))
            with mock.patch.dict(tasks, {f"n{i}": {"status": "failed"} for i in range(3)}, clear=True):
                store.save_new()
            self.assertEqual(len(list((Path(d) / "jobs").glob("*.json"))), 2)


class UploadTest(unittest.TestCase):
    def test_same_content_is_stored_once(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            a = utils.store_upload(io.BytesIO(b"song"), Path(d), ".wav")
            b = utils.store_upload(io.BytesIO(b"song"), Path(d), ".wav")
            c = utils.store_upload(io.BytesIO(b"other"), Path(d), ".wav", prefix="ref_")
            self.assertEqual(a, b)
            self.assertEqual(a.read_bytes(), b"song")
            self.assertTrue(c.name.startswith("ref_"))
            self.assertEqual(len(list(Path(d).iterdir())), 2)      # no .part left

    def test_extension(self) -> None:
        self.assertEqual(utils.audio_extension("曲.FLAC", None), ".flac")
        self.assertEqual(utils.audio_extension(None, "audio/x-wav"), ".wav")
        self.assertEqual(utils.audio_extension("a.b/../c", ""), ".mp3")


class FileTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name).resolve()

    def test_addresses_of_our_own_files(self) -> None:
        song = self.folder / "曲 1.wav"
        song.write_bytes(b"x")
        with mock.patch.object(utils.settings, "output_dir", self.folder):
            for address in ("/outputs/曲 1.wav", "/outputs/%E6%9B%B2%201.wav?v=17", "http://localhost:8100/outputs/%E6%9B%B2%201.wav?v=17",
                            "http://127.0.0.1:8100/outputs/曲 1.wav", str(song)):
                self.assertEqual(utils.own_file(address), song, address)
            for address in ("https://example.com/outputs/a.wav", "http://localhost:3300/outputs/a.wav", "ytsearch:x", str(self.folder / "none.wav")):
                self.assertIsNone(utils.own_file(address), address)

    def test_a_file_that_is_being_played_can_be_made_again(self) -> None:
        old, new = self.folder / "mix.wav", self.folder / "new.wav"
        old.write_bytes(b"old mix")
        new.write_bytes(b"new")
        with open(old, "rb"):                                                      # as the browser's download does
            utils.put_in_place(new, old)
        self.assertEqual((old.read_bytes(), new.exists()), (b"new", False))
        new.write_bytes(b"newer")
        utils.put_in_place(new, old)
        self.assertEqual((old.read_bytes(), new.exists()), (b"newer", False))


class DownloadTest(unittest.TestCase):
    def test_only_web_addresses_reach_yt_dlp(self) -> None:
        with tempfile.TemporaryDirectory() as d, mock.patch.object(utils.subprocess, "run") as run:
            for bad in ("--config-locations=C:/x.txt", "-U", "file:///C:/x", "", "C:/x.mp3", "https://"):
                with self.assertRaises(ValueError, msg=bad):
                    asyncio.run(utils.download_audio_from_url(bad, Path(d)))
            run.assert_not_called()

            def fake(cmd, **kwargs):
                self.assertEqual(cmd[-2:], ["--", "https://example.com/watch?v=1"])
                out = Path(cmd[cmd.index("-o") + 1].replace("%(ext)s", "mp3"))
                out.write_bytes(b"x")
            run.side_effect = fake
            path = asyncio.run(utils.download_audio_from_url(" https://example.com/watch?v=1 ", Path(d)))
            self.assertEqual((path.parent, path.read_bytes()), (Path(d), b"x"))
            self.assertEqual(list(Path(d).glob("ytdlp_temp_*")), [])

    def test_the_reason_is_shown_and_nothing_is_left(self) -> None:
        with tempfile.TemporaryDirectory() as d, mock.patch.object(utils.subprocess, "run") as run:
            run.side_effect = utils.subprocess.CalledProcessError(1, ["x"], stderr="noise\nERROR: Video unavailable\n")
            with self.assertRaisesRegex(ValueError, "Video unavailable"):
                asyncio.run(utils.download_audio_from_url("https://example.com/v", Path(d)))
            self.assertEqual(list(Path(d).iterdir()), [])


class OriginTest(unittest.TestCase):
    """A page on another site may not start anything here (a plain form post is not stopped by CORS)."""

    def ask(self, method: str, origin: str | None) -> int:
        from fastapi import FastAPI
        from core.cors import setup_cors
        app = FastAPI()
        app.add_api_route("/x", lambda: {"ok": True}, methods=["GET", "POST"])
        setup_cors(app)
        status = []

        async def call():
            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                if message["type"] == "http.response.start":
                    status.append(message["status"])
            headers = [(b"host", b"localhost:8100")] + ([(b"origin", origin.encode())] if origin else [])
            await app({"type": "http", "method": method, "path": "/x", "raw_path": b"/x", "query_string": b"", "root_path": "",
                       "scheme": "http", "headers": headers, "server": ("localhost", 8100), "client": ("127.0.0.1", 1),
                       "http_version": "1.1", "asgi": {"version": "3.0"}}, receive, send)
        asyncio.run(call())
        return status[0]

    def test_origins(self) -> None:
        self.assertEqual(self.ask("POST", "http://localhost:3300"), 200)
        self.assertEqual(self.ask("POST", "http://127.0.0.1:3300"), 200)
        self.assertEqual(self.ask("POST", "http://localhost:8100"), 200)           # "Try it out" on /docs
        self.assertEqual(self.ask("POST", "http://localhost:9999"), 403)
        self.assertEqual(self.ask("POST", None), 200)
        self.assertEqual(self.ask("POST", "https://evil.example"), 403)
        self.assertEqual(self.ask("POST", "null"), 403)
        self.assertEqual(self.ask("GET", "https://evil.example"), 200)


class TranscriptionCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        import svs_service
        self.m = svs_service
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.service = svs_service.SVSService(self.dir.name, self.dir.name)
        self.song = Path(self.dir.name) / "song.wav"
        self.song.write_bytes(b"RIFF....")
        self.calls: list = []

    def transcribe(self, fail: bool = False, lab: bool = True):
        def run(audio, out_dir, **kwargs):
            self.calls.append(kwargs)
            out_dir.mkdir(parents=True)
            if lab:
                (out_dir / "beat.lab").write_text("0 1")
            if fail:
                raise RuntimeError("score.abc が生成されませんでした")
        return mock.patch.object(self.m.yue2_service, "transcribe_instrumental", side_effect=run)

    def test_once_per_song_and_again_when_the_limit_changes(self) -> None:
        with self.transcribe(), mock.patch.object(self.m.librosa, "get_duration", return_value=400.0):
            with mock.patch.object(self.m.settings, "yue2_sheetsage_max_seconds", 300.0):
                first = self.service._transcription_dir(self.song, "job")
                self.assertEqual(self.service._transcription_dir(self.song, "job"), first)
            with mock.patch.object(self.m.settings, "yue2_sheetsage_max_seconds", 500.0):
                self.assertNotEqual(self.service._transcription_dir(self.song, "job"), first)
        self.assertEqual([c["task_id"] for c in self.calls], ["job", "job"])      # so that cancelling reaches it

    def test_beats_and_melody_are_enough(self) -> None:
        with self.transcribe(fail=True), mock.patch.object(self.m.librosa, "get_duration", return_value=100.0):
            self.assertTrue((self.service._transcription_dir(self.song) / "beat.lab").exists())
        with self.transcribe(fail=True, lab=False), mock.patch.object(self.m.librosa, "get_duration", return_value=100.0):
            self.song.write_bytes(b"RIFF another")
            with self.assertRaises(RuntimeError):
                self.service._transcription_dir(self.song)


class LyricTagTest(unittest.TestCase):
    def test_a_sung_line_in_brackets_is_kept(self) -> None:
        from svs_lyrics import split_lines
        self.assertEqual(split_lines("[Verse 1]\n(愛してる) ずっと (愛してる)\n（間奏）\n歌う"),
                         ["(愛してる) ずっと (愛してる)", "歌う"])

    def test_tags_with_a_remark(self) -> None:
        from lyrics_ja import SECTION_TAG, lyric_sections, section_label
        from svs_lyrics import split_lines
        for line, label in (("[Chorus (x2)]", "Chorus"), ("[Verse 1 (Soft)]", "Verse 1"), ("[Verse 1][female vocal]", "Verse 1"),
                            ("[Chorus] (x2)", "Chorus"), ("【サビ】（転調）[choir]", "サビ"),
                            ("【Aメロ（静かに）】", "Aメロ"), (" ［サビ］ ", "サビ"), ("(間奏)", "間奏"), ("[(x2)]", "(x2)"), ("[]", "")):
            tag = SECTION_TAG.match(line)
            self.assertIsNotNone(tag, line)
            self.assertEqual(section_label(tag["name"]), label)
        for line in ("(愛してる) ずっと (愛してる)", "[a] ずっと [b]", "[Verse 1] 歌う", "歌う [x2]", "[Verse 1", "(ラララ"):
            self.assertIsNone(SECTION_TAG.match(line), line)
        self.assertEqual(split_lines("[サビ（転調）]\n歌う"), ["歌う"])
        self.assertEqual([s.name for s in lyric_sections("[Verse 1]\nあ\n[Chorus (x2)]\nい")], ["verse", "chorus"])


if __name__ == "__main__":
    unittest.main()
