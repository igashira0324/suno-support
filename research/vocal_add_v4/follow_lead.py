"""インストの主旋律をそのまま歌う楽譜を作る (CPU、数秒)。新しい旋律は作らない。決めるのは、歌詞をどの音に乗せるかだけ。

    server/venv follow_lead.py ov_xxxxxxxx [--name lead] [--octave -12] [--late -0.034] [--lyrics 直した歌詞.txt]

先に、SheetSage2 で主旋律を採譜し (work/<ov_…>/_lead/sheetsage/)、伴奏からピアノだけを分けておく (--stem)。

1. 主旋律を整える
   - 16 分の飾り音は、前の音にまとめる (1 文字 0.14 秒では言葉が聞き取れない)
   - 同じ歌詞の繰り返し (サビなど) は、回ごとに採譜が少しずつ違う。食い違う音は、ピアノの音を直接測って (piano_level.py)
     本当に弾いている方を採り、文字の割り付けも毎回同じにする。その回だけ違う音を弾いている所は、それに従う
2. 歌詞を乗せる (1 文字ごとの歌い始めの位置を、動的計画法で選ぶ)。高さは必ず、その時に鳴っている主旋律の音
   - 歌い始めは主旋律の音の頭に合わせる。文字が多い所は、長い音を 8 分に割って同じ高さで言う
   - 文字が少ない所は 1 文字で複数の音を歌う (文節の終わりの文字を伸ばすのを好む)
   - 行の終わりは、フレーズが落ち着く長い音に置く。次の行は、そのあとの助走 (弱起) か小節の頭から始め、間に息を入れる
   - 文節の頭は、主旋律の音の頭に置く。のばしている音の途中で次の言葉を始めると、区切りがおかしく聞こえる
   - 歌詞の空白は、言葉の切れ目。前の文字をのばすか、短く息を入れてから次へ進む
出力: v3 の work/fs_<ov_…>/<name>/score.json (sing_guide.py がそのまま歌わせる)、
      work/<ov_…>/_lead/melody_checked.json (読み違いを直した主旋律。follow_check.py などが基準に使う)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from piano_level import sound_of  # noqa: E402

V3 = HERE.parent / "vocal_add_v3" / "work"
STEMS = HERE.parents[1] / "diffsinger" / "voicebanks" / "input_test" / "separation"
VOWELS = set("aiueo")
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
EARLY = 0.02                                     # 採譜の時刻は 8〜26 ms 早い
BEFORE = 16                                      # 区間の前の小節 (弱起) も歌い始めの候補にする
STOP = 0.13                                      # っ の長さ (秒)。前の音の終わりに入れる (短いと「はしって」が「はして」に聞こえる)


def lead_of(task: str, checked: bool = True) -> List[Tuple[float, float, int]]:
    """主旋律 [(始まり秒, 終わり秒, 高さ), …]。checked なら、ピアノの音で確かめて読み違いを直したもの (あれば)。そうでなければ採譜そのまま。"""
    fixed = HERE / "work" / task / "_lead" / "melody_checked.json"
    if checked and fixed.exists():
        return [(a, b, p) for a, b, p in json.loads(fixed.read_text(encoding="utf-8"))]
    rows = (HERE / "work" / task / "_lead" / "sheetsage" / "melody_instrumental.lab").read_text(encoding="utf-8").splitlines()
    return [(float(a), float(b), int(float(p))) for a, b, p in (r.split("\t")[:3] for r in rows if r.strip())]


class Grid:
    """曲全体の 16 分の番号。最初の区間の頭が 0。"""

    def __init__(self, plan: dict):
        self.unit = 60 / plan["tempo"] / 4
        self.zero = plan["sections"][0]["times"][0]
        self.known = {}
        self.first = []
        for sec in plan["sections"]:
            at = 16 * round((sec["times"][0] - self.zero) / (16 * self.unit))
            self.first.append(at)
            self.known.update({at + k: t for k, t in enumerate(sec["times"])})
        self.at = np.array(sorted(self.known))
        self.seconds = np.array([self.known[u] for u in self.at])

    def when(self, u: int) -> float:
        if u in self.known:
            return self.known[u]
        near = int(self.at[np.abs(self.at - u).argmin()])
        return self.known[near] + (u - near) * self.unit

    def index(self, t: float) -> int:
        near = int(np.abs(self.seconds - t).argmin())
        return int(self.at[near]) + int(round((t - self.seconds[near]) / self.unit))


def spread(lead: list, grid: Grid) -> List[Tuple[int, int, int]]:
    """主旋律を 16 分の番号に直す [(始まり, 終わり, 高さ), …]。16 分の飾り音は前の音にまとめる。"""
    out: List[Tuple[int, int, int]] = []
    for a, b, p in lead:
        u, v = grid.index(a + EARLY), grid.index(b + EARLY)
        if v <= u:
            continue
        if u % 2 and v - u == 1 and out and out[-1][1] == u:
            out[-1] = (out[-1][0], v, out[-1][2])
        else:
            out.append((u, v, p))
    return out


def corrected(raw: list, blocks: List[dict], grid: Grid, late: float) -> list:
    """採譜のうち、歌う区間の読み違いだけを直したもの。飾り音は、そのまま残す。"""
    line, starts = {}, set()
    for a, b, p in raw:
        u, v = grid.index(a + EARLY), grid.index(b + EARLY)
        starts.add(u)
        line.update({k: p for k in range(u, v)})
    folded = {k: p for u, v, p in spread(raw, grid) for k in range(u, v)}
    for b in blocks:
        heads = {b["at"] + h for h in b["strike"]}
        for u in range(b["at"], b["at"] + b["size"]):
            p = b["pitch"].get(u - b["at"])
            if p is not None and folded.get(u) != p + b["transpose"]:
                line[u] = p + b["transpose"]
            if u not in heads and line.get(u) == line.get(u - 1):
                starts.discard(u)                                             # 打ち直していない。前の音をのばしている
    out: List[list] = []
    for u in sorted(line):
        if out and out[-1][1] == u and out[-1][2] == line[u] and u not in starts:
            out[-1][1] = u + 1
        else:
            out.append([u, u + 1, line[u]])
    return [[round(grid.when(u) + late, 3), round(grid.when(v) + late, 3), p] for u, v, p in out]


def blocks_of(plan: dict, grid: Grid) -> List[dict]:
    """歌詞のかたまり。1 つの区間で同じ歌詞を 2 回歌うときは、2 つに分ける。"""
    out = []
    for number, (sec, at) in enumerate(zip(plan["sections"], grid.first)):
        first = {}
        for g in sec["groups"]:
            first.setdefault(g["line"], g["bar"] * 16)
        texts, half = [ln["text"] for ln in sec["lines"]], len(sec["lines"]) // 2
        twice = half and texts[:half] == texts[half:]
        for k in range(2 if twice else 1):
            size = half if twice else len(texts)
            base = first[k * size]
            out.append({"section": number, "line": k * size, "lines": sec["lines"][k * size:(k + 1) * size], "at": at + base, "transpose": sec["transpose"],
                        "size": (len(sec["times"]) - 1) // (2 if twice else 1), "planned": [first[k * size + j] - base for j in range(size)]})
    return out


def pauses_of(text: str, morae: List[dict], phonemes_for) -> List[int]:
    """歌詞の空白のすぐあとの文字の番号。"""
    from svs_lyrics import to_kana, to_morae
    at, out = 0, []
    for chunk in text.split()[:-1]:
        at += len(to_morae(to_kana(chunk), phonemes_for))
        out.append(at)
    return [k for k in out if 0 < k < len(morae)]


def with_lyrics(plan: dict, text: str, voice) -> dict:
    """歌詞を差し替えた plan。区間の並びと行の数は変えられない (どの小節で歌うかは、前のまま)。"""
    import copy
    from overlay_sections import _blocks
    from resing import word_ends
    from svs_lyrics import parse_lyrics
    plan, blocks = copy.deepcopy(plan), [b for b in _blocks(text) if b["lines"]]
    want = [len({g["line"] for g in s["groups"]}) for s in plan["sections"]]
    rows = [b["lines"] * (n // max(1, len(b["lines"]))) for b, n in zip(blocks, want)]
    if len(blocks) != len(want) or [len(r) for r in rows] != want:
        raise SystemExit(f"区間と行の数が合いません (歌詞 {[len(b['lines']) for b in blocks]}、曲 {want})")
    for sec, texts in zip(plan["sections"], rows):
        sec["lines"] = [{"text": t, "morae": [{"kana": m.kana, "phonemes": list(m.phonemes)} for m in ms], "ends": word_ends(t, len(ms), voice.phonemes_for)}
                        for t, ms in zip(texts, parse_lyrics("\n".join(texts), voice.phonemes_for))]
    return plan


def own_notes(m: dict, notes: list) -> List[Tuple[int, int, int]]:
    """そのかたまりの中の主旋律。番号と高さは、かたまりの頭・移調なしに直したもの。"""
    return [(u - m["at"], v - m["at"], p - m["transpose"]) for u, v, p in notes if -BEFORE <= u - m["at"] < m["size"] + 4]


def agree(members: List[dict], notes: list, sound) -> Tuple[Dict[int, int], set]:
    """同じ歌詞のかたまりどうしで、旋律をそろえる。返すのは 16 分ごとの高さと、音の頭。

    どれかの回の採譜にある音を全部候補にして、全部の回の実際の音で確かめる。
      - どの回も「ここで何かを弾き始める」と読んでいる所は、いちばん確かな高さを採る
      - 一部の回だけがそう読んでいる所は、本当に弾き始めたとき (平均の立ち上がり 6 dB 以上) だけ採る。違えば、前の音をのばしている
    かたまりの前の小節 (弱起) は、回によって弾いているものが違う。半分以上の回にある音の頭だけを目安に使う (高さは as_played が回ごとに決める)
    """
    own = [own_notes(m, notes) for m in members]
    rest = [set(range(-BEFORE, m["size"] + 4)) - {k for u, v, _ in row for k in range(u, v)} for m, row in zip(members, own)]
    one: Dict[int, int] = {}
    strike, now = set(), None
    for u in range(-BEFORE, members[0]["size"] + 4):
        claims = [p for row in own for x, _, p in row if x == u]
        if claims:
            def sure(p: int) -> Tuple[float, float, float]:
                rise, gap = np.mean([sound.look(m["at"] + u, p + m["transpose"]) for m in members], axis=0)
                return float(np.clip(rise, -12, 12) + 1.5 * gap + 6 * claims.count(p) / len(members)), float(rise), float(gap)
            p = max(set(claims), key=lambda q: sure(q)[0])
            if u < 0:
                p, real = max(set(claims), key=claims.count), len(claims) * 2 >= len(members)
            else:
                real = len(claims) == len(members) or (sure(p)[1] >= 6 and sure(p)[2] >= -6)
            if real:
                now = p
                strike.add(u)
        if now is not None and any(u not in r for r in rest):
            one[u] = now
        else:
            now = None
    return one, strike


def as_played(m: dict, one: Dict[int, int], strike: set, notes: list, sound) -> Dict[int, int]:
    """その回だけ違う音をはっきり弾いている所は、その音にする (そろえた高さは鳴っていない、採譜の高さは弾き始めている)。
    かたまりの前の小節 (弱起) は、その回に弾いている音に従う。何も弾いていない (伴奏が静まる) 所は、ほかの回と同じ弱起にする。"""
    out, own = dict(one), {u: p for u, _, p in own_notes(m, notes)}
    for u, v, p in own_notes(m, notes):
        rise, gap = sound.look(m["at"] + u, p + m["transpose"])
        if u < 0 and (rise >= 6 or gap >= -4):
            out.update({k: p for k in range(u, min(v, 0))})
    heads = sorted(strike)
    for u, after in zip(heads, heads[1:] + [m["size"] + 4]):
        q = own.get(u)
        if u < 0 or q is None or u not in one or q == one[u]:
            continue
        (rise, gap), (_, other) = (sound.look(m["at"] + u, p + m["transpose"]) for p in (q, one[u]))
        if rise >= 6 and gap >= -3 and other <= gap - 8:
            out.update({k: q for k in range(u, after) if k in one})
    return out


def syllables(lines: List[dict]) -> List[dict]:
    """歌う単位。っ は前の文字に付ける。
    word = 文節の頭 (行の頭は除く)、pause = 歌詞の空白のあと、same = 前の文字と同じ母音だけの文字 (間を置かないと、つながって聞こえる)"""
    out = []
    for li, ln in enumerate(lines):
        for k, m in enumerate(ln["morae"]):
            if m["kana"] == "っ" and out and out[-1]["line"] == li:
                out[-1]["stop"], out[-1]["end"] = m, bool(ln["ends"][k])
                continue
            first, before = not any(s["line"] == li for s in out), out[-1] if out else None
            out.append({"line": li, "first": first, "kana": m["kana"], "phonemes": m["phonemes"], "end": bool(ln["ends"][k]), "stop": None,
                        "word": not first and before["end"], "pause": not first and k in ln.get("pauses", ()),
                        "same": not first and len(m["phonemes"]) == 1 and before["phonemes"][-1] == m["phonemes"][0] and before["end"]})
    return out


def place(units: List[dict], pitch: Dict[int, int], head: set, planned: List[int], low: int, high: int, free: bool = False,
          pin: Optional[Dict[int, int]] = None) -> Tuple[float, List[Tuple[int, int]]]:
    """1 かたまりぶん。返すのは (点, [(始まり, 終わり), …])。low〜high の外では歌わない。小さい点ほど良い。
    free = このあとしばらく歌がないので、最後の音は high を越えてのばしてよい。pin = 歌い始めを決め打ちする文字 {何文字目: 16 分の番号}"""
    grid = [u for u in sorted(pitch) if low <= u < high]
    heads = sorted(head)
    here = {u: max((h for h in heads if h <= u), default=u) for u in grid}                 # その時に鳴っている音の頭
    after = {u: min([h for h in heads if h > u] + [max(pitch) + 1]) for u in grid}          # その次の音の頭
    until = {h: next(k for k in range(h, h + 99) if k not in pitch or (k > h and k in head)) for h in heads}   # その音の終わり
    goals = {h for h in heads if until[h] - h >= 5 or not any(k in pitch for k in (until[h], until[h] + 1))}    # フレーズが落ち着く長い音

    def onset(u: int, s: dict, rest: int) -> float:
        """文字の歌い始め。rest = その前の休み (16 分の数)。"""
        blur = 0.5 if s["same"] and not rest and pitch.get(u) == pitch.get(u - 1) else 0.0      # 「しろい いぬ」が、1 つの長い「い」に聞こえる
        if s["word"] and u in goals and here.get(u - 1) not in goals and not rest:
            blur += 0.6                                                        # フレーズが落ち着く音は、前の言葉の終わり。そこから次の言葉を始めない
        if u in head:
            return blur
        if (u - here[u]) % 2:
            return 1.6 + blur
        begins = 0.0 if not s["word"] else 0.5 if rest else 1.2                # 文節の頭は、音の頭に置く
        return begins + blur + (0.12 if after[u] - here[u] <= 4 else 0.40 if u % 4 else 0.25)      # 長い音を 8 分に割って言う。付点 4 分より長い音は、なるべく割らない

    def moves(u: int, v: int, end: bool) -> float:
        """1 文字のあいだに主旋律が打ち直す・動くことへの減点。隣の音へ滑るのは自然だが、跳ぶのは歌いにくい。"""
        cost = 0.0
        for h in heads:
            if u < h < v:
                step = abs(pitch.get(h, 0) - pitch.get(h - 1, 0))
                cost += (0.20 if end else 0.35) if step == 0 else (0.40 if end else 0.75) if step <= 2 else (0.90 if end else 1.10)
        return cost

    def held(s: dict, u: int, v: int) -> float:
        d = v - u
        cost = {1: 2.6, 2: 0.0, 3: 0.35, 4: 0.0, 5: 0.25, 6: 0.15, 7: 0.4, 8: 0.4}.get(d, 0.4 + 0.25 * (d - 8))
        if s["stop"]:
            cost += {1: 3.0, 2: 0.7, 3: 0.2}.get(d, 0.0)                      # っ の付く文字は、つまる間がいるので 4 分音符に
        elif d >= 4 and not s["end"]:
            whole = d == 4 and u in head and v == after[u]                    # 4 分音符 1 つに 1 文字なら、旋律どおり
            cost += 0.10 if whole else 0.50 * (d - 3)                         # それ以外で伸ばすのは、文節の終わりの文字 (「さかーなの」を避ける)
        if s["kana"] == "ん":
            cost += {1: -1.6, 2: 0.0}.get(d, 0.5 * (d - 2))
        return cost + moves(u, v, s["end"])

    def close(u: int, limit: int) -> Tuple[float, int]:
        """行の最後の文字の終わり。フレーズが落ち着く長い音で終える。"""
        stop = after[u]
        while stop - u < 4 and stop < limit - 1 and stop in after:
            stop = after[stop]                                                # 短い音で終わるなら、次の音まで伸ばす
        stop = min(stop, limit)
        d = stop - u
        if d < 2:
            return 9.0, stop
        if free and stop == high:
            return moves(u, stop, True), stop
        settled = any(here.get(k) in goals for k in range(u, stop))
        return {2: 0.9, 3: 0.5}.get(d, 0.0) + (0.0 if settled else 1.2) + moves(u, stop, True), stop

    def opening(li: int, u: int) -> float:
        """行の始まり。フレーズの切れ目 (長い音のあと、または予定の小節の頭) から入る。フレーズの途中や、落ち着く音そのものからは始めない。
        伴奏だけの所のあとの 1 行目は、前の節の終わりに割り込まない。"""
        late, before = u - planned[li], here.get(u - 1)
        fresh = late == 0 or before is None or before in goals
        cost = (0.06 if fresh else 0.20) * late if late > 0 else -(0.04 if fresh else 0.08) * late
        if u not in head:
            return cost + 1.0
        cost += (0.0 if fresh else 0.6) + (0.25 if u in goals and before is not None and before not in goals else 0.0)
        return cost + (0.6 if late < (-4 if li == 0 else -10) else 0.0)

    def parted(s: dict, p: int, u: int, pause: bool) -> List[Tuple[float, int]]:
        """言葉の切れ目。前の文字を 4 分音符以上のばすか、16 分 1〜2 つの息を入れる。返すのは [(点, 前の文字の終わり)]"""
        tight = {1: 2.0, 2: 1.0, 3: 0.5}
        ways = [(held(s, p, u) + tight.get(u - p, 0.0) * pause, u)]
        for gap in (1, 2) if pause else (1,):
            v = u - gap
            if v - p >= 2 and all(t in pitch for t in range(p, v)):
                ways.append((held(s, p, v) + 0.6 * tight.get(v - p, 0.0) * pause + (0.0 if here.get(v - 1) in goals else 0.15), v))
        return ways

    def skipped(u: int, v: int) -> float:
        """歌わずに飛ばした主旋律の音への減点。"""
        return min(0.5, 0.12 * sum(u <= h < v for h in heads))

    best: List[Dict[int, Tuple[float, Optional[int], int]]] = [dict() for _ in units]
    pin = pin or {}
    best[0] = {u: (opening(0, u), None, u) for u in grid if abs(u - planned[0]) <= 20 and pin.get(0, u) == u}
    for i in range(1, len(units)):
        s, back = units[i], units[i - 1]
        for u in grid:
            if pin.get(i, u) != u or (s["first"] and abs(u - planned[s["line"]]) > 20):
                continue
            pick = None
            for p, (c, _, _) in best[i - 1].items():
                if p >= u or (not s["first"] and u - p > 12):
                    continue
                if s["first"]:
                    if u - p < 3:
                        continue
                    extra, stop = min(close(p, u - 2), (close(p, u - 1)[0] + 0.7, close(p, u - 1)[1]))     # 息継ぎは 8 分 1 つ以上。16 分だと短い
                    extra += skipped(stop, u)
                else:
                    if any(t not in pitch for t in range(p, u)):
                        continue
                    ways = parted(back, p, u, s["pause"]) if s["pause"] or s["same"] else [(held(back, p, u), u)]
                    extra, stop = min((c1 + onset(u, s, u - v), v) for c1, v in ways)
                if pick is None or c + extra < pick[0]:
                    pick = (c + extra, p, stop)
            if pick:
                best[i][u] = (pick[0] + (opening(s["line"], u) if s["first"] else 0.0), pick[1], pick[2])
    ends = {u: best[-1][u][0] + close(u, high)[0] for u in best[-1]}
    if not ends:
        return float("inf"), []
    u = min(ends, key=ends.get)
    total, stop, out = ends[u], close(u, high)[1], []
    for row in reversed(best):
        out.append((u, stop))
        _, u, stop = row[u]
    return total, out[::-1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--name", default="lead")
    ap.add_argument("--octave", type=int, default=-12, help="主旋律から何半音ずらして歌うか")
    ap.add_argument("--late", type=float, default=0.0, help="歌い始めを後ろへずらす秒数 (負なら前へ)。plan.json の格子に対する、ピアノの打鍵のずれ")
    ap.add_argument("--stem", type=Path, help="ピアノだけの WAV")
    ap.add_argument("--lyrics", type=Path, help="歌詞を差し替える ([Verse 1] などの見出しと行の数は、元と同じにする)")
    a = ap.parse_args()
    plan = json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    sys.path.insert(0, str(HERE.parents[1] / "server"))
    from core.config import settings
    from diffsinger_engine import DiffSingerVoice
    voice = DiffSingerVoice(settings.diffsinger_voicebank_dir, settings.diffsinger_vocoder_path)
    voice._load_dictionary()
    if a.lyrics:
        plan = with_lyrics(plan, a.lyrics.read_text(encoding="utf-8"), voice)
    for sec in plan["sections"]:
        for ln in sec["lines"]:
            ln["pauses"] = pauses_of(ln["text"], ln["morae"], voice.phonemes_for)
    raw = lead_of(a.task, checked=False)
    grid = Grid(plan)
    notes = spread(raw, grid)
    blocks = blocks_of(plan, grid)
    first, last = blocks[0]["at"] - BEFORE, blocks[-1]["at"] + blocks[-1]["size"] + 8
    sound = sound_of(a.stem or next(STEMS.glob("*(Piano)*htdemucs_6s.wav")), HERE / "work" / a.task / "_lead" / "levels.npz",
                     np.array([grid.when(u) + a.late for u in range(first, last)]), first)
    groups: Dict[tuple, List[dict]] = {}
    for b in blocks:
        groups.setdefault(tuple(ln["text"] for ln in b["lines"]), []).append(b)
    print(f"採譜 {len(raw)} 音、歌詞のかたまり {len(blocks)} (同じ歌詞をまとめて {len(groups)})")

    # 何度も歌うかたまりから先に置く。続けて 2 回歌えるように、終わりは次の歌い始めより前にする
    for members in sorted(groups.values(), key=len, reverse=True):
        one, strike = agree(members, notes, sound)
        units, size = syllables(members[0]["lines"]), members[0]["size"]
        taken = [(b["at"] + b["got"][0][0], b["at"] + b["got"][-1][1]) for b in blocks if "got" in b]
        low = max([-BEFORE] + [e - m["at"] + 1 for m in members for s, e in taken if s < m["at"]])
        high = min([size] + [s - m["at"] - 1 for m in members for s, e in taken if s > m["at"]]
                   + [n["at"] + n["planned"][0] - m["at"] - 2 for m, n in zip(blocks, blocks[1:]) if any(m is x for x in members) and "got" not in n and n["at"] + n["planned"][0] - m["at"] - size < 2])
        again = any(m["at"] + size == n["at"] for m in members for n in members)
        free = all(n is None or n["at"] + n["planned"][0] - m["at"] - size >= 8 for m, n in zip(blocks, blocks[1:] + [None]) if any(m is x for x in members))
        if again:
            tries = [place(units, one, strike, members[0]["planned"], u, min(high, u + size - 1)) for u in range(low, 17)]
            tries = [t for t in tries if t[1] and t[1][-1][1] < t[1][0][0] + size]
        else:
            tries = [place(units, one, strike, members[0]["planned"], low, high, free and high == size)]
        cost, got = min(tries, key=lambda t: t[0])
        for m in members:
            m.update(got=got, units=units, strike=strike, pitch=as_played(m, one, strike, notes, sound), cost=cost)

    fixed = corrected(raw, blocks, grid, a.late)
    (HERE / "work" / a.task / "_lead" / "melody_checked.json").write_text(json.dumps(fixed), encoding="utf-8")
    # 区間の終わりで切れてしまう最後の音は、次の歌まで間があれば、合わせて付点 4 分までのばす。すぐ隣の音へ進む所なら、そこへ着いてからのばす
    lead = {k: p for u, v, p in notes for k in range(u, v)}
    for b, n in zip(blocks, blocks[1:] + [None]):
        (u, v), room = b["got"][-1], 10 ** 6 if n is None else n["at"] + n["got"][0][0] - b["at"] - b["got"][-1][1]
        if v == b["size"] and v - u < 6 and room >= 8:
            here, then = b["pitch"][v - 1], lead.get(b["at"] + v, 0) - b["transpose"]
            hold = then if abs(then - here) <= 2 else here
            b["got"], b["pitch"] = b["got"][:-1] + [(u, u + 6)], {**b["pitch"], **{k: hold for k in range(v, u + 6)}}

    sections = [{"section": k + 1, "label": s["label"], "start": s["start"], "end": s["end"], "notes": []} for k, s in enumerate(plan["sections"])]
    count = 0
    for b in blocks:
        label = plan["sections"][b["section"]]["label"]
        print(f"\n{label} (点 {b['cost']:.1f})")
        show: Dict[int, list] = {}
        for s, (u, v) in zip(b["units"], b["got"]):
            parts: List[list] = []
            for k in range(u, v):
                if not parts or b["pitch"][k] != parts[-1][2]:
                    parts.append([k, k + 1, b["pitch"][k]])
                else:
                    parts[-1][1] = k + 1
            vowel = next((p for p in reversed(s["phonemes"]) if p in VOWELS), s["phonemes"][-1])
            lid = (b["section"] + 1) * 100 + b["line"] + s["line"]
            rows = [{"start": round(grid.when(b["at"] + x) + a.late, 4), "end": round(grid.when(b["at"] + y) + a.late, 4), "pitch": p + b["transpose"] + a.octave,
                     "kana": s["kana"] if j == 0 else "ー", "phonemes": s["phonemes"] if j == 0 else [vowel], "mora": count, "line": lid, "word_end": False}
                    for j, (x, y, p) in enumerate(parts)]
            count += 1
            if s["stop"]:
                cut = round(rows[-1]["end"] - STOP, 4)
                rows.append({**rows[-1], "start": cut, "kana": "っ", "phonemes": s["stop"]["phonemes"], "mora": count})
                rows[-2]["end"] = cut
                count += 1
            rows[-1]["word_end"] = s["end"]
            sections[b["section"]]["notes"] += rows
            show.setdefault(s["line"], []).append((u, v, s, parts))
        for li, row in show.items():
            print(f"  小節 {row[0][0] / 16 + 1:5.2f}〜{row[-1][1] / 16 + 1:5.2f} | " + " ".join(
                s["kana"] + ("っ" if s["stop"] else "") + "~".join(f"{NAMES[p % 12]}{'' if y - x == 2 else y - x}" for x, y, p in parts) + ("/" if s["end"] else "")
                for _, _, s, parts in row))
    out = V3 / f"fs_{a.task}" / a.name
    out.mkdir(parents=True, exist_ok=True)
    (out / "score.json").write_text(json.dumps({"duration": plan["duration"], "tempo_beat_gap": 60 / plan["tempo"], "lyrics": [[ln["text"] for ln in s["lines"]] for s in plan["sections"]],
                                                "kana": [["".join(m["kana"] for m in ln["morae"]) for ln in s["lines"]] for s in plan["sections"]], "sections": sections}, ensure_ascii=False, indent=1), encoding="utf-8")
    every = [n for s in sections for n in s["notes"]]
    sung = [(n, grid.index((n["start"] - a.late) + 0.01 + k * grid.unit)) for n in every if n["kana"] != "っ" for k in range(max(1, round((n["end"] - n["start"]) / grid.unit)))]
    raw_pitch = {k: p for u, v, p in notes for k in range(u, v)}
    same = np.mean([raw_pitch.get(u, 0) + a.octave == n["pitch"] for n, u in sung])
    shortest = min(n["end"] - n["start"] for n in every if n["kana"] not in "ーっ")
    print(f"\n{len(every)} 音、高さ {min(n['pitch'] for n in every)}〜{max(n['pitch'] for n in every)}、いちばん短い文字 {shortest:.2f} 秒、"
          f"採譜そのままと同じ高さの時間 {same:.0%}")


if __name__ == "__main__":
    main()
