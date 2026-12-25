"""ACE Music v1 Flash: text (and optional lyrics) to a 48 kHz song, run as a subprocess.

The model lives in its own checkout and venv under ``acemusic/`` (github.com/ACE-Music/ACE-Music-V1-Flash).
Its HTTP service is a separate Rust program that is not installed here, so each request runs the Python
entry point ``python -m acemusic.generate`` once. Models load for every song.

The language model is INT8 (``models/lm-int8``) with ``ACEMUSIC_LOW_VRAM=1``. It runs on the bundled
``nanovllm`` runtime rather than vLLM, the publisher's default for NVIDIA: because every song starts a new
process, vLLM's start-up dominates. Measured on the RTX 3060 (2026-12-14, one 30 s song): nanovllm 58 s with
8.0 GB peak; vLLM 99 s with warm caches (294 s the first time) and 9.3 GB peak. A 180 s song on nanovllm:
163 s, 8.1 GB peak, and no process had a vLLM module loaded.
Set the environment variable ACEMUSIC_LM_BACKEND=vllm before starting the backend to switch back.
GPU jobs are serialized with YuE2 through its lock, and the workspace GPU lease is handled by gpu_lease_holder.

To install again (acemusic/ is not in git):
    git clone https://github.com/ACE-Music/ACE-Music-V1-Flash.git acemusic
    cd acemusic && uv sync --extra vllm --locked --python 3.13   (set UV_HTTP_TIMEOUT=900 on a slow line)
    hf download ACE-Music/ACE-Music-V1-Flash --local-dir models --include config.json "lm-int8/*" "dit/*" "decoder/*"
    git apply ../research/acemusic_speed/acemusic_speed.patch     (faster on the RTX 3060, same calculation; see the README there)
The checked commit is f2a5da7254dd8721c67af88935448150e75cb853.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from core.config import settings
from core.state import tasks
from core.jobs import gpu_slot, raise_if_cancelled

logger = logging.getLogger("SunoArchitect.AceMusic")

KIT_DIR = settings.project_dir / "acemusic"
PYTHON = KIT_DIR / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
MODELS_DIR = KIT_DIR / "models"
OUT_DIR = settings.output_dir / "acemusic"

LM_BACKEND = os.environ.get("ACEMUSIC_LM_BACKEND", "nanovllm")
# The measured peaks above, less the desktop's share, plus headroom.
MIN_FREE_VRAM_MIB = 9500 if LM_BACKEND == "vllm" else 8000
TIMEOUT_SEC = 1800.0
# Text shared by caption and lyrics, the limit of acemusic/options.py.
MAX_TEXT = 4096

# (log fragment, progress, stage shown in the UI), in the order a run prints them.
_STAGES = (
    ("starting the lm worker", 5, "モデル読み込み中"),
    ("audio worker ready", 35, "曲の設計中"),
    ("music: sampling starts", 45, "曲を生成中"),
)
# A song is rendered in windows of about 30 s while its tokens are still being written, so from
# 45% on the progress is the share of the planned length that has been decoded (25 frames per second).
_PLAN_LINE = re.compile(r"pipeline \| plan: .*, ([\d.]+) s\s*$")
_DECODED_LINE = re.compile(r"pipeline \| decoder window \d+-(\d+):")
FRAMES_PER_SEC = 25


def missing_parts() -> list[str]:
    """What is not installed yet; empty when the model can run."""
    missing = []
    if not PYTHON.is_file():
        missing.append("acemusic/.venv")
    for name in ("lm-int8", "dit", "decoder"):
        if not (MODELS_DIR / name / "config.json").is_file():
            missing.append(f"acemusic/models/{name}")
    return missing


def free_vram_mib() -> Optional[int]:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=15, check=True,
        )
        return int(out.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def build_command(caption: str, lyrics: str, duration: Optional[float], seed: Optional[int], abc: bool) -> list[str]:
    # --name=value keeps lyrics that start with "-" from being read as options.
    cmd = [
        str(PYTHON), "-m", "acemusic.generate",
        f"--models={MODELS_DIR}", "--bits=8", f"--out={OUT_DIR}",
        f"--caption={caption}",
        f"--lm-backend={LM_BACKEND}",
    ]
    if LM_BACKEND == "nanovllm":
        cmd.append(f"--target={MODELS_DIR / 'lm-int8'}")
    if lyrics:
        cmd.append(f"--lyrics={lyrics}")
    if duration:
        cmd.append(f"--duration={duration:g}")
    if seed is not None:
        cmd.append(f"--seed={seed}")
    if abc:
        cmd.append("--abc")
    return cmd


def _child_env() -> Dict[str, str]:
    env = dict(os.environ)
    env.update(
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        ACEMUSIC_LOW_VRAM="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        # vLLM's compile cache would otherwise go to C:.
        VLLM_CACHE_ROOT=str(KIT_DIR / ".cache" / "vllm"),
    )
    return env


def _kill_tree(process: subprocess.Popen) -> None:
    """The coordinator starts two model workers; all three must go or they keep the VRAM."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        process.kill()


