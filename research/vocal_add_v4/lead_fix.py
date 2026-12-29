"""採譜が、伴奏の刻みを主旋律に混ぜて読んだ所を直す。

  server/venv lead_fix.py input/曲.mp3 --in 36.7 60.1 --in 70.0 93.4        直して残す
  server/venv lead_fix.py input/曲.mp3 --hold 32.0 77.0                     同じ高さの短い音の続きを、1 つの長い音にまとめる
  server/venv lead_fix.py input/曲.mp3 --in … --lift 34.0 34.9              あわせて、その範囲の音を 1 オクターブ上げる
  server/venv lead_fix.py input/曲.mp3 --with 読み直し.txt                   その範囲を、書いた旋律に置きかえる
  server/venv lead_fix.py input/曲.mp3 --undo                               はじめの採譜に戻す

長い音をゆっくり弾く旋律の下で、別の楽器が短い音を刻んでいると、採譜は「旋律の音 (短く切れる) + 刻みの音がいくつか」と読む。そのまま歌うと、原曲に無い動きになる。
示した範囲だけ、短い音 (SHORT 秒より短い) の続きを、はじめの 1 音にまとめて、次の長い音まで伸ばす。長い音と、範囲の外は変えない。
--hold は、長い音が、拍ごとに引っ込む曲 (キックのたびに、ほかの音を下げる EDM) に使う。引っ込むたびに弾き直したと読まれ、1 つの音が 8 分音符 5 つになる。まとめるのは、
  同じ高さの短い音が 3 つ以上、すき間なく続く所だけ。高さの違う短い音は、旋律なので残す (--in は、高さが違っても短ければ、前の音にまとめる)。
--lift は、低い音が 1 つだけあるせいで、その行がまるごと 1 オクターブ高い所へ移されるときに使う (その 1 音だけを近い高さで歌う。検査はオクターブ違いを同じ高さと数える)。
--drop は逆に 1 オクターブ下げる。旋律を重ねて弾く高い弦を、1 音だけ拾った所に使う (その音のせいで、行がまるごと低く沈む)。
--cut は音を外す。旋律が始まる前の分散和音に、歌い出しが乗ってしまうときに使う (旋律の音は外さないこと)。
--with は、採譜が別の楽器の高さを読んでいるときに使う (滑るシンセの旋律の下で、和音が短く刻まれている曲)。1 行に「始まり秒 終わり秒 音名 (C#5 や 73)」を、鳴っている音を描いて読みとって書く。
  時刻は、絵から目で読んだ秒を書かず、拍で書く。「拍 120 0.25」(BPM と、はじめの小節の 1 拍目の秒) と「小節 8 12 40」(0 から数えた番号) の行を置くと、その下の 2 つの数は、小節の頭から数えた 16 分になる。
  同じ旋律を、書いた小節の全部に置く。秒で書いたときは、高さは合っているのに拍から 0.1〜0.2 秒ずれ、「なんかずれているように聞こえる」と言われた (曲 15 の 2 回目)。
作曲はしない。高さは、旋律の楽器がその時に鳴らしている高さだけを使う。書いた音の、はじめから終わりまでの間にあった採譜は消える (1 秒より長く空いた所は、別の範囲とみなして、あいだを残す)。
どこが刻みかは機械では決められないので、旋律の楽器の音を描いて確かめてから、範囲を手で渡す。直すのは採譜の控え (work/_heard/) なので、アプリから作る歌にも、旋律の検査にも効く。
"""

from __future__ import annotations

import argparse
import math
import re
import shutil
from pathlib import Path
from typing import List, Sequence, Tuple

Row = Tuple[float, float, str]          # 始まり秒、終わり秒、残りの欄 (高さ・だれの音か)
SHORT = 0.3                             # これより短い音を、刻みの候補とみなす (秒)
TICK, GAP, LEAST = 0.35, 0.05, 3        # --hold でまとめる続き: これより短い音 (秒。server/lead_melody.SHORT と同じ) が、これより狭いすき間 (秒) で、この数以上
KEPT = "melody_full.heard.lab"          # はじめの採譜の控え
APART = "melody_full.apart.lab"         # 続きを長い音にまとめる前の採譜 (hold)。これがあるあいだは、まとめたほうを使っている
SCALE = "C D EF G A B"                    # 文字の位置が、ドからの半音の数
NAME = re.compile(r"([A-G])(#|b|)(\d)")


