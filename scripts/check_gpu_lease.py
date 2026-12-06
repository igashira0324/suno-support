"""Check the workspace-wide GPU lease before a launcher starts GPU servers (2026-12-06, workspace judgment 15).

remotion's factory (and its ACE-Step generation) writes F:/AI-i-m-s/.gpu-lease/gpu-lease.json while it uses the GPU
and refreshes heartbeatAt. A heartbeat newer than 2 minutes means the GPU is busy. On the RTX 3060 12GB, running a
second GPU job alongside hangs both, and the launchers here also stop the processes on 8100/8101/3300/8080 first,
which can kill a server the factory started itself.

Exit codes: 0 = free (or no readable lease), 3 = busy (the launcher stops), 2 = usage error.
Set SUNO_IGNORE_GPU_LEASE=1 to report a busy GPU but still exit 0 (only when a person decides to run alongside).
Standard library only; ASCII output so cmd.exe shows it under any code page.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

GPU_LEASE_DIR_ENV = "AIMS_GPU_LEASE_DIR"
GPU_LEASE_FILE = "gpu-lease.json"
LIVE_SEC = 120

# scripts/ -> suno-ai/ -> workspace (F:/AI-i-m-s)
WORKSPACE = Path(__file__).resolve().parent.parent.parent


def lease_paths(workspace: Path = WORKSPACE, env: dict | None = None) -> list[Path]:
    env = os.environ if env is None else env
    d = env.get(GPU_LEASE_DIR_ENV)
    main = (Path(d) if d and d.strip() else workspace / ".gpu-lease") / GPU_LEASE_FILE
    legacy = workspace / "remotion" / "app" / ".cache" / GPU_LEASE_FILE
    return [main] if main.resolve() == legacy.resolve() else [main, legacy]


def _parse(text) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def live_lease(leases: list[tuple[Path, object]], now: datetime) -> dict | None:
    for path, rec in leases:
        if not isinstance(rec, dict):
            continue
        hb = _parse(rec.get("heartbeatAt"))
        if hb is None:
            continue
        age = (now - hb).total_seconds()
        if -5 <= age <= LIVE_SEC:
            return {"project": rec.get("project"), "purpose": rec.get("purpose"), "pid": rec.get("pid"), "age_sec": max(0, round(age)), "path": str(path)}
    return None


def read_leases(paths: list[Path]) -> list[tuple[Path, object]]:
    out: list[tuple[Path, object]] = []
    for p in paths:
        try:
            out.append((p, json.loads(p.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            out.append((p, None))
    return out


def main(argv: list[str]) -> int:
    if argv:
        print("usage: python scripts/check_gpu_lease.py", file=sys.stderr)
        return 2
    lease = live_lease(read_leases(lease_paths()), datetime.now(timezone.utc))
    if not lease:
        print("  - GPU lease: free")
        return 0
    print("")
    print("  GPU IS BUSY: %s / %s (PID %s, heartbeat %ss ago)" % (lease["project"], lease["purpose"], lease["pid"], lease["age_sec"]))
    print("    lease file: %s" % lease["path"])
    print("    GPU jobs run one at a time. Wait until it finishes, then start again.")
    if os.environ.get("SUNO_IGNORE_GPU_LEASE") == "1":
        print("    SUNO_IGNORE_GPU_LEASE=1 is set: continuing anyway.")
        return 0
    print("    To run alongside anyway (a person decides): set SUNO_IGNORE_GPU_LEASE=1")
    return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