def generate(task_id: str, caption: str, lyrics: str = "", duration: Optional[float] = None,
             seed: Optional[int] = None, abc: bool = False) -> Dict[str, Any]:
    missing = missing_parts()
    if missing:
        raise RuntimeError("ACE Music が未導入です: " + ", ".join(missing))
    with gpu_slot(task_id):
        free = free_vram_mib()
        if free is not None and free < MIN_FREE_VRAM_MIB:
            raise RuntimeError(
                f"GPU メモリの空きが {free} MiB しかありません ({MIN_FREE_VRAM_MIB} MiB 以上必要)。"
                "ACE-Step や ComfyUI を終了してから再実行してください。"
            )
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        log_path = OUT_DIR / f"{task_id}.log"
        started = time.time()
        process = subprocess.Popen(
            build_command(caption, lyrics, duration, seed, abc),
            cwd=str(KIT_DIR), env=_child_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        aborted: Dict[str, str] = {}

        def watchdog() -> None:
            while process.poll() is None:
                if tasks.get(task_id, {}).get("status") == "cancelled":
                    aborted["reason"] = "cancelled"
                elif time.time() - started > TIMEOUT_SEC:
                    aborted["reason"] = "timeout"
                if aborted:
                    _kill_tree(process)
                    return
                time.sleep(2.0)

        monitor = threading.Thread(target=watchdog, name="acemusic-watchdog", daemon=True)
        monitor.start()
        result: Optional[Dict[str, Any]] = None
        tail: list[str] = []
        try:
            with open(log_path, "w", encoding="utf-8") as log_file:
                for raw in process.stdout:
                    line = raw.rstrip("\r\n")
                    log_file.write(line + "\n")
                    log_file.flush()
                    tail = (tail + [line])[-25:]
                    if line.startswith('{"session"'):
                        result = json.loads(line)
                    _apply_progress(task_id, line)
        finally:
            process.stdout.close()
            code = process.wait()
            monitor.join(timeout=5.0)
        raise_if_cancelled(task_id)
        if aborted.get("reason") == "timeout":
            raise TimeoutError(f"ACE Music が制限時間 {TIMEOUT_SEC:.0f}s を超えたため打ち切りました")
        if code != 0 or result is None:
            text = "\n".join(tail)
            hint = "VRAM 不足です。他の GPU プロセスを終了してください。\n" if "out of memory" in text.lower() else ""
            raise RuntimeError(f"ACE Music が異常終了しました (exit {code})。ログ: {log_path}\n{hint}{text[-1500:]}")
        wav = Path(result["session"]) / "music.wav"
        _remove_intermediates(wav.parent)
        return {
            "audio_url": "/outputs/" + wav.relative_to(settings.output_dir).as_posix(),
            "audio_seconds": round(result["samples"] / 48000, 1),
            "processing_time": round(time.time() - started, 1),
        }


# Working files of a finished song: raw PCM and decoder state, about 60% of the folder. They only serve
# the publisher's own service (resume, retake), which this app does not run. music.wav, events.jsonl and
# logs/ stay. A failed or cancelled run keeps everything for diagnosis.
_INTERMEDIATES = ("audio.f32", "decoded.npy", "overlap.npy", "window.npy", "state.npz", "state.tmp.npz")


def _remove_intermediates(session_dir: Path) -> None:
    if not (session_dir / "music.wav").is_file():
        return
    for name in _INTERMEDIATES:
        try:
            (session_dir / name).unlink(missing_ok=True)
        except OSError as error:
            logger.warning("could not remove %s: %s", session_dir / name, error)


def _apply_progress(task_id: str, line: str) -> None:
    entry = tasks.get(task_id)
    if entry is None:
        return
    for fragment, progress, stage in _STAGES:
        if fragment in line and progress > int(entry.get("progress", 0)):
            entry["progress"] = progress
            entry["stage"] = stage
    plan = _PLAN_LINE.search(line)
    if plan:
        entry["planned_seconds"] = float(plan.group(1))
    decoded = _DECODED_LINE.search(line)
    if decoded and entry.get("planned_seconds"):
        seconds = int(decoded.group(1)) / FRAMES_PER_SEC
        share = min(1.0, seconds / entry["planned_seconds"])
        entry["progress"] = max(int(entry.get("progress", 0)), int(45 + 50 * share))
        entry["stage"] = f"曲を生成中 ({min(seconds, entry['planned_seconds']):.0f} / {entry['planned_seconds']:.0f} 秒)"