def merged(rows: Sequence[Row], places: Sequence[Tuple[float, float]], short: float = SHORT) -> List[Row]:
    """places の中の、短い音の続きを、はじめの音 1 つにまとめる。"""
    out: List[Row] = []
    held = False                        # いま、まとめている途中か
    for start, end, rest in rows:
        brief = end - start < short and any(a <= start < b for a, b in places)
        if held and not brief:
            out[-1] = (out[-1][0], start, out[-1][2])
        if not (held and brief):
            out.append((start, end, rest))
        else:
            out[-1] = (out[-1][0], end, out[-1][2])
        held = brief
    return out


def joined(rows: Sequence[Row], places: Sequence[Tuple[float, float]]) -> List[Row]:
    """places の中で、同じ高さの短い音が続く所を、1 つの長い音にする。"""
    out: List[Row] = []
    run: List[Row] = []
    for row in [*rows, None]:
        tick = row is not None and row[1] - row[0] < TICK and any(a <= row[0] < b for a, b in places)
        if run and not (tick and row[2] == run[-1][2] and row[0] - run[-1][1] < GAP):
            out += [(run[0][0], run[-1][1], run[0][2])] if len(run) >= LEAST else run
            run = []
        if tick:
            run.append(row)
        elif row is not None:
            out.append(row)
    return out


def lifted(rows: Sequence[Row], places: Sequence[Tuple[float, float]], by: int = 12) -> List[Row]:
    """places の中で始まる音を、1 オクターブ上げる (by=-12 なら下げる)。"""
    out = []
    for start, end, rest in rows:
        pitch, *who = rest.split("\t")
        if any(a <= start < b for a, b in places):
            pitch = str(int(float(pitch)) + by)
        out.append((start, end, "\t".join([pitch, *who])))
    return out


def without(rows: Sequence[Row], places: Sequence[Tuple[float, float]]) -> List[Row]:
    """places の中で始まる音を外す。"""
    return [r for r in rows if not any(a <= r[0] < b for a, b in places)]


def written(text: str) -> List[Row]:
    """手で書いた旋律「始まり 終わり 音名」を読む。時刻は秒か、「拍」と「小節」の行の下なら、小節の頭から数えた 16 分 (4 分の 4 拍子)。空の行と、# で始まる行は飛ばす。"""
    out: List[Row] = []
    unit, zero, last = 1.0, 0.0, 0.0
    heads: List[float] = [0.0]
    for line in text.splitlines():
        words = line.split()
        if not words or words[0].startswith("#"):
            continue
        if words[0] == "拍":
            unit, zero, heads = 15 / float(words[1]), float(words[2]), []
            continue
        if words[0] == "小節":
            heads, last = [zero + 16 * unit * int(k) for k in words[1:]], -16.0
            continue
        start, end, name = float(words[0]), float(words[1]), words[2]
        found = NAME.fullmatch(name)
        if not heads or not (found or name.isdigit()) or end <= start or start < last - 0.005:
            raise ValueError(f"読めない行です (始まり 終わり 音名、時刻の順に。「拍」の下では「小節」も要ります): {line}")
        pitch = int(name) if name.isdigit() else SCALE.index(found[1]) + {"#": 1, "b": -1, "": 0}[found[2]] + 12 * (int(found[3]) + 1)
        out += [(round(head + start * unit, 4), round(head + end * unit, 4), f"{pitch}\t1") for head in heads]
        last = end
    out.sort()
    if any(b[0] < a[1] - 0.005 for a, b in zip(out, out[1:])):
        raise ValueError("書いた旋律どうしが重なっています。小節の番号を確かめてください")
    return out


