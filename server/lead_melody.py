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
SHORT, NEXT = 0.35, 0.8           # 刻みの候補。これより短い音が、同じ高さのまま、この間 (秒) より近くに続く
MANY = 0.25                       # 刻みの候補が、音の数のこれより多ければ知らせる。読みちがえていた曲 8 は 40 % (直すと 24 %)、高さの同じ音を連打する曲 4 で 14 %、ほかの曲は 0〜9 %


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


def tick_runs(lab: Path) -> List[Tuple[int, List[Tuple[float, float]]]]:
    """同じ高さの短い音が 3 つ以上続く所。(高さ、それぞれの音の始まりと終わりの秒) を、曲の順に。"""
    rows, runs = _rows(lab), []
    for k, (start, end, pitch, _) in enumerate(rows):
        if k and pitch == rows[k - 1][2] and end - start < SHORT and start - rows[k - 1][0] < NEXT:
            runs[-1][1].append((start, end))
        else:
            runs.append((pitch, [(start, end)]))
    return [run for run in runs if len(run[1]) >= 3]


def ticks(lab: Path) -> Tuple[float, List[float]]:
    """(同じ高さの短い音の続きが、音の数に占める割合、長く続く 5 か所までの始まりの秒)。"""
    runs = [notes for _, notes in tick_runs(lab)]
    return sum(map(len, runs)) / max(1, len(_rows(lab))), sorted(notes[0][0] for notes in sorted(runs, key=len)[-5:])


def ticking(lab: Path) -> str:
    """同じ高さの短い音が続く所が多ければ、その知らせ。長い音をのばす旋律の下で、伴奏が刻む音を、旋律として読んでいることがある (曲 8)。

    のばした 1 つの音が、キックのたびに引っ込む曲 (EDM) でも、引っ込むたびに弾き直したと読まれる (曲 16)。
    旋律そのものが連打の曲もあり、音だけでは決められない (刻みの下で、旋律の音がまだ鳴っているかを測っても、差は無かった)。聴いて確かめる所を示すまで。
    """
    share, at = ticks(lab)
    if share < MANY:
        return ""
    where = "、".join(f"{int(start) // 60}:{int(start) % 60:02d}" for start in at)
    return (f"同じ高さの短い音が続く所が、主旋律の {share:.0%} あります（{where} など）。のばした音や、伴奏の刻みを、細切れの旋律と読みちがえているかもしれません。"
            "旋律が、そこで長い音をのばしているだけなら、まとめてから作ってください（画面の「長い音にまとめる」。くわしくは HARNESS.md の 4「原曲に無い動きを歌う」）。")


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
    return " ".join(filter(None, (already_sung(sheet / LAB), other, ticking(sheet / LAB))))
