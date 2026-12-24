"""Tests for gpu_lease_holder (run: python server/test_gpu_lease_holder.py). Standard library only; temp files only."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gpu_lease_holder import (  # noqa: E402
    ACTIVE_WINDOW_SEC, BackendGpuLease, GpuActivity, answered, gate_request, lease_paths,
)

T0 = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


def iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


class Clock:
    def __init__(self) -> None:
        self.t = T0
        self.m = 1000.0

    def now(self) -> datetime:
        return self.t

    def mono(self) -> float:
        return self.m

    def advance(self, sec: float) -> None:
        self.t += timedelta(seconds=sec)
        self.m += sec


class LeaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.main = Path(self.dir.name) / ".gpu-lease" / "gpu-lease.json"
        self.legacy = Path(self.dir.name) / "legacy.json"
        self.clock = Clock()
        self.lease = BackendGpuLease(self.main, self.legacy, clock=self.clock.now, pid=4242)
        self.tasks: dict = {}
        self.act = GpuActivity(self.lease, self.tasks, monotonic=self.clock.mono)

    def tearDown(self) -> None:
        self.dir.cleanup()

    def write_other(self, path: Path, age_sec: float) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "gpu", "holderId": "gpu-other", "pid": 7, "project": "miku-x",
                                    "purpose": "clips", "heartbeatAt": iso(T0 - timedelta(seconds=age_sec))}), encoding="utf-8")

    def rec(self) -> dict:
        return json.loads(self.main.read_text(encoding="utf-8"))

    def test_paths_follow_env_and_legacy(self) -> None:
        ws = Path(self.dir.name)
        main, legacy = lease_paths(ws, {})
        self.assertEqual(main, ws / ".gpu-lease" / "gpu-lease.json")
        self.assertEqual(legacy, ws / "remotion" / "app" / ".cache" / "gpu-lease.json")
        main2, _ = lease_paths(ws, {"AIMS_GPU_LEASE_DIR": str(ws / "x")})
        self.assertEqual(main2, ws / "x" / "gpu-lease.json")

    def test_take_refresh_release(self) -> None:
        self.assertTrue(self.lease.acquire("acestep-generate"))
        r = self.rec()
        self.assertEqual((r["kind"], r["project"], r["pid"], r["purpose"]), ("gpu", "suno-ai", 4242, "acestep-generate"))
        self.clock.advance(20)
        self.assertTrue(self.lease.refresh())
        self.assertEqual(self.rec()["heartbeatAt"], "2026-12-06T12:00:20.000Z")
        self.assertEqual(self.rec()["acquiredAt"], r["acquiredAt"], "acquiredAt stays")
        self.lease.release()
        self.assertFalse(self.main.exists())

    def test_refresh_while_someone_reads_the_file(self) -> None:
        self.assertTrue(self.lease.acquire("x"))
        with open(self.main, "rb"):                      # Windows does not replace an open file
            self.assertTrue(self.lease.refresh())
        self.assertTrue(self.lease.held)
        self.assertTrue(self.lease.refresh())

    def test_release_while_someone_reads_the_file(self) -> None:
        self.assertTrue(self.lease.acquire("x"))
        reader = open(self.main, "rb")
        closing = threading.Timer(0.2, reader.close)
        closing.start()
        self.lease.release()
        closing.join()
        self.assertFalse(self.main.exists())

    def test_live_other_holder_blocks_and_stale_is_taken_over(self) -> None:
        self.write_other(self.main, age_sec=30)
        self.assertFalse(self.lease.acquire("x"))
        self.assertEqual(self.rec()["holderId"], "gpu-other", "never overwrite a live lease")
        self.write_other(self.main, age_sec=200)
        self.assertTrue(self.lease.acquire("x"))
        self.assertEqual(self.rec()["project"], "suno-ai")

    def test_live_legacy_lease_blocks(self) -> None:
        self.write_other(self.legacy, age_sec=10)
        self.assertFalse(self.lease.acquire("x"))
        self.assertFalse(self.main.exists())

    def test_release_leaves_someone_elses_record(self) -> None:
        self.assertTrue(self.lease.acquire("x"))
        self.write_other(self.main, age_sec=0)  # someone replaced it (e.g. after a stale takeover)
        self.assertFalse(self.lease.refresh())
        self.lease.release()
        self.assertEqual(self.rec()["holderId"], "gpu-other")

    def test_activity_holds_while_tasks_run_and_window_open(self) -> None:
        self.act.tick()
        self.assertFalse(self.main.exists(), "idle: no lease")
        self.tasks["t1"] = {"status": "processing", "type": "separation"}
        self.act.tick()
        self.assertEqual(self.rec()["purpose"], "separation:t1")
        self.tasks["t1"]["status"] = "completed"
        self.act.tick()
        self.assertFalse(self.main.exists(), "released when the task ends")
        self.assertIsNone(gate_request("POST", "/acestep/generate", self.act, env={}))
        self.assertTrue(self.main.exists(), "taken at once when a GPU job starts")
        self.clock.advance(ACTIVE_WINDOW_SEC - 10)
        self.assertIsNone(gate_request("GET", "/acestep/status/abc", self.act, env={}))  # UI polling
        self.clock.advance(ACTIVE_WINDOW_SEC - 10)
        self.act.tick()
        self.assertTrue(self.main.exists(), "polling keeps the window open")
        self.clock.advance(ACTIVE_WINDOW_SEC + 1)
        self.act.tick()
        self.assertFalse(self.main.exists())

    def test_lease_follows_the_gpu_not_the_task_list(self) -> None:
        self.tasks["svs_1"] = {"status": "vocal_synthesis", "type": "svs"}      # Vocal Studio sings on the CPU
        self.act.tick()
        self.assertFalse(self.lease.held)
        using = [True]                                                          # e.g. a cancelled job in its last step
        self.act.in_use = lambda: using[0]
        self.act.tick()
        self.assertTrue(self.lease.held)
        using[0] = False
        self.act.tick()
        self.assertFalse(self.lease.held)

    def test_lease_is_given_back_when_the_step_ends(self) -> None:
        self.assertIsNone(self.act.claim("sep_1", {}))
        self.tasks["sep_1"] = {"status": "processing", "type": "separation"}
        self.act.finished("sep_1")
        self.assertTrue(self.lease.held, "the job is still at work")
        self.tasks["sep_1"]["status"] = "completed"
        self.act.tick()
        self.assertFalse(self.lease.held, "no waiting for the window")
        self.assertIsNone(self.act.claim("transcribe", {}))
        self.act.finished("transcribe")
        self.assertFalse(self.lease.held, "nothing else is running: at once")
        self.assertIsNone(gate_request("POST", "/acestep/generate", self.act, env={}))
        self.act.finished("sep_1")
        self.assertTrue(self.lease.held, "a request made meanwhile keeps its window")

    def test_a_request_that_was_turned_down_frees_the_lease(self) -> None:
        start = ("POST", "/api/yue2/generate")
        self.assertIsNone(gate_request(*start, self.act, env={}))
        answered(*start, 200, self.act)
        self.assertTrue(self.lease.held, "the job has started")
        answered(*start, 400, self.act)
        self.assertFalse(self.lease.held, "nothing was started")
        self.tasks["y1"] = {"status": "processing", "type": "yue2"}
        self.assertIsNone(gate_request(*start, self.act, env={}))
        answered(*start, 409, self.act)
        self.assertTrue(self.lease.held, "turned down because of a job that is still running")
        answered("GET", "/acestep/status/x", 404, self.act)
        self.assertTrue(self.lease.held)

    def test_claim_takes_the_lease_or_says_who_has_it(self) -> None:
        self.assertIsNone(self.act.claim("transcribe", {}))
        self.assertEqual(self.rec()["purpose"], "transcribe")
        self.lease.release()
        self.write_other(self.main, 10)
        self.assertIn("miku-x: clips", self.act.claim("transcribe", {}))
        self.assertFalse(self.lease.held)
        self.assertIsNone(self.act.claim("transcribe", {"SUNO_IGNORE_GPU_LEASE": "1"}))
        self.assertEqual(self.rec()["project"], "miku-x")                       # someone else's record stays

    def test_gate_refuses_while_another_holder_is_live(self) -> None:
        self.write_other(self.main, age_sec=5)
        body = gate_request("POST", "/acestep/generate-vocals-overlay", self.act, env={})
        self.assertIsNotNone(body)
        self.assertEqual(body["gpuLease"]["project"], "miku-x")
        self.assertIn("GPU をほかの作業が使っています", body["detail"])
        self.assertNotIn(str(self.main), body["detail"], "no local path in the browser")
        self.assertIsNone(gate_request("POST", "/acestep/generate", self.act, env={"SUNO_IGNORE_GPU_LEASE": "1"}))
        self.assertEqual(self.rec()["holderId"], "gpu-other", "the override does not take the lease")
        self.assertIsNone(gate_request("POST", "/gemini/generate-title", self.act, env={}), "non-GPU routes pass")
        self.assertIsNone(gate_request("GET", "/acestep/generate", self.act, env={}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