def replaced(rows: Sequence[Row], new: Sequence[Row], gap: float = 1.0) -> List[Row]:
    """new の音が続いている範囲の採譜を、new に置きかえる。範囲に頭だけ、または尻だけかかる音は、範囲の外の分を残す。"""
    spans: List[List[float]] = []
    for start, end, _ in new:
        if spans and start - spans[-1][1] <= gap:
            spans[-1][1] = end
        else:
            spans.append([start, end])
    out: List[Row] = list(new)
    for start, end, rest in rows:
        for a, b in spans:
            if a - 0.02 <= start < b - 0.02:
                start = b if end > b + 0.1 else end                    # 範囲の終わりからはみ出す分だけ残す
            elif start < a < end:
                end = a
        if end - start > 0.02:
            out.append((start, end, rest))
    return sorted(out)


def read(lab: Path) -> List[Row]:
    rows = (line.split("\t", 2) for line in lab.read_text(encoding="utf-8").splitlines() if line.strip())
    return [(float(a), float(b), rest) for a, b, rest in rows]


def write(lab: Path, rows: Sequence[Row]) -> None:
    part = lab.with_name(lab.name + ".part")
    part.write_text("".join(f"{s}\t{e}\t{rest}\n" for s, e, rest in rows), encoding="utf-8", newline="\n")
    part.replace(lab)


def hold(lab: Path, on: bool) -> None:
    """曲のぜんぶで、同じ高さの短い音の続きを長い音にまとめる (on)、まとめる前に戻す (off)。アプリの画面から使う。ほかの所を手で直してあれば、それは残る。"""
    apart = lab.with_name(APART)
    if on and not apart.exists():
        rows = read(lab)
        shutil.copyfile(lab, apart)
        write(lab, joined(rows, [(0.0, math.inf)]))
    elif not on and apart.exists():
        apart.replace(lab)


def main() -> None:
    import hear
    ap = argparse.ArgumentParser()
    ap.add_argument("song", type=Path)
    ap.add_argument("--in", dest="places", nargs=2, type=float, action="append", default=[], metavar=("始まり秒", "終わり秒"))
    ap.add_argument("--hold", nargs=2, type=float, action="append", default=[], metavar=("始まり秒", "終わり秒"))
    ap.add_argument("--lift", nargs=2, type=float, action="append", default=[], metavar=("始まり秒", "終わり秒"))
    ap.add_argument("--drop", nargs=2, type=float, action="append", default=[], metavar=("始まり秒", "終わり秒"))
    ap.add_argument("--cut", nargs=2, type=float, action="append", default=[], metavar=("始まり秒", "終わり秒"))
    ap.add_argument("--short", type=float, default=SHORT)
    ap.add_argument("--with", dest="new", type=Path, help="置きかえる旋律を書いたファイル")
    ap.add_argument("--undo", action="store_true")
    a = ap.parse_args()
    lab = hear.lead_heard(a.song)
    kept = lab.with_name(KEPT)
    if not lab.exists():
        raise SystemExit("まだ採譜していません。先に hear.py <曲> split read")
    if a.undo == bool(a.places or a.hold or a.lift or a.drop or a.cut or a.new):
        raise SystemExit("--in・--hold・--lift・--drop・--cut・--with で範囲を渡すか、--undo で戻す")
    if not kept.exists():
        shutil.copyfile(lab, kept)
    before = read(kept)                  # いつも、はじめの採譜から直す (2 度かけても同じ)
    after = before if a.undo else lifted(lifted(merged(joined(without(before, a.cut), a.hold), a.places, a.short), a.lift), a.drop, -12)
    if a.new:
        after = replaced(after, written(a.new.read_text(encoding="utf-8")))
    write(lab, after)
    lab.with_name(APART).unlink(missing_ok=True)                      # はじめの採譜から直したので、画面でまとめた分は、もう入っていない
    print(f"主旋律 {len(before)} 音 → {len(after)} 音: {lab}")


if __name__ == "__main__":
    main()
