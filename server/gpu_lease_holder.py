"""Hold the workspace-wide GPU lease while this backend generates (2026-12-06, workspace judgment 15).

F:/AI-i-m-s/.gpu-lease/gpu-lease.json tells every GPU tool on this machine who is using the RTX 3060 12GB right now
(remotion's factory, ACE-Step runs, launchpad, SNS/note and the suno-ai launchers read it). Running two GPU jobs
alongside hangs both, so this backend:

  * refuses to START a GPU job (HTTP 423) while someone else holds a live lease, and
  * holds the lease itself while one of its own GPU jobs runs, refreshing heartbeatAt every 20 s,
    and gives it back when nothing is running any more.

"Running" means a task in core.state.tasks that has not reached a terminal status, the GPU slot being taken
(core/jobs.py: a cancelled job keeps it until the step it is in ends), a job in the ACE-Step server on 8101, or a GPU
request seen within the last ACTIVE_WINDOW_SEC. A step that went through the GPU slot closes its own window when it
ends, and so does a request that was turned down (bad input, slot taken), so that others need not wait for it.

The record format and the rules (exclusive create, 90 s staleness, release only our own record) are the same as
remotion/app/scripts/lib/lease.ts. Standard library only. SUNO_IGNORE_GPU_LEASE=1 lets a person run alongside anyway.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

from core.state import TERMINAL_STATUSES

logger = logging.getLogger("SunoArchitect.gpu_lease")

GPU_LEASE_DIR_ENV = "AIMS_GPU_LEASE_DIR"
GPU_LEASE_FILE = "gpu-lease.json"
IGNORE_ENV = "SUNO_IGNORE_GPU_LEASE"
KIND = "gpu"
STALE_SEC = 90
HEARTBEAT_SEC = 20
ACTIVE_WINDOW_SEC = 60
# These take the GPU slot for the steps that need it and work on the CPU in between: Vocal Studio (transcription only) and
# singing over an instrumental (40 minutes in 18 steps). Others may have the GPU meanwhile.
SLOT_ONLY_TYPES = {"svs", "song_vocal"}

# server/ -> suno-ai/ -> workspace (F:/AI-i-m-s)
WORKSPACE = Path(__file__).resolve().parent.parent.parent

# POST endpoints that start GPU work (refused while another holder is live)
GPU_START_PATHS = (
    "/acestep/generate",
    "/acestep/separate",
    "/acestep/separate-url",
    "/acestep/voice-convert",
    "/acestep/generate-vocals-overlay",
    "/api/yue2/transcribe",
    "/api/yue2/plan",
    "/api/yue2/generate",
    "/api/yue2/remix",
    "/api/acemusic/generate",
)
# requests that show a GPU job is still running (keep the activity window open)
GPU_POLL_PREFIXES = ("/acestep/status/",)


def lease_paths(workspace: Path = WORKSPACE, env: Optional[dict] = None) -> tuple[Path, Optional[Path]]:
    """(main, legacy). legacy is remotion/app/.cache/gpu-lease.json, read only (None when it is the main file)."""
    env = os.environ if env is None else env
    d = env.get(GPU_LEASE_DIR_ENV)
    main = (Path(d) if d and d.strip() else workspace / ".gpu-lease") / GPU_LEASE_FILE
    legacy = workspace / "remotion" / "app" / ".cache" / GPU_LEASE_FILE
    return (main, None if main.resolve() == legacy.resolve() else legacy)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _read(path: Optional[Path]) -> Optional[dict]:
    if path is None:
        return None
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def is_live(rec: Optional[dict], now: datetime) -> bool:
    if not rec:
        return False
    try:
        hb = datetime.fromisoformat(str(rec.get("heartbeatAt")).replace("Z", "+00:00"))
    except ValueError:
        return False
    if hb.tzinfo is None:
        hb = hb.replace(tzinfo=timezone.utc)
    age = (now - hb).total_seconds()
    return -5 <= age <= STALE_SEC


def describe(rec: dict, now: datetime) -> str:
    try:
        hb = datetime.fromisoformat(str(rec.get("heartbeatAt")).replace("Z", "+00:00"))
        age = max(0, round((now - hb).total_seconds()))
    except ValueError:
        age = -1
    return "%s / %s (PID %s, heartbeat %ss ago)" % (rec.get("project"), rec.get("purpose"), rec.get("pid"), age)


class BackendGpuLease:
    """The backend's own lease. Thread-safe; one instance per process."""

    def __init__(self, main: Path, legacy: Optional[Path] = None, project: str = "suno-ai",
                 clock: Callable[[], datetime] = _now, pid: Optional[int] = None) -> None:
        self.main = main
        self.legacy = legacy
        self.project = project
        self.clock = clock
        self.pid = os.getpid() if pid is None else pid
        self.holder_id: Optional[str] = None
        self.purpose = ""
        self._lock = threading.Lock()

    # ---- reading -------------------------------------------------------
    def other_holder(self) -> Optional[dict]:
        """A live lease held by someone else (main first, then the legacy place), or None."""
        now = self.clock()
        for p in (self.main, self.legacy):
            rec = _read(p)
            if is_live(rec, now) and rec.get("holderId") != self.holder_id:
                return rec
        return None

    @property
    def held(self) -> bool:
        return self.holder_id is not None

    # ---- writing -------------------------------------------------------
    def _record(self, acquired_at: str) -> dict:
        t = _iso(self.clock())
        return {"kind": KIND, "holderId": self.holder_id, "pid": self.pid, "project": self.project,
                "purpose": self.purpose, "command": "suno-ai backend (server/main.py)",
                "acquiredAt": acquired_at, "heartbeatAt": t}

    def acquire(self, purpose: str) -> bool:
        """Take the lease (or refresh it if we hold it). False if someone else holds a live one."""
        with self._lock:
            self.purpose = purpose or self.purpose or "generation"
            if self.holder_id is not None:
                return self._refresh_locked()
            if self.other_holder() is not None:
                return False
            self.main.parent.mkdir(parents=True, exist_ok=True)
            holder = "%s-%s" % (KIND, uuid.uuid4())
            for _ in range(5):
                old = _read(self.main)
                if old is not None or self.main.exists():
                    if is_live(old, self.clock()):
                        return False
                    try:  # stale or unreadable: take it over
                        self.main.unlink()
                    except FileNotFoundError:
                        pass
                    except OSError:
                        return False
                self.holder_id = holder
                rec = self._record(_iso(self.clock()))
                try:
                    fd = os.open(str(self.main), os.O_WRONLY | os.O_CREAT | os.O_EXCL)
                except FileExistsError:
                    self.holder_id = None
                    continue
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
                self._acquired_at = rec["acquiredAt"]
                logger.info("GPU lease taken (%s)", self.purpose)
                return True
            self.holder_id = None
            return False

    def _refresh_locked(self) -> bool:
        rec = _read(self.main)
        if not rec or rec.get("holderId") != self.holder_id:
            logger.warning("GPU lease was taken away from this backend (%s); stop holding it", self.main)
            self.holder_id = None
            return False
        new = self._record(rec.get("acquiredAt") or getattr(self, "_acquired_at", _iso(self.clock())))
        tmp = self.main.with_name(self.main.name + ".%d.tmp" % self.pid)
        try:
            tmp.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self.main)
        except OSError as exc:      # someone is reading the file right now; the next heartbeat writes it
            logger.info("GPU lease not refreshed this time: %s", exc)
        return True

    def refresh(self) -> bool:
        with self._lock:
            return self.holder_id is not None and self._refresh_locked()

    def release(self) -> None:
        with self._lock:
            if self.holder_id is None:
                return
            rec = _read(self.main)
            if rec and rec.get("holderId") == self.holder_id:
                for _ in range(20):
                    try:
                        self.main.unlink(missing_ok=True)
                        break
                    except OSError:      # someone is reading it; a record left behind would block our own next job
                        time.sleep(0.05)
            logger.info("GPU lease released")
            self.holder_id = None


