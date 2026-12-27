"""歌の区切りを、実際の歌声で確かめる。言葉の途中で声が切れていないか、行と行のあいだで息を継げているか。CPU だけ。

    server/venv phrase_check.py ov_xxxxxxxx 名前 [名前 …] [--score lead7] [--list]

前の音と次の音の、どちらよりも 15 dB 以上静かな所を「切れ」とみなす (弱く歌い出した音は、切れではない)。
か・た・ぱ行は発音のために声が短く止まり、さ・は行は息の音だけになるので、その分 (STOP) は切れに数えない。
続けて歌う長さ = 息を継げる静けさ (BREATH) が、行や言葉の切れ目に出てくるまでの時間。人は 10 秒くらいで息を継ぐ。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import List, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
V3 = HERE.parent / "vocal_add_v3" / "work"
STOP = {**dict.fromkeys(("k", "ky", "t", "ty", "p", "py"), 0.10), **dict.fromkeys(("g", "gy", "d", "dy", "b", "by", "z", "j"), 0.08),
        **dict.fromkeys(("s", "sh", "h", "hy", "f", "ch", "ts"), 0.15)}
OTHER = 0.05                                     # それ以外の音 (母音・な行・ま行・ら行など) は、これより長く静かなら切れ
BREATH = 0.10                                    # 行のあいだは、これだけ静かな所があれば息を継げている
ROOM = 0.25                                      # 行のあいだに、これだけ休みのある楽譜なら、そこで息を継ぐつもり (秒)
LONG = 0.05                                      # 許す長さをこれ以上超えた切れは、はっきり聞こえる
FALL = 15.0


def loudness(y: np.ndarray, sr: int) -> np.ndarray:
    """5 ms ごとの音量 (dB、前後 5 ms の平均)。k 番目は k / 200 秒。44.1 kHz では 5 ms が半端なサンプル数になるので、時刻から位置を求める。"""
    total = np.r_[0.0, np.cumsum(np.asarray(y, np.float64) ** 2)]
    at = np.arange(int(len(y) / sr * 200)) / 200
    a, b = (np.clip(np.round((at + d) * sr).astype(int), 0, len(y)) for d in (-0.005, 0.005))
    return 10 * np.log10((total[b] - total[a]) / np.maximum(b - a, 1) + 1e-10)


def silence(e: np.ndarray, p: dict, n: dict) -> Tuple[float, float]:
    """音 p と次の音 n のあいだで、どちらの山よりも FALL dB 以上静かな所のうち、いちばん長く続く所 (始まり, 終わり) 秒。無ければ長さ 0。"""
    at = lambda t: int(t * 200)  # noqa: E731
    left, right = e[at(p["start"]):at(min(p["end"], n["start"])) + 1], e[at(n["start"]):at(n["end"])]      # 間奏のあとの歌い出しは、少し早く始まることがある。前の音の山と取り違えない
    if not len(left) or not len(right):
        return n["start"], n["start"]
    i, j = at(p["start"]) + int(np.argmax(left)), at(n["start"]) + int(np.argmax(right))
    low = np.r_[0, (e[i:j + 1] < min(e[i], e[j]) - FALL).astype(int), 0]
    edge = np.flatnonzero(np.diff(low))
    runs = sorted(zip(edge[::2], edge[1::2]), key=lambda r: r[1] - r[0])
    return ((i + runs[-1][0]) / 200, (i + runs[-1][1]) / 200) if runs else (n["start"], n["start"])


def inside_word(p: dict, n: dict) -> bool:
    """p から n へ、言葉の途中で続いているか (っ のつまりは除く)。"""
    return p["line"] == n["line"] and not p["word_end"] and "っ" not in (p["kana"], n["kana"]) and "cl" not in p["phonemes"]


def allowed(n: dict) -> float:
    return STOP.get(n["phonemes"][0], OTHER)


def study(path: Path, score: dict) -> dict:
    import soundfile as sf
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    e = loudness(y.mean(1), sr)
    inside, lines = 0, 0
    cut: List[tuple] = []
    long: List[tuple] = []
    tight: List[tuple] = []
    notes = [n for s in score["sections"] for n in s["notes"]]
    runs, began = [], notes[0]["start"]
    for p, n in zip(notes, notes[1:]):
        a, b = silence(e, p, n)
        if b - a >= BREATH and (p["line"] != n["line"] or p["word_end"]):
            runs.append((round(float(a - began), 1), round(float(began), 1)))
            began = b
        if p["line"] != n["line"]:
            lines += 1
            if b - a < BREATH:
                tight.append((n["line"], round(n["start"], 1)))
        elif inside_word(p, n):
            inside += 1
            if b - a > allowed(n):
                cut.append((n["line"], p["kana"] + "|" + n["kana"], round(n["start"], 1), round(1000 * (b - a))))
                if b - a >= allowed(n) + LONG - 1e-6:
                    long.append(cut[-1])
    runs.append((round(float(notes[-1]["end"] - began), 1), round(float(began), 1)))
    return {"inside": inside, "cut": cut, "long": long, "lines": lines, "tight": tight, "runs": sorted(runs, reverse=True)}


def clear_breaks(path: Path, score: dict) -> Counter:
    """行ごとの、言葉の途中ではっきり切れた所の数。"""
    return Counter(line for line, *_ in study(path, score)["long"])


def breathless(path: Path, score: dict) -> Counter:
    """楽譜では休む (ROOM 秒以上) のに、息を継がずに次の行へ続けて歌った行 (前の行のほうを数える)。"""
    import soundfile as sf
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    e, notes, out = loudness(y.mean(1), sr), [n for s in score["sections"] for n in s["notes"]], Counter()
    for p, n in zip(notes, notes[1:]):
        if p["line"] != n["line"] and n["start"] - p["end"] >= ROOM:
            a, b = silence(e, p, n)
            out[p["line"]] += b - a < BREATH
    return out


def main() -> None:
    from follow_check import voice_path
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--score", default="", help="歌の楽譜 (v3 の版の名前)。省くと、その歌の隣にある score.json")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    for name in a.names:
        own = V3 / f"fs_{a.task}" / name / "score.json"
        score = json.loads((V3 / f"fs_{a.task}" / a.score / "score.json" if a.score else own).read_text(encoding="utf-8"))
        r = study(voice_path(a.task, name), score)
        print(f"{name:16s} 言葉の途中の切れ {len(r['cut']):2d} / {r['inside']} か所 (はっきり聞こえるもの {len(r['long'])})  息継ぎのない行間 {len(r['tight'])} / {r['lines']}  続けて歌う長さ 最長 {r['runs'][0][0]} 秒 ({r['runs'][0][1]} 秒から)")
        if a.list:
            print("    ", sorted(r["cut"], key=lambda x: -x[3])[:25], "\n     行間:", r["tight"])


if __name__ == "__main__":
    main()
