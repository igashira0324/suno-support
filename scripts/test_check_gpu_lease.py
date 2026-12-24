"""Tests for scripts/check_gpu_lease.py and the launchers that call it.

Run: python scripts/test_check_gpu_lease.py   (from suno-ai/)
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_gpu_lease as m  # noqa: E402

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)
LIVE = {"kind": "gpu", "holderId": "h1", "pid": 1234, "project": "miku-mute", "purpose": "clips", "heartbeatAt": "2026-12-06T11:59:30Z"}


class LeaseLogic(unittest.TestCase):
    def test_paths_env_then_workspace_then_legacy(self):
        ws = Path("F:/AI-i-m-s")
        self.assertEqual(m.lease_paths(ws, {}), [ws / ".gpu-lease" / "gpu-lease.json", ws / "remotion" / "app" / ".cache" / "gpu-lease.json"])
        self.assertEqual(m.lease_paths(ws, {"AIMS_GPU_LEASE_DIR": "D:/lease"})[0], Path("D:/lease") / "gpu-lease.json")
        self.assertEqual(m.WORKSPACE.name, "AI-i-m-s")

    def test_live_only_within_two_minutes(self):
        w = m.live_lease([("p", LIVE)], NOW)
        self.assertEqual((w["project"], w["age_sec"]), ("miku-mute", 30))
        self.assertIsNone(m.live_lease([("p", dict(LIVE, heartbeatAt="2026-12-06T11:57:59Z"))], NOW))
        self.assertIsNone(m.live_lease([("p", None), ("q", {"heartbeatAt": "x"}), ("r", [1])], NOW))
        self.assertEqual(m.live_lease([("new", dict(LIVE, heartbeatAt="2026-12-06T10:00:00Z")), ("legacy", LIVE)], NOW)["path"], "legacy")


class Cli(unittest.TestCase):
    def run_cli(self, rec, extra_env=None):
        with tempfile.TemporaryDirectory() as d:
            if rec is not None:
                Path(d, "gpu-lease.json").write_text(rec if isinstance(rec, str) else json.dumps(rec), encoding="utf-8")
            env = dict(os.environ, AIMS_GPU_LEASE_DIR=d, **(extra_env or {}))
            env.pop("SUNO_IGNORE_GPU_LEASE", None) if not extra_env or "SUNO_IGNORE_GPU_LEASE" not in extra_env else None
            return subprocess.run([sys.executable, str(HERE / "check_gpu_lease.py")], env=env, capture_output=True, text=True)

    def fresh(self):
        return dict(LIVE, heartbeatAt=datetime.now(timezone.utc).isoformat())

    def test_exit_codes(self):
        self.assertEqual(self.run_cli(None).returncode, 0)
        busy = self.run_cli(self.fresh())
        self.assertEqual(busy.returncode, 3)
        self.assertIn("GPU IS BUSY: miku-mute / clips", busy.stdout)
        stale = dict(LIVE, heartbeatAt=(datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat())
        self.assertEqual(self.run_cli(stale).returncode, 0)
        self.assertEqual(self.run_cli("{broken").returncode, 0)
        self.assertEqual(self.run_cli(self.fresh(), {"SUNO_IGNORE_GPU_LEASE": "1"}).returncode, 0)


class Launchers(unittest.TestCase):
    def test_launchers_check_the_lease_and_never_kill_every_python_or_node(self):
        root = HERE.parent
        for name in ("run.bat", "run_base.bat", "run_yue2_studio.bat"):
            raw = (root / name).read_bytes()
            raw.decode("ascii")  # cmd.exe re-seeks by byte offset: launchers stay ASCII
            self.assertIn(b"\r\n", raw)
            text = raw.decode("ascii")
            self.assertIn("scripts\\check_gpu_lease.py", text)
            self.assertIn("if %errorlevel% equ 3 goto :GpuBusy", text)  # not "if errorlevel 3": 9009 (no python) would read as busy
            if ":KillPort" in text:
                self.assertLess(text.index("check_gpu_lease.py"), text.index(":KillPort"), name)
            self.assertNotIn("npm install concurrently", text)  # rewrote package.json on every start
            self.assertNotRegex(text.lower(), r'taskkill /f /im "?(python|node)\.exe')


if __name__ == "__main__":
    unittest.main()
