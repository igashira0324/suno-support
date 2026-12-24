"""曲の分析 (MV タブ): BPM・調・構成。構成の区切りは小節の頭にそろうので、そのまま切り出しに使える。"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

import song_map
from beats import tempo_of
from music_key import KeyRegion, regions_of_file

logger = logging.getLogger("AudioAnalysis")

LONGEST = 600.0                   # 秒。これより長い録音は先頭だけを調べる (まるごとではメモリも時間も足りない)
LOUD_DB, QUIET_DB = 2.0, 6.0      # いちばん大きい区間との音量の差で、盛り上がり・静かなパートを分ける


def _segments(song: song_map.SongMap) -> List[Dict[str, Any]]:
    parts = song_map.sections(song)
    top = max((s.level for s in parts if s.bars >= 4), default=0.0)
    climax = max(range(len(parts)), key=lambda k: (parts[k].bars >= 4, parts[k].level))
    out = []
    for k, s in enumerate(parts):
        drop = top - s.level
        if k == 0 and drop > LOUD_DB:
            label = "イントロ"
        elif k == len(parts) - 1 and drop > LOUD_DB:
            label = "アウトロ"
        elif k == climax:
            label = "クライマックス"
        else:
            label = "盛り上がり" if drop <= LOUD_DB else "静かなパート" if drop >= QUIET_DB else "通常のパート"
        out.append({"start": round(song.time(s.bar), 2) if k else 0.0,
                    "end": round(song.time(s.bar + s.bars), 2) if k < len(parts) - 1 else round(song.duration, 2),
                    "intensity": round(min(1.0, max(0.0, 1 - drop / 20)), 2), "label": label, "part": s.part})
    return out


def _key(regions: List[KeyRegion]) -> Dict[str, Any]:
    """いちばん長く続く調と、転調の時刻。"""
    length: Dict[str, float] = {}
    for r in regions:
        length[r.name] = length.get(r.name, 0.0) + r.end - r.start
    return {"key": max(length, key=length.get) if length else "",
            "key_changes": [{"time": round(r.start, 1), "key": r.name} for r in regions[1:]]}


def analyze(audio_path: str) -> Dict[str, Any]:
    """bpm (拍が取れなければ 0)、調、時刻順の区間 (label と part。part が同じ区間は和音の流れが同じ)。"""
    import librosa
    try:
        duration = float(librosa.get_duration(path=audio_path))
        y, _ = librosa.load(audio_path, sr=song_map.SR, mono=True, duration=LONGEST)
        song = song_map.analyze(y) or song_map.analyze(y, loose=True)      # 拍の無い曲も、区切りだけは出す
        bpm = song.tempo if song else tempo_of(y, song_map.SR) or 0.0
        return {"success": True, "duration": round(duration, 2), "analyzed": round(min(duration, LONGEST), 2), "bpm": round(bpm, 1),
                **_key(song.keys if song else regions_of_file(audio_path)), "segments": _segments(song) if song else []}
    except Exception as e:  # noqa: BLE001 - 読めない音源など。理由を画面に出す
        logger.exception("Audio analysis failed")
        return {"success": False, "error": f"分析に失敗しました: {e}"}