class GpuActivity:
    """Decides whether this backend is using the GPU right now, and keeps the lease in step."""

    def __init__(self, lease: BackendGpuLease, tasks: dict, monotonic: Callable[[], float] = time.monotonic,
                 in_use: Callable[[], bool] = lambda: False) -> None:
        self.lease = lease
        self.tasks = tasks
        self.monotonic = monotonic
        self.in_use = in_use          # is this backend, or its ACE-Step server, working on the GPU right now?
        self.last_seen = float("-inf")
        self.last_purpose = ""
        self._warned = False

    def running_tasks(self) -> list[str]:
        out = []
        for tid, t in list(self.tasks.items()):
            if isinstance(t, dict) and t.get("status") not in TERMINAL_STATUSES and t.get("type") not in SLOT_ONLY_TYPES:
                out.append("%s:%s" % (t.get("type", "task"), tid))
        return out

    def mark(self, purpose: str) -> None:
        self.last_seen = self.monotonic()
        self.last_purpose = purpose

    def busy(self) -> bool:
        return bool(self.running_tasks()) or (self.monotonic() - self.last_seen) <= ACTIVE_WINDOW_SEC or self.in_use()

    def claim(self, purpose: str, env: Optional[dict] = None) -> Optional[str]:
        """Take the lease for a GPU step that starts now. Returns why it cannot be had, or None."""
        env = os.environ if env is None else env
        other = self.lease.other_holder()
        if other is not None and env.get(IGNORE_ENV) != "1":
            logger.info("Refused %s: GPU is busy: %s (lease file: %s; a person can set %s=1 to run alongside)",
                        purpose, describe(other, self.lease.clock()), self.lease.main, IGNORE_ENV)
            return ("GPU をほかの作業が使っています（%s: %s）。GPU の処理は 1 つずつ動かすため、終わってからもう一度お試しください。"
                    % (other.get("project"), other.get("purpose")))
        self.mark(purpose)
        if other is None:
            self.lease.acquire(purpose)
        return None

    def finished(self, purpose: str) -> None:
        """The GPU step `purpose` is over. Give the lease back now, unless something else is running."""
        if self.last_purpose == purpose:      # a request made meanwhile keeps its window
            self.last_seen = float("-inf")
        try:
            self.tick()
        except Exception:  # noqa: BLE001 - the lease must never break the job that has just ended
            logger.exception("Giving the GPU lease back failed")

    def tick(self) -> None:
        """One heartbeat: hold while busy, give back when idle."""
        if self.busy():
            running = self.running_tasks()
            purpose = self.last_purpose or (running[0] if running else "generation")
            ok = self.lease.acquire(purpose)
            if not ok and not self._warned:
                other = self.lease.other_holder()
                logger.warning("GPU is busy elsewhere while this backend runs a GPU job: %s",
                               describe(other, self.lease.clock()) if other else "(unknown)")
                self._warned = True
            if ok:
                self._warned = False
        else:
            self.lease.release()
            self._warned = False


