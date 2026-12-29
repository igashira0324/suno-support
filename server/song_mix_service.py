"""できた歌の「AI ミックス」(「ACE Music」タブの、できた曲のカード)。歌い直さずに、歌と伴奏の混ぜ方だけを、録音の現場で DAW を使ってする手順で作り直す。

作り方の本体は research/vocal_add_v4/mix_engineer.py で、コマンドから使うのと同じもの。ここは、アプリの仕事の一覧 (進み具合・中止) と、できた曲の一覧につなぐだけ。
CPU だけで 1 分ほど。もとの仕上げには触らず、隣に並べる。もう一度頼むと、AI ミックスのほうだけが新しくなる。
ミキサー (song_desk_service.py) で動かした内容も、ここから仕上げる。
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.jobs import finish, is_cancelled
from core.state import tasks
from song_desk_service import found as desk_in, folder_of, mix_desk, mix_engineer
from song_vocal_service import make_song, web

logger = logging.getLogger("SunoArchitect.SongMix")

STEP = re.compile(r"^\s*[\d.]+ 秒\s+(\d+) %\s+(.*)$")


def command(name: str, version: int, chorus: bool, singer: str, moves: Path, tracks: bool) -> List[str]:
    return [str(make_song.SERVER), "-X", "utf8", "-W", "ignore", str(make_song.HERE / "mix_engineer.py"), name, "--of", make_song.out_name(version, chorus, singer),
            "--moves", str(moves), *(["--tracks"] if tracks else [])]


def result_of(name: str, version: int, chorus: bool, singer: str = "", band: str = "") -> Optional[Dict[str, Any]]:
    """その版の AI ミックス。まだなら None。新しく作り直した伴奏の版 (band) は、できたときから同じ手順で仕上げてあるので、無い。"""
    if band:
        return None
    of = make_song.out_name(version, chorus, singer)
    work = make_song.HERE / "work" / name
    try:
        memo, check, made = (make_song.read(work / mix_engineer.name_of(of) / x) for x in ("memo.json", "check.json", "mix.json"))
        files = mix_engineer.files_of(name, of)
        made_at = files["mix"].stat().st_mtime
        old = (work / of / "render.wav").stat().st_mtime > made_at                       # 混ぜ直したあとで、歌を作り直した
    except (OSError, ValueError):
        return None
    return {"audio_url": web(files["mix"]), "vocals_url": web(files["vocals"]), "wav_url": web(files["wav"]) if files["wav"].exists() else None, "made_at": made_at, "old": old,
            "ok": check["ok"], "checks": check["checks"], "moves": made.get("moves") or mix_desk.nothing(), "desk": bool(desk_in(folder_of(name, version, chorus, singer))), "says": memo["says"], "lines": memo["lines"],
            "tracks": str(files["tracks"]) if files["tracks"].is_dir() else None}


def run(task_id: str, name: str, version: int, chorus: bool, singer: str, moves: Dict[str, Any], tracks: bool) -> None:
    """混ぜ直して、確かめて、書き出す (背景で動かす)。moves = ミキサーで動かした内容 (mix_desk.py)。空なら自動のまま"""
    entry, said = tasks[task_id], []
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "PYTHONWARNINGS": "ignore", "CUDA_VISIBLE_DEVICES": "-1", "OMP_NUM_THREADS": "3"}
    asked = folder_of(name, version, chorus, singer).parent / "moves.json"
    try:
        asked.parent.mkdir(exist_ok=True)
        asked.write_text(json.dumps(moves, ensure_ascii=False), encoding="utf-8")
        child = subprocess.Popen(command(name, version, chorus, singer, asked, tracks), cwd=str(make_song.ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 text=True, encoding="utf-8", errors="replace", creationflags=(make_song.BELOW_NORMAL | make_song.NO_WINDOW) if os.name == "nt" else 0)
        over = threading.Event()

        def watch() -> None:
            while not over.wait(0.5):
                if is_cancelled(task_id):
                    make_song.kill_tree(child)
                    return
        threading.Thread(target=watch, name="song-mix-cancel", daemon=True).start()
        try:
            for line in child.stdout:
                said.append(line.rstrip())
                if found := STEP.match(line):
                    entry.update(progress=min(99, int(found[1])), stage=found[2])
            code = child.wait()
        finally:
            over.set()
        if is_cancelled(task_id):
            entry["stage"] = "止めました"
            return
        found = result_of(name, version, chorus, singer) if not code else None
        if not found:
            raise RuntimeError(next((x for x in reversed(said) if x.strip()), "混ぜ直しが止まりました"))
        finish(task_id, "completed", progress=100, stage="完了", result=found)
    except Exception as problem:  # noqa: BLE001 - 仕事を「処理中」のまま残さない
        logger.exception("[%s] AI ミックスが止まりました: %s", task_id, "\n".join(said[-20:]))
        finish(task_id, "failed", error=str(problem) or type(problem).__name__)


def blocked(name: str, version: int, chorus: bool, singer: str) -> str:
    """混ぜ直せないわけ。できるなら空。"""
    work: Path = make_song.HERE / "work" / name
    if not (work / make_song.out_name(version, chorus, singer) / "mix.json").exists():
        return "この版は、まだできていません"
    if not any((work / "_stems").glob("*.wav")):
        return "伴奏を楽器ごとに分けた音が残っていないので、混ぜ直せません。「続きから作る」か、同じ曲をもう一度作ってください"
    return ""
