"""できた曲の「ミキサー」(「ACE Music」タブの、できた曲のカードから開く) に、トラックごとの音・行・波形・歌い直しの候補を渡す。

音は、AI ミックスの終わりに mix_engineer.py が置いたもの (research/vocal_add_v4/mix_desk.py) を読むだけ。動かす計算は画面の中 (src/features/song-vocal/mixer) で行い、
仕上げは、動かした内容を song_mix_service.py に渡して、AI ミックスをもう一度動かす。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from song_vocal_service import make_song

import mix_desk  # noqa: E402    research/vocal_add_v4。song_vocal_service が、置き場所を通している
import mix_engineer  # noqa: E402
import mix_takes  # noqa: E402

_read: Dict[Path, Tuple[int, dict]] = {}                                                  # 新しく置かれるまで、読み直さない


class NotReady(RuntimeError):
    """ミキサーの音が、まだ無い。または、開いているあいだに新しくなった。"""


def folder_of(name: str, version: int, chorus: bool, singer: str = "") -> Path:
    return make_song.HERE / "work" / name / mix_engineer.name_of(make_song.out_name(version, chorus, singer)) / "desk"


def found(folder: Path) -> Optional[dict]:
    path = folder / "desk.json"
    if not path.exists():
        return None
    made = path.stat().st_mtime_ns
    if _read.get(folder, (0,))[0] != made:
        desk = mix_desk.read(folder)
        if not desk:
            return None
        _read[folder] = (made, desk)
    return _read[folder][1]


def desk_of(name: str, version: int, chorus: bool, singer: str, stamp: str = "") -> Tuple[Path, dict]:
    """stamp = 画面が開いたときのもの。そのあとで新しくなっていたら、別の曲の音が混ざらないように断る。"""
    folder = folder_of(name, version, chorus, singer)
    desk = found(folder)
    if not desk:
        raise NotReady("ミキサーの音が、まだありません。曲のカードで、もう一度 AI ミックスを仕上げてください")
    if stamp and stamp != desk["stamp"]:
        raise NotReady("開いているあいだに、曲が新しくなりました。ミキサーを開き直してください")
    return folder, desk


def opened(name: str, version: int, chorus: bool, singer: str) -> Dict[str, Any]:
    folder, desk = desk_of(name, version, chorus, singer)
    mixed = make_song.read(folder.parent / "mix.json")
    return {**{k: x for k, x in desk.items() if k != "made"}, "tracks": [{k: x for k, x in t.items() if k != "file"} for t in desk["tracks"]], "moves": mixed.get("moves") or mix_desk.nothing()}


def sound(name: str, version: int, chorus: bool, singer: str, stamp: str, k: int) -> bytes:
    folder, desk = desk_of(name, version, chorus, singer, stamp)
    return mix_desk.sound(folder, desk, k)


def power(name: str, version: int, chorus: bool, singer: str, stamp: str) -> bytes:
    return mix_desk.power(*desk_of(name, version, chorus, singer, stamp))


def take(name: str, version: int, chorus: bool, singer: str, stamp: str, line: str, take_name: str) -> bytes:
    """その行を、別の歌い直しで聴くための音。仕上げと同じ音作りをして、いまの歌と同じ大きさにそろえたもの。"""
    import soundfile as sf
    folder, desk = desk_of(name, version, chorus, singer, stamp)
    blocks, edges = mix_desk.blocks_in(desk)
    at = next((k for k, b in enumerate(blocks) if b.id == line), None)
    if at is None or take_name not in {x["name"] for x in desk["takes"].get(line, ())}:
        raise NotReady("その候補は、もうありません。ミキサーを開き直してください")
    start, end = mix_desk.frames(desk, edges[at - 1][0] if at else 0.0, edges[at][1] if at < len(edges) else desk["seconds"])
    with sf.SoundFile(str(folder / next(t["file"] for t in desk["tracks"] if t["key"] == "lead"))) as f:
        f.seek(start)
        like = f.read(end - start, dtype="float32", always_2d=True).T
    plan = make_song.read(make_song.OLD / "work" / f"cs_{name}" / "plan.json")
    got = mix_takes.line_sound(name, take_name, start / desk["rate"], end / desk["rate"], make_song.read(folder.parent / "mix.json"), plan["tempo"], blocks[at].kind == "chorus", like)
    return mix_desk.packed([got])
