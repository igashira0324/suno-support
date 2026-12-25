"""採譜 (SheetSage2 の出力のフォルダ) を読む。

  melody_full.lab   主旋律。1 行に、始まり秒・終わり秒・高さ・だれの音か (0 = 声、1 = 楽器)
                    歌やコーラスの入った音源や、声に似た楽器 (バイオリンなど) の曲では、主旋律が「声」の側に入る。楽器の側だけを見ると見落とすので、両方を読む
  beat.lab          拍。1 行に、秒・小節の何拍目か・拍子の上の数・下の数。使うのは拍子だけ

標準ライブラリだけで動く (どの作業からも軽く読み込めるように)。
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import List, Tuple

LAB = "melody_full.lab"
VOICE = "0"
TOUCH = 0.02                      # これより短い重なりは、重なっていないとみなす (秒)
FOUR = ("4/4", "2/4")             # 4 拍子として歌える拍子
SUNG = 5.0                        # 声の旋律がこれより長ければ、もう歌の入った音源とみなす (秒)。伴奏だけの曲では、これまで全部 0 だった


def _rows(lab: Path) -> List[Tuple[float, float, int, bool]]:
    rows = (line.split("\t") for line in lab.read_text(encoding="utf-8").splitlines() if line.strip())
    return [(float(start), float(end), int(float(pitch)), who[:1] == [VOICE]) for start, end, pitch, *who in rows]


def lead_notes(lab: Path) -> List[Tuple[float, float, int]]:
    """主旋律 [(始まり秒, 終わり秒, 高さ), …]。時刻は採譜のまま。声と楽器が重なる所は、声を主旋律とみなす。"""
    rows = _rows(lab)
    sung = [(start, end) for start, end, _, voice in rows if voice]
    return [(start, end, pitch) for start, end, pitch, voice in rows
            if voice or not any(start < b - TOUCH and a < end - TOUCH for a, b in sung)]


def already_sung(lab: Path) -> str:
    """もう歌が入っている音源なら、その知らせ。伴奏だけなら空。"""
    seconds = sum(end - start for start, end, _, voice in _rows(lab) if voice)
    if seconds < SUNG:
        return ""
    return (f"この音源には、もう歌が入っているようです（声の旋律が {seconds:.0f} 秒）。そのまま作ると、新しい歌と重なります。"
            "歌を抜いた伴奏があれば、そちらを選んでください。コーラスだけの曲や、声に似た楽器の曲なら、このままで大丈夫です。")


def meter(sheet: Path) -> str:
    """いちばん多い拍子 (「4/4」など)。読めていなければ空。小節線のほうは、テンポのゆれる曲や速さを倍に読む曲で外れるので使わない。"""
    path = sheet / "beat.lab"
    rows = [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []
    return Counter(f"{top}/{bottom}" for _, _, top, bottom in rows).most_common(1)[0][0] if rows else ""


def notices(sheet: Path) -> str:
    """作る前に知らせたいこと。無ければ (まだ採譜していないときも) 空。"""
    if not (sheet / LAB).exists():
        return ""
    beats = meter(sheet)
    other = f"採譜では {beats} 拍子と読めました。このやり方は 4 拍子の曲向けなので、歌が拍に合わない所が出るかもしれません。" if beats and beats not in FOUR else ""
    return " ".join(filter(None, (already_sung(sheet / LAB), other)))
