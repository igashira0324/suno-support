"""できた歌の楽譜を、OpenUtau (VOCALOID にあたる OSS) で 1 音ずつ直す (「ACE Music」タブの、できた曲のカード)。

楽譜の書き出しと読み戻しの本体は research/vocal_add_v4/utau_link.py。ここは、いまの様子を画面に返し、「開く・使う・はじめに戻す」を呼ぶだけ。
直した楽譜を使うと決めたあとの歌い直しは、ふつうに曲を作るとき (POST /start) と同じで、楽譜の工程から先だけがやり直される。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from song_vocal_service import make_song, running

import utau_link  # noqa: E402    research/vocal_add_v4。song_vocal_service が、置き場所を通している
from utau_link import Broken  # noqa: E402,F401

logger = logging.getLogger("SunoArchitect.SongScore")

_seen: Dict[Tuple[str, str], Tuple[tuple, Optional[dict]]] = {}                             # ファイルが変わるまで、読み直さない


def ready() -> bool:
    """OpenUtau が入っているか。"""
    return utau_link.OPENUTAU.exists()


def _state(name: str, rule: str) -> Optional[dict]:
    stamp = lambda path: path.stat().st_mtime_ns if path.exists() else 0  # noqa: E731
    marks = (stamp(make_song.source_file(name)), *(stamp(f(name, rule)) for f in (utau_link.project_file, utau_link.base_file, utau_link.edit_file, utau_link.score_file)))
    if _seen.get((name, rule), (None,))[0] != marks:
        _seen[name, rule] = (marks, utau_link.state(name, rule))
    return _seen[name, rule][1]


def state_of(name: str, version: int, chorus: bool, singer: str = "", band: str = "") -> Optional[Dict[str, Any]]:
    """この版の楽譜の様子。OpenUtau で開いたことがなければ None。
    changed = 直した音の数、used = その楽譜を使うと決めてある、sung = いまの歌が、その楽譜で歌ったもの、problem = 歌えない所。"""
    if band or not ready():
        return None
    try:
        found = _state(name, make_song.VERSIONS[version].rule)
        if not found:
            return None
        sung = found["used"] and f"mix_{make_song.out_name(version, chorus, singer)}" in make_song.finished(name, make_song.steps_of(name, version, chorus, singer))
    except make_song.Failed:                                                                # 伴奏のファイルが、もう無い曲
        return None
    except Exception:  # noqa: BLE001 - 1 曲の楽譜が読めないだけで、曲の一覧をまるごと止めない
        logger.exception("%s の楽譜の様子を読めません", name)
        return None
    return {**found, "sung": sung}


def open_score(name: str, version: int) -> str:
    """いまの楽譜を OpenUtau で開く。前に直したファイルがあれば、それを開く。"""
    path: Path = utau_link.export(name, make_song.VERSIONS[version].rule)
    utau_link.show(path)
    return str(path)


def choose(name: str, version: int, first: bool) -> None:
    """次に歌うときの楽譜を決める。first = はじめの楽譜に戻す (直したファイルは残る)。"""
    if running(name):
        raise Broken("この曲を作っている途中です。終わってから、もう一度押してください")
    rule = make_song.VERSIONS[version].rule
    if first:
        utau_link.reset(name, rule)
    else:
        utau_link.use(name, rule)