def start_heartbeat(activity: GpuActivity, interval: float = HEARTBEAT_SEC) -> threading.Event:
    """Run activity.tick() every interval seconds on a daemon thread. Set the returned event to stop."""
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(interval):
            try:
                activity.tick()
            except Exception:  # never let the heartbeat thread die
                logger.exception("GPU lease heartbeat failed")
        activity.lease.release()

    threading.Thread(target=loop, name="gpu-lease-heartbeat", daemon=True).start()
    return stop


def _purpose(path: str) -> str:
    return path.strip("/").replace("/", "-")


def gate_request(method: str, path: str, activity: GpuActivity, env: Optional[dict] = None) -> Optional[dict]:
    """Called for every request. Returns a JSON body to answer HTTP 423 with, or None to let the request through."""
    if method == "GET" and path.startswith(GPU_POLL_PREFIXES):
        activity.mark(activity.last_purpose or "acestep-generate")
        return None
    if method != "POST" or path.rstrip("/") not in GPU_START_PATHS:
        return None
    refused = activity.claim(_purpose(path), env)
    if refused is None:
        return None
    other = activity.lease.other_holder() or {}
    return {"detail": refused, "gpuLease": {k: other.get(k) for k in ("project", "purpose", "pid", "heartbeatAt")}}


def answered(method: str, path: str, status: int, activity: GpuActivity) -> None:
    """Called with the status of every answer. A GPU job that was turned down will not use the GPU: close its window."""
    if status >= 400 and method == "POST" and path.rstrip("/") in GPU_START_PATHS:
        activity.finished(_purpose(path))


def install(app, tasks: dict, paths: Optional[Iterable[Path]] = None,
            in_use: Callable[[], bool] = lambda: False) -> GpuActivity:
    """Wire the lease into a FastAPI app: a middleware for the gate and a heartbeat started on startup."""
    from fastapi.concurrency import run_in_threadpool  # imported here so the tests need no FastAPI
    from fastapi.responses import JSONResponse

    main, legacy = tuple(paths) if paths is not None else lease_paths()
    activity = GpuActivity(BackendGpuLease(main, legacy), tasks, in_use=in_use)
    holder: dict = {}

    @app.middleware("http")
    async def gpu_lease_gate(request, call_next):
        body = gate_request(request.method, request.url.path, activity)
        if body is not None:
            return JSONResponse(status_code=423, content=body)
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            if status >= 400:
                await run_in_threadpool(answered, request.method, request.url.path, status, activity)

    @app.on_event("startup")
    async def _start_gpu_lease_heartbeat():
        holder["stop"] = start_heartbeat(activity)

    @app.on_event("shutdown")
    async def _stop_gpu_lease_heartbeat():
        if "stop" in holder:
            holder["stop"].set()
        activity.lease.release()

    return activity
