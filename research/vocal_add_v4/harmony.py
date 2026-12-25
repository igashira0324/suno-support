"""サビの下ハモ (上ハモ) の譜面を作る。CPU だけ、10 秒ほど。

    server/venv harmony.py ov_xxxxxxxx --score vc_compose --name harm_low [--side low|high] [--kinds chorus] [--beside もう 1 つのパートの楽譜]

主旋律の 1 音ごとに、調の音の中から 3 度・4 度・6 度離れた音を選ぶ。決め方は動的計画法:
  - 伴奏で実際に鳴っている音に乗る。半音隣だけが強く鳴っている音は、濁るので避ける (元のインストの音を直接測る)
  - 3 度をいちばん好み、4〜6 度は伴奏に合わせるときだけ。どれも濁るときは、主旋律の 1 オクターブ下
  - 隣の音へなるべく滑らかに動く
  - --beside を渡すと、そのパート (先に決めた下ハモなど) との響きも見る。別々に決めると、上と下が短 7 度や増 4 度になる音が 1 割ほど出た
  - 主旋律が低い曲 (まん中の高さが LOW_TUNE より下) では、下ハモは出せない低さになる。そのときは下ハモも主旋律の上に付け、--beside の上ハモはさらにその上に置く
歌詞・時刻は主旋律と同じ。出力: v3 の work/fs_<ov_…>/<name>/score.json (sing_guide.py がそのまま歌わせる)
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = ROOT / "research" / "vocal_add_v3"
sys.path[:0] = [str(ROOT / "server"), str(V3), str(HERE)]

# 主旋律との間隔 (半音) ごとの好み。2 度・増 4 度・7 度は使わない
TASTE = {3: 0.0, 4: 0.0, 5: 0.4, 8: 0.6, 9: 0.6, 7: 0.8, 12: 1.2}
# 上ハモと下ハモの間隔 (オクターブを除いた半音) ごとの濁り
CLASH = {1: 2.0, 11: 1.2, 2: 1.0, 6: 0.7, 10: 0.6}
LOWEST = 55                                      # これより低い音は歌わせない
LOW_TUNE = 64


class Heard:
    """元のインストで、その 16 分にどの音名が鳴っているか。いちばん強い音名との差 (dB)。"""

    def __init__(self, plan: dict, end: float, late: float):
        import piano_level
        from follow_lead import Grid
        self.grid, self.late, self.first = Grid(plan), late, -16
        units = np.arange(self.first, self.grid.index(end) + 16)
        level, _ = piano_level.measure(Path(plan["instrumental"]), np.array([self.grid.when(int(u)) + late for u in units]))
        name = np.stack([level[:, [q for q in range(level.shape[1]) if (q + piano_level.LOW) % 12 == c]].max(1) for c in range(12)], 1)
        self.level = name - name.max(1, keepdims=True)

    def look(self, note: dict, pitch: int) -> tuple:
        """(その音が鳴っている時間の割合, 半音隣だけが強く鳴っている時間の割合)"""
        a, b = (self.grid.index(note[k] - self.late) - self.first for k in ("start", "end"))
        x = self.level[a:max(b, a + 1)]
        me, near = x[:, pitch % 12], np.maximum(x[:, (pitch + 1) % 12], x[:, (pitch - 1) % 12])
        return float((me >= -12).mean()), float(((near >= -10) & (near > me + 3)).mean())


def second_voice(notes: list, section: dict, family: int, side: str, heard, other: dict = {}) -> list:
    """notes と同じ長さの、ハモリの高さの列。heard.look(音符, 高さ) → (鳴っている割合, 濁る割合)。other = {(行, 始まり): もう 1 つのパートの高さ}"""
    from compose_song import MAJOR
    scale = {(family + section["transpose"] + d) % 12 for d in MAJOR}
    sign = -1 if side == "low" else 1
    table = []
    for n in notes:
        weight, row = min(1.0, (n["end"] - n["start"]) / 0.3), {}
        for gap, taste in TASTE.items():
            p = n["pitch"] + sign * gap
            if gap != 12 and (p % 12 not in scale or p < LOWEST):
                continue
            there, rub = heard.look(n, p)
            beside = other.get((n.get("line"), n["start"]))
            row[p] = taste + weight * (0.9 * (1 - there) + 2.0 * rub + (0.0 if not beside else 1.5 if p == beside else CLASH.get(abs(p - beside) % 12, 0.0)))
        table.append(row)
    best = [{p: (c, None) for p, c in table[0].items()}]
    for before, row, a, b in zip(table, table[1:], notes, notes[1:]):
        joined = b["start"] - a["end"] < 0.25
        now = {}
        for p, c in row.items():
            q = min(best[-1], key=lambda q: best[-1][q][0] + (0.09 * abs(p - q) + 0.5 * max(0, abs(p - q) - 5)) * joined)
            now[p] = (c + best[-1][q][0] + (0.09 * abs(p - q) + 0.5 * max(0, abs(p - q) - 5)) * joined, q)
        best.append(now)
    p = min(best[-1], key=lambda x: best[-1][x][0])
    out = [p]
    for row in reversed(best[1:]):
        p = row[p][1]
        out.append(p)
    return out[::-1]


def main(given: list = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--score", default="vc_compose")
    ap.add_argument("--name", required=True)
    ap.add_argument("--side", default="low", choices=["low", "high"])
    ap.add_argument("--kinds", nargs="+", default=["chorus"])
    ap.add_argument("--sections", nargs="*", type=int, help="作る区間の番号 (1 から)。渡すと --kinds は見ない")
    ap.add_argument("--late", type=float, help="follow_lead.py に渡したのと同じ値。省くと song.json の値")
    ap.add_argument("--beside", help="先に決めた、もう 1 つのパートの楽譜の名前")
    a = ap.parse_args(given)
    plan = json.loads((V3 / "work" / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    score = json.loads((V3 / "work" / f"fs_{a.task}" / a.score / "score.json").read_text(encoding="utf-8"))
    from follow_lead import song_of
    heard = Heard(plan, max(n["end"] for sec in score["sections"] for n in sec["notes"]), song_of(a.task)["late"] if a.late is None else a.late)
    other = {}
    if a.beside:
        near = json.loads((V3 / "work" / f"fs_{a.task}" / a.beside / "score.json").read_text(encoding="utf-8"))
        other = {(n["line"], n["start"]): n["pitch"] for sec in near["sections"] for n in sec["notes"]}
    kept, wanted = [], [(sec, section) for sec, section in zip(score["sections"], plan["sections"]) if ((sec["section"] in a.sections) if a.sections else (section["kind"] in a.kinds))]
    if a.side == "low" and np.median([n["pitch"] for sec, _ in wanted for n in sec["notes"]]) < LOW_TUNE:
        print("主旋律が低いので、このパートも主旋律の上に付けます")
        a.side = "high"
    for sec, section in wanted:
        sec = copy.deepcopy(sec)
        pitches = second_voice(sec["notes"], section, plan["family"], a.side, heard, other)
        gaps, length = [abs(p - n["pitch"]) for p, n in zip(pitches, sec["notes"])], [n["end"] - n["start"] for n in sec["notes"]]
        there, rub = np.average([heard.look(n, p) for p, n in zip(pitches, sec["notes"])], axis=0, weights=length)
        both = [abs(p - other[(n["line"], n["start"])]) % 12 in CLASH for p, n in zip(pitches, sec["notes"]) if (n["line"], n["start"]) in other]
        for p, n in zip(pitches, sec["notes"]):
            n["pitch"] = p
        sec["label"] = section["label"]
        kept.append(sec)
        share = lambda *g: sum(x in g for x in gaps) / len(gaps)  # noqa: E731
        print(f"{section['label']} +{section['transpose']}: 高さ {min(pitches)}〜{max(pitches)}  3 度 {share(3, 4):.0%} 4 度 {share(5):.0%} 5〜6 度 {share(7, 8, 9):.0%} "
              f"オクターブ {share(12):.0%}  伴奏で鳴っている音に乗る時間 {there:.0%}  半音で濁る時間 {rub:.0%}" + (f"  もう 1 つのパートと濁る音 {np.mean(both):.0%}" if both else ""))
    out = V3 / "work" / f"fs_{a.task}" / a.name
    out.mkdir(parents=True, exist_ok=True)
    (out / "score.json").write_text(json.dumps({**score, "sections": kept}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
