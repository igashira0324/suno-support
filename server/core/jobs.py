"""What every long job of this backend shares: the GPU slot, cancelling, and a copy of the finished job on disk.

There is one 12 GB GPU. Two jobs on it at once run out of memory or crawl, so every step that uses it goes through
gpu_slot(). That covers the jobs this process runs (YuE2, ACE Music, separation, Seed-VC, Whisper, the vocal overlay)
and, through `other_gpu_work`, the ones the ACE-Step server on port 8101 has queued or running.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Dict, Optional

from core.config import settings
from core.state import TERMINAL_STATUSES, tasks

logger = logging.getLogger("SunoArchitect.Jobs")

WAITING = "GPU の空き待ち (別のタスクが実行中)"
POLL_SECONDS = 2.0


class GpuBusy(RuntimeError):
    """The GPU is taken and the caller does not want to wait."""


def is_cancelled(task_id: Optional[str]) -> bool:
    return bool(task_id) and tasks.get(task_id, {}).get("status") == "cancelled"


def raise_if_cancelled(task_id: Optional[str]) -> None:
    """Called between the steps of a job, so that a cancelled one goes no further."""
    if is_cancelled(task_id):
        raise InterruptedError("キャンセルされました")


def finish(task_id: str, status: str, **fields) -> None:
    """Close a job, unless the user has cancelled it meanwhile."""
    if not is_cancelled(task_id):
        tasks[task_id].update(status=status, **fields)


# ── the GPU slot ──────────────────────────────────────────────────────────────

class GpuSlot:
    def __init__(self) -> None:
        self._lock = threading.RLock()      # a job may ask again inside its own slot
        self._holder: Optional[str] = None
        self._depth = 0
        # Set at start-up. other_gpu_work: is the ACE-Step server generating? claim: take the lease that the other
        # projects on this PC look at; returns why it cannot be had, or None. released: the step is over.
        self.other_gpu_work: Callable[[], bool] = lambda: False
        self.claim: Callable[[str], Optional[str]] = lambda purpose: None
        self.released: Callable[[str], None] = lambda purpose: None

    @property
    def holder(self) -> Optional[str]:
        """The job that has the GPU now, or None."""
        return self._holder

    def _wait(self, ready: Callable[[], bool], task_id: Optional[str], wait: bool) -> None:
        if ready():
            return
        if not wait:
            raise GpuBusy("GPU は別の処理が使用中です。終わってからもう一度試してください。")
        before = None
        if task_id in tasks:
            before = tasks[task_id].get("stage")
            tasks[task_id]["stage"] = WAITING
        while not ready():
            raise_if_cancelled(task_id)
        if task_id in tasks and tasks[task_id].get("stage") == WAITING:
            tasks[task_id]["stage"] = before

    @contextmanager
    def __call__(self, task_id: Optional[str] = None, *, wait: bool = True, purpose: str = ""):
        first = [True]

        def take() -> bool:
            timeout, first[0] = (0.0 if first[0] else POLL_SECONDS), False
            return self._lock.acquire(timeout=timeout) if timeout else self._lock.acquire(blocking=False)

        self._wait(take, task_id, wait)
        outermost = self._depth == 0
        self._depth += 1
        name = purpose or task_id or "gpu"
        try:
            if outermost:
                self._holder = name
                pause = threading.Event()
                tried = [False]

                def quiet() -> bool:
                    if tried[0]:
                        pause.wait(POLL_SECONDS)
                    tried[0] = True
                    return not self.other_gpu_work()

                self._wait(quiet, task_id, wait)
                refused = self.claim(name)
                if refused:
                    raise GpuBusy(refused)
            raise_if_cancelled(task_id)      # cancelled while waiting
            yield
        finally:
            self._depth -= 1
            if outermost:
                self._holder = None
            self._lock.release()
            if outermost:
                self.released(name)


gpu_slot = GpuSlot()


def run_on_gpu(task_id: str, run: Callable, *args) -> None:
    """Background-task wrapper for a job that needs the GPU from start to end. `run` reports its own errors."""
    try:
        with gpu_slot(task_id):
            run(*args)
    except InterruptedError:
        logger.info("[%s] cancelled before it started", task_id)
    except GpuBusy as exc:
        finish(task_id, "failed", error=str(exc))
    except Exception as exc:  # noqa: BLE001 - a job left at "processing" would keep the GPU lease for ever
        logger.exception("[%s] failed outside its own error handling", task_id)
        finish(task_id, "failed", error=str(exc))


# ── finished jobs on disk ─────────────────────────────────────────────────────

class FinishedJobs:
    """Copies every finished job to <folder>/<id>.json: the job list lives in memory only, so after a restart
    the UI would otherwise call a song failed that is there on disk."""

    def __init__(self, folder: Path, keep: int = 500) -> None:
        self.folder = Path(folder)
        self.keep = keep
        self._saved: Dict[str, str] = {}

    def save_new(self) -> int:
        """Write the finished jobs that are new or have changed (another take chosen, say). Returns how many."""
        count = 0
        for task_id, entry in list(tasks.items()):
            if not isinstance(entry, dict) or entry.get("status") not in TERMINAL_STATUSES:
                continue
            try:
                text = json.dumps(entry, ensure_ascii=False, default=str)
                if self._saved.get(task_id) == text or not re.fullmatch(r"[\w-]{1,80}", task_id):
                    continue
                self.folder.mkdir(parents=True, exist_ok=True)
                part = self.folder / f"{task_id}.part"
                part.write_text(text, encoding="utf-8")
                os.replace(part, self.folder / f"{task_id}.json")
            except (OSError, RuntimeError) as exc:      # RuntimeError: the entry changed while it was read
                logger.warning("Could not store job %s: %s", task_id, exc)
                continue
            self._saved[task_id] = text
            count += 1
        if count:
            files = sorted(self.folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[self.keep:]:
                old.unlink(missing_ok=True)
        return count

    def load(self, task_id: str) -> Optional[dict]:
        if not re.fullmatch(r"[\w-]{1,80}", task_id):
            return None
        try:
            entry = json.loads((self.folder / f"{task_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return entry if isinstance(entry, dict) else None

    def start(self, interval: float = 3.0) -> threading.Event:
        """Save on a daemon thread every `interval` seconds. Set the returned event to stop."""
        stop = threading.Event()

        def loop() -> None:
            while not stop.wait(interval):
                try:
                    self.save_new()
                except Exception:  # noqa: BLE001 - never let the thread die
                    logger.exception("Storing the finished jobs failed")

        threading.Thread(target=loop, name="finished-jobs", daemon=True).start()
        return stop


finished_jobs = FinishedJobs(settings.output_dir / "jobs")


def find_job(task_id: str) -> Optional[dict]:
    """The job as it is now, or as it ended before the last restart."""
    return tasks.get(task_id) or finished_jobs.load(task_id)
