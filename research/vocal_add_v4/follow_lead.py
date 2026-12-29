"""インストの主旋律をそのまま歌う楽譜を作る (CPU、数秒)。新しい旋律は作らない。決めるのは、歌詞をどの音に乗せるかだけ。

    server/venv follow_lead.py <曲> [--name lead] [--rule words|loose] [--lyrics 直した歌詞.txt] [--octave -12] [--late -0.034]

先に hear.py で、主旋律の採譜 (work/<曲>/_lead/sheetsage/) と、曲ごとの設定 (song.json: 主旋律を弾いている楽器・打鍵のずれ・高さの幅) を作っておく。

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
   - 最後の 2 つは --rule words (版 5)。--rule loose (版 3・4) では、のばしている音の途中からも言葉を始める
3. 歌う高さを決める。主旋律のオクターブを、歌いやすい高さ (EASY) へ移す。1 つのフレーズの中では、なるべく変えない
出力: v3 の work/fs_<ov_…>/<name>/score.json (sing_guide.py がそのまま歌わせる)、
      work/<ov_…>/_lead/melody_checked.json (読み違いを直した主旋律。follow_check.py などが基準に使う)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
from lead_melody import LAB, lead_notes  # noqa: E402
from piano_level import sound_of  # noqa: E402

V3 = HERE.parent / "vocal_add_v3" / "work"
VOWELS = set("aiueo")
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
EARLY = 0.02                                     # 採譜の時刻は 8〜26 ms 早い
BEFORE = 16                                      # 区間の前の小節 (弱起) も歌い始めの候補にする
STOP = 0.13                                      # っ の長さ (秒)。前の音の終わりに入れる (短いと「はしって」が「はして」に聞こえる)
EASY, SAFE = (58, 75), (55, 78)                  # 歌いやすい高さと、出せる高さ (MIDI)
IN_REST = 0.75                                   # 主旋律の長い休みの中で歌うことの減点 (16 分 1 つごと)。早口 (16 分 1 つに 1 文字で 2.6) よりは軽い
LEAP = 7                                         # 1 文字のあいだに、これより大きく跳ぶ所は、近いほうのオクターブで歌う (半音)
QUICK, FLIP = 0.2, 10                            # これ (秒) より短い音からとなりの文字へ、これ (半音) 以上は跳べない。6 度 (8・9 半音) までは、速くても歌える
BREATH, RUN = 0.2, 6.0                           # 息継ぎは、これ (秒) より長く休む。8 分音符 1 つは、150 BPM を超えると足りない。続けて歌うのは、これ (秒) まで
DEEP = 0.3                                       # 1 行だけで RUN 秒を超える曲の息継ぎ (秒)。0.21 秒では息が入らず、3 行、19 秒続けて歌った (曲 8)
WINDED = 8.0                                     # flow で、1 行の中で息を継がずに歌い続けてよい長さ (秒)。人が楽に歌えるのは 10 秒ほどまでで、認められた版は 5.9 秒、ほかの曲も 7.3 秒まで
SAME_TUNE = 0.6                                  # くり返しの主旋律が、これだけ同じなら 1 つの旋律とみる (同じ曲の読み違いは 0.73 以上、違うふうに弾いている曲は 0.44 以下)


class Rule(NamedTuple):
    """歌詞の置き方の好み。数字は減点。"""
    words: bool                                  # 文節の頭を主旋律の音の頭にそろえ、歌詞の空白では息を入れる
    on_beat: float                               # 付点 4 分より長い音を、拍の頭で割って次の文字を言う
    again: float                                 # 文節の終わりの文字をのばしているあいだに、同じ高さを打ち直す
    whole: Optional[float]                       # 文節の途中の文字を、4 分音符 1 つにちょうど乗せる (None = 下の stretch と同じに数える)
    stretch: float                               # 文節の途中の文字を、付点 8 分より長くのばす (16 分 1 つごと)
    unsettled: float                             # 行を、フレーズが落ち着かない音で終える
    flow: bool = False                           # 歌をつなげる。長さを秒で数え、旋律を歌わずに飛ばさず、行の終わりを次の行の手前までのばす


RULES = {"words": Rule(True, 0.25, 0.20, 0.10, 0.50, 1.2), "loose": Rule(False, 0.40, 0.35, None, 0.30, 0.7), "flow": Rule(True, 0.25, 0.20, 0.05, 0.50, 1.2, True)}
USUAL = 0.125                                    # flow で、のばす長さを数える目盛り (秒)。120 BPM の 16 分。200 BPM の付点 4 分は 0.45 秒で、のばしすぎではない
ONE_NOTE = 0.65                                  # flow で、主旋律の 1 音にちょうど 1 文字を乗せるなら、のばしすぎと数えない長さ (秒)
SLOW = 0.5                                       # flow で、旋律のふつうの音がこれ (秒) より長い所では、下の 2 つの物差しで長さを数える (曲 11 の中間部は 0.72 秒)
SLOW_NOTE, SLOW_TICK = 2.1, 1 / 3                # ONE_NOTE と USUAL の代わりに使う長さ (ふつうの音の何倍か)。決まった秒数のままだと、旋律どおりに長い音へ 1 文字乗せるだけで減点になる
SKIP = 0.6                                       # flow で、行のあいだに歌わずに飛ばした主旋律の、1 音ごとの減点
SLIP = 0.2                                       # flow で、行の終わりの文字を、主旋律が次へ動いたあとも同じ高さでのばすこと (stays) の減点
MOMENT = 0.2                                     # これ (秒) より短い動きは、一瞬の滑りに聞こえる (stays)
GRACE, CLOSE = 0.15, 4                           # flow で、強い位置のこれ (秒) より短い音は、すぐあとの長い音への前打音とみる (graced)。高さの差は、これ (半音) まで
LATE = 0.6                                       # flow で、強い位置の音を過ぎてから、それより弱い所で次の言葉を始めることの減点 (息継ぎで飛ばした 1 音ごと。前の文字をのばして拍を過ぎ、弱い 16 分から始めるのも同じ)。遅れて入ったように聞こえる
AHEAD = 1.6                                      # flow で、旋律が次の音へ移る 16 分 1 つ前に、次の文字を始めることの減点 (付点 8 分の続く節回しを、8 分に均して歌わない。曲 17)
JOIN = 0.15                                      # flow で、息を継がない行のあいだを、16 分 1 つ詰めるごとの減点
HOLD, REACH = 2.2, 1.2                           # flow で、しばらく歌の無い所の前の、最後の文字の長さ (秒)。主旋律が同じ高さを打ち直すあいだは HOLD まで、違う音へ進む所では REACH まで


def song_of(task: str) -> dict:
    """曲ごとの設定 (hear.py choose が測ったもの)。"""
    path = HERE / "work" / task / "_lead" / "song.json"
    if not path.exists():
        raise SystemExit(f"{path} がありません。先に hear.py {task} choose を実行してください")
    return json.loads(path.read_text(encoding="utf-8"))


def lead_of(task: str, checked: bool = True) -> List[Tuple[float, float, int]]:
    """主旋律 [(始まり秒, 終わり秒, 高さ), …]。checked なら、ピアノの音で確かめて読み違いを直したもの (あれば)。そうでなければ採譜そのまま。"""
    fixed = HERE / "work" / task / "_lead" / "melody_checked.json"
    if checked and fixed.exists():
        return [(a, b, p) for a, b, p in json.loads(fixed.read_text(encoding="utf-8"))]
    return lead_notes(HERE / "work" / task / "_lead" / "sheetsage" / LAB)


class Grid:
    """曲全体の 16 分の番号。最初の区間の頭が 0。区間の頭の番号は、小節の番号から決める (時間から決めると、途中でテンポの変わる曲で、区間どうしが重なる)。"""

    def __init__(self, plan: dict):
        self.unit = 60 / plan["tempo"] / 4
        self.known = {}
        self.first = []
        for sec in plan["sections"]:
            at = 16 * (sec["bar"] - plan["sections"][0]["bar"])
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


def bridged(pitch: Dict[int, int], most: int) -> Dict[int, int]:
    """most (16 分の数) までの短い休みは、前の音をのばしてつなぐ。歯切れよく弾いた旋律も、歌では言葉がつながる。"""
    out, known = dict(pitch), sorted(pitch)
    for u, v in zip(known, known[1:]):
        if 1 < v - u <= most + 1:
            out.update({k: pitch[u] for k in range(u + 1, v)})
    return out


def strain(p: int) -> float:
    """その高さの歌いにくさ。"""
    return 0.3 * max(0, EASY[0] - p, p - EASY[1]) + 3.0 * max(0, SAFE[0] - p, p - SAFE[1])


def registers(rows: List[list]) -> List[List[int]]:
    """主旋律を何オクターブ移して歌うか。rows = かたまりごとの [(長さ (秒), 行, [回ごとの高さ], 文字の始まりか)]。返すのは、同じ並びの、音ごとの移し方 (半音)。
    高さは、文字の中の跳躍をならした (folded) あとのもの。行の終わりに楽器が駆け上がる 1 音のために、行ごと 1 オクターブ下げない (曲 10)。

    曲全体を同じだけ移すのが基本。音域の広い旋律で、それだと出せない高さが残るときは、行の変わり目で移し方を替える (行の途中では、よほどのことがなければ替えない)。
    速い旋律では、採譜が 1 音ごとにオクターブを行き来することがある (曲 4 の連打は、0.17 秒ごとにファ4・ファ5・ファ5・ファ4)。そこだけは行の途中でも替えて、となりの文字に近い高さで歌う (1 文字の中の跳躍は gentle が受け持つ)。"""
    ways = (-36, -24, -12, 0, 12)
    cost = lambda length, ps, s: min(1.0, length / 0.3) * sum(strain(p + s) for p in ps) / len(ps)  # noqa: E731

    def turn(a: tuple, b: tuple, r: int, s: int) -> float:
        """音 a を r、次の音 b を s だけ移すときの、つなぎ目の点。"""
        if a[1] != b[1]:
            return 2.5 * abs(r - s) / 12
        if min(a[0], b[0]) >= QUICK or not b[3]:
            return 6.0 * (r != s)
        steps = [(abs(q - p), abs(q + s - p - r)) for p, q in zip(a[2], b[2])]                  # (書かれた動き, 歌う動き)
        return sum(8.0 * (sung >= FLIP) + (0.0 if r == s else 1.0 if sung <= LEAP < written else 6.0) for written, sung in steps) / len(steps)

    whole = min(ways, key=lambda s: (sum(cost(x[0], x[2], s) for row in rows for x in row), abs(s + 12)))
    if not any(cost(x[0], x[2], whole) for row in rows for x in row) and not any(turn(a, b, whole, whole) for row in rows for a, b in zip(row, row[1:])):
        return [[whole] * len(row) for row in rows]
    out = []
    for row in rows:
        best, back = {s: cost(row[0][0], row[0][2], s) + 0.5 * (s != whole) for s in ways}, []
        for a, b in zip(row, row[1:]):
            now, step = {}, {}
            for s in ways:
                q = min(ways, key=lambda r: best[r] + turn(a, b, r, s))
                now[s], step[s] = best[q] + turn(a, b, q, s) + cost(b[0], b[2], s), q
            best, back = now, back + [step]
        s = min(best, key=best.get)
        way = [s]
        for step in reversed(back):
            s = step[s]
            way.append(s)
        out.append(way[::-1])
    return out


def folded(parts: List[list], low: int = SAFE[0], high: int = SAFE[1]) -> List[int]:
    """1 文字の中の音 [[始まり, 終わり, 高さ], …] の高さを、いちばん長い音に近いほうから順に、LEAP より大きく跳ばないオクターブへ移したもの。low〜high の外には移さない。"""
    out = [p for _, _, p in parts]
    home = max(range(len(parts)), key=lambda j: parts[j][1] - parts[j][0])
    for way in (range(home + 1, len(parts)), range(home - 1, -1, -1)):
        near = out[home]
        for j in way:
            there = out[j] - 12 * round((out[j] - near) / 12)
            if abs(out[j] - near) > LEAP and low <= there <= high:
                out[j] = there
            near = out[j]
    return out


def gentle(parts: List[list]) -> List[list]:
    """1 文字のあいだに歌う高さ。parts = [[始まり, 終わり, 歌う高さ], …]。
    楽器は 1 オクターブの跳躍も 16 分で弾くが、1 文字の途中で、人はそうは歌えない (歌い直した声も、8 本とも同じ所で裏返った)。跳躍をならし (folded)、同じ高さになった音は、つないで 1 つにする。"""
    out: List[list] = []
    for (x, y, _), p in zip(parts, folded(parts)):
        if out and out[-1][2] == p:
            out[-1][1] = y
        else:
            out.append([x, y, p])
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
        heads, up = {b["at"] + h for h in b["strike"]}, b["transpose"] + b["lift"]
        for u in range(b["at"], b["at"] + b["size"]):
            p = b["pitch"].get(u - b["at"])
            if p is not None and u in folded and folded[u] != p + up:         # 休みをつないだ所は、書き足さない
                line[u] = p + up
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
            first.setdefault(g["line"], round(g["bar"] * 16))
        texts, half = [ln["text"] for ln in sec["lines"]], len(sec["lines"]) // 2
        twice = half and texts[:half] == texts[half:]
        for k in range(2 if twice else 1):
            size = half if twice else len(texts)
            base = first[k * size]
            out.append({"section": number, "line": k * size, "lines": sec["lines"][k * size:(k + 1) * size], "at": at + base, "transpose": sec["transpose"], "lift": 0,
                        "size": (len(sec["times"]) - 1) // (2 if twice else 1), "planned": [first[k * size + j] - base for j in range(size)]})
    return out


def rounds(plan: dict) -> List[Tuple[str, float, float]]:
    """歌うかたまりごとの (見出し, 始まり秒, 終わり秒)。同じ歌詞を続けて 2 回歌う区間は、1 回ずつに分ける。"""
    grid = Grid(plan)
    return [(plan["sections"][b["section"]]["label"], grid.when(b["at"]), grid.when(b["at"] + b["size"])) for b in blocks_of(plan, grid)]


def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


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
    return [(u - m["at"], v - m["at"], p - m["transpose"] - m["lift"]) for u, v, p in notes if -BEFORE <= u - m["at"] < m["size"] + 4]


def alike(x: dict, y: dict, notes: list) -> float:
    """2 つのかたまりの主旋律が、どれだけ同じか。どちらかが鳴っている時間のうち、同じ音名の割合 (オクターブのちがいは見ない)。"""
    a, b = ({k: p for u, v, p in own_notes(m, notes) for k in range(max(0, u), min(v, m["size"]))} for m in (x, y))
    return sum((a[k] - b[k]) % 12 == 0 for k in a if k in b) / max(1, len(a.keys() | b.keys()))


def words_of(block: dict) -> List[str]:
    return [ln["text"] for ln in block["lines"]]


def same_songs(blocks: List[dict], notes: list) -> List[List[dict]]:
    """同じ歌詞で、主旋律も同じ回をまとめる。くり返しで旋律を変えて弾いている曲では、その回だけの旋律をなぞる。"""
    groups: List[List[dict]] = []
    for b in blocks:
        home = next((g for g in groups if words_of(g[0]) == words_of(b) and alike(g[0], b, notes) >= SAME_TUNE), None)
        groups.append([b]) if home is None else home.append(b)
    return groups


def same_keys(blocks: List[dict], notes: list) -> None:
    """同じ歌詞の回で、書かれた調だけが違い、鳴っている主旋律は同じとき (和音から調を読み違えた) は、はじめの回の調で読む。そうしないと、同じ旋律なのに、回ごとに別の置き方になる。"""
    for k, b in enumerate(blocks):
        first = next((x for x in blocks[:k] if words_of(x) == words_of(b)), None)
        if first and first["transpose"] != b["transpose"] and alike(first, b, notes) < SAME_TUNE <= alike(first, {**b, "transpose": first["transpose"]}, notes):
            b["transpose"] = first["transpose"]


def level_out(members: List[dict], notes: list) -> None:
    """同じ歌詞を、回によってオクターブを変えて弾いている曲がある (最後のサビだけ 1 オクターブ上など)。いちばん多い高さを基準に、違いを m["lift"] に書く。
    歌は、どの回も同じ高さで歌う。"""
    rows = [{k: p for u, v, p in own_notes(m, notes) for k in range(u, v)} for m in members]
    gap = lambda x, y: [x[k] - y[k] for k in x if k in y and (x[k] - y[k]) % 12 == 0]  # noqa: E731
    far = lambda x, y: 12 * round(float(np.median(gap(x, y))) / 12) if gap(x, y) else 0  # noqa: E731
    lifts = [far(x, rows[0]) for x in rows]
    usual = max(lifts, key=lifts.count)
    for m, up in zip(members, lifts):
        m["lift"] = up - usual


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
                rise, gap = np.mean([sound.look(m["at"] + u, p + m["transpose"] + m["lift"]) for m in members], axis=0)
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


def graced(one: Dict[int, int], strike: Set[int], unit: float) -> Set[int]:
    """歌い始めに使う音の頭。8 分の位置の短い音 (16 分 1 つ) のすぐあとに、弱い 16 分から長い音が続くときは、2 つで 1 つの音とみて、短い音の頭だけを残す。
    短すぎて 1 文字は乗らないので、そのままだと、短い音を息継ぎに使って、言葉を弱い 16 分から始めてしまう。節回しの頭に歌が無く、16 分 1 つ遅れて入るので、
    音程が合っていてもリズムがずれて聞こえる (曲 15 のサビの、どの行の 2 つ目の言葉も)。人は、短い音から歌い始めて、次の音へすべる。"""
    if unit >= GRACE:
        return strike
    return strike - {u + 1 for u in strike if u % 2 == 0 and u + 1 in strike and u + 2 not in strike and u + 2 in one and u in one and 0 < abs(one[u + 1] - one[u]) <= CLOSE}


def as_played(m: dict, one: Dict[int, int], strike: set, notes: list, sound) -> Dict[int, int]:
    """その回だけ違う音をはっきり弾いている所は、その音にする (採譜の高さは弾き始めている。そろえた高さは、鳴っていないか、伴奏に響いているだけで弾き始めていない)。
    かたまりの前の小節 (弱起) は、その回に弾いている音に従う。何も弾いていない (伴奏が静まる) 所は、ほかの回と同じ弱起にする。"""
    out, own, up = dict(one), {u: p for u, _, p in own_notes(m, notes)}, m["transpose"] + m["lift"]
    for u, v, p in own_notes(m, notes):
        rise, gap = sound.look(m["at"] + u, p + up)
        if u < 0 and (rise >= 6 or gap >= -4):
            out.update({k: p for k in range(u, min(v, 0))})
    heads = sorted(strike)
    for u, after in zip(heads, heads[1:] + [m["size"] + 4]):
        q = own.get(u)
        if u < 0 or q is None or u not in one or q == one[u]:
            continue
        (rise, gap), (struck, other) = (sound.look(m["at"] + u, p + up) for p in (q, one[u]))
        if rise >= 6 and gap >= -3 and (other <= gap - 8 or struck < 3 and other <= gap - 4):
            out.update({k: q for k in range(u, after) if k in one})
    return out


def syllables(lines: List[dict], words: bool = True) -> List[dict]:
    """歌う単位。っ は前の文字に付ける。
    word = 文節の頭 (行の頭は除く)、pause = 歌詞の空白のあと、same = 前の文字と同じ母音だけの文字 (間を置かないと、つながって聞こえる)。words = False なら、この 3 つを見ない"""
    out = []
    for li, ln in enumerate(lines):
        for k, m in enumerate(ln["morae"]):
            if m["kana"] == "っ" and out and out[-1]["line"] == li:
                out[-1]["stop"], out[-1]["end"] = m, bool(ln["ends"][k])
                continue
            first, before = not any(s["line"] == li for s in out), out[-1] if out else None
            out.append({"line": li, "first": first, "kana": m["kana"], "phonemes": m["phonemes"], "end": bool(ln["ends"][k]), "stop": None,
                        "word": words and not first and before["end"], "pause": words and not first and k in ln.get("pauses", ()),
                        "same": words and not first and len(m["phonemes"]) == 1 and before["phonemes"][-1] == m["phonemes"][0] and before["end"]})
    return out


def breaths(planned: List[int], size: int, unit: float, flow: bool = False) -> Tuple[int, Set[int]]:
    """行のあいだの休みは 16 分いくつぶんか (8 分 1 つ以上で、BREATH 秒より長く) と、その前で必ず休む行。
    速い曲の旋律は、フレーズのあいだが 8 分休符 1 つしかないことが多い。毎回長く休むと旋律が崩れるので、続けて歌うのが RUN 秒を超える前に 1 度だけ、行を早めに切り上げて息を継ぐ。
    8 分 1 つで足りる速さの曲では、どの行も同じに扱う。flow では、どの速さでも、息を継ぐ行を決める (ほかの行は、つなげて歌ってよい)。
    1 行だけで RUN 秒を超えるなら、息も長くとる (DEEP 秒)。"""
    must, began, starts = set(), planned[0], [*planned, size]
    slow = any((b - a) * unit > RUN for a, b in zip(starts, starts[1:]))
    between = max(2, int(np.ceil((DEEP if slow else BREATH) / unit)))
    for k in range(1, len(planned)):
        if (between > 2 or flow) and (starts[k + 1] - began) * unit > RUN:
            must.add(k)
            began = planned[k]
    return between, must


def stays(u: int, v: int, pitch: Dict[int, int], unit: float) -> int:
    """行の終わりの文字 u〜v のうち、主旋律が動いても、前の高さのままのばすのはどこからか (無ければ v)。
    終わりぎわに MOMENT 秒より短く次の音へ動くと、声が一瞬すべって切れたように聞こえる。旋律は次のフレーズへの助走なので、歌は前の音で待つ。"""
    now = v
    for k in range(v - 1, u, -1):
        if (v - k) * unit >= MOMENT:
            break
        if pitch.get(k) != pitch.get(k - 1):
            now = k
    return now


def answers(u: int, v: int, pitch: Dict[int, int]) -> int:
    """行の終わりの文字 u〜v の途中で、主旋律の楽器が遠く (LEAP より大きく) へ跳んで、合いの手を始める所 (無ければ v)。歌はついて行かず、前の高さのままのばす。
    文字を置くときの点数には入れない (のばしやすい所が増えて、前に認められた曲の文字の置き方まで変わる)。"""
    return next((k for k in range(u + 1, v) if k in pitch and k - 1 in pitch and abs(pitch[k] - pitch[k - 1]) > LEAP), v)


def weight(u: int) -> int:
    """16 分の位置の強さ。拍 2、8 分の裏 1、弱い 16 分 0。"""
    return 2 if u % 4 == 0 else 1 if u % 2 == 0 else 0


def place(units: List[dict], pitch: Dict[int, int], head: set, planned: List[int], low: int, high: int, free: bool = False,
          pin: Optional[Dict[int, int]] = None, rule: Rule = RULES["words"], gaps: Set[int] = frozenset(), between: int = 2, must: Set[int] = frozenset(),
          busy: Set[int] = frozenset(), unit: float = USUAL) -> Tuple[float, List[Tuple[int, int]]]:
    """1 かたまりぶん。返すのは (点, [(始まり, 終わり), …])。low〜high の外では歌わない。小さい点ほど良い。
    free = このあとしばらく歌がないので、最後の音は high を越えてのばしてよい。pin = 歌い始めを決め打ちする文字 {何文字目: 16 分の番号}。
    gaps = 前の音をのばしてつないだ、主旋律の短い休み (16 分の番号)。between = 行のあいだの休み、must = その前で必ず休む行 (breaths)。
    busy = かたまりの頭より前で、主旋律が鳴っている所 (16 分の番号)。unit = 16 分の長さ (秒。flow で使う)"""
    grid = [u for u in sorted(pitch) if low <= u < high]
    heads = sorted(head)
    here = {u: max((h for h in heads if h <= u), default=u) for u in grid}                 # その時に鳴っている音の頭
    after = {u: min([h for h in heads if h > u] + [max(pitch) + 1]) for u in grid}          # その次の音の頭
    until = {h: next(k for k in range(h, h + 99) if k not in pitch or (k > h and k in head)) for h in heads}   # その音の終わり
    common = float(np.median([until[h] - h for h in heads if low <= h < high] or [0])) * unit                  # 主旋律の、ふつうの音の長さ (秒)
    slow = rule.flow and common >= SLOW
    one_note, tick = (SLOW_NOTE * common, SLOW_TICK * common) if slow else (ONE_NOTE, USUAL)
    goals = {h for h in heads if until[h] - h >= 5 or not any(k in pitch for k in (until[h], until[h] + 1))}    # フレーズが落ち着く長い音
    goals |= {here[u] for u in grid if u % 16 == 0 and u in gaps and (u - 1 in gaps or u + 1 in gaps)}         # 短くても、あとの休みが小節の頭をまたぐ音は、フレーズの終わり

    def onset(u: int, s: dict, rest: int) -> float:
        """文字の歌い始め。rest = その前の休み (16 分の数)。"""
        blur = 0.5 if s["same"] and not rest and pitch.get(u) == pitch.get(u - 1) else 0.0      # 「しろい いぬ」が、1 つの長い「い」に聞こえる
        if s["word"] and u in goals and here.get(u - 1) not in goals and not rest:
            blur += 0.6                                                        # フレーズが落ち着く音は、前の言葉の終わり。そこから次の言葉を始めない
        if u in head:
            return blur
        if (u - here[u]) % 2:
            return 1.6 + blur
        if rule.flow and after[u] - u == 1 and after[u] in head:
            return AHEAD + blur                                                # 楽器より 16 分 1 つ早く、次の音へ移ってしまう
        begins = 0.0 if not s["word"] else 0.5 if rest else 1.2                # 文節の頭は、音の頭に置く
        half = 0.30 if slow else 0.12                                          # ゆっくりした旋律は、1 音に 1 文字がふつう
        return begins + blur + (half if after[u] - here[u] <= 4 else 0.40 if u % 4 else rule.on_beat)      # 長い音を 8 分に割って言う。付点 4 分より長い音は、なるべく割らない

    def moves(u: int, v: int, end: bool) -> float:
        """1 文字のあいだに主旋律が打ち直す・動くことへの減点。隣の音へ滑るのは自然だが、跳ぶのは歌いにくい。"""
        cost = 0.0
        for h in heads:
            if u < h < v:
                step = abs(pitch.get(h, 0) - pitch.get(h - 1, 0))
                cost += (rule.again if end else 0.35) if step == 0 else (0.40 if end else 0.75) if step <= 2 else (0.90 if end else 1.10)
        return cost

    def held(s: dict, u: int, v: int) -> float:
        d = v - u
        cost = {1: 2.6, 2: 0.0, 3: 0.35, 4: 0.0, 5: 0.25, 6: 0.15, 7: 0.4, 8: 0.4}.get(d, 0.4 + 0.25 * (max(0.0, d * unit / tick - 8) if rule.flow else d - 8))
        whole = rule.whole is not None and (d == 4 or rule.flow and d * unit <= one_note) and u in head and v == after[u]          # 4 分音符 1 つに 1 文字なら、旋律どおり
        if whole and slow:
            cost = 0.0                                                        # ゆっくりした旋律では、もっと長い音も、割らずに 1 文字
        if s["stop"]:
            cost += {1: 3.0, 2: 0.7, 3: 0.2}.get(d, 0.0)                      # っ の付く文字は、つまる間がいるので 4 分音符に
        elif d >= 4 and not s["end"]:
            cost += rule.whole if whole else rule.stretch * (max(0.0, d * unit / tick - 3) if rule.flow else d - 3)            # それ以外で伸ばすのは、文節の終わりの文字 (「さかーなの」を避ける)
        if s["kana"] == "ん":
            cost += {1: -1.6, 2: 0.0}.get(d, 0.5 * (d - 2))
        return cost + moves(u, v, s["end"])

    def close(u: int, limit: int) -> Tuple[float, int]:
        """行の最後の文字の終わり。フレーズが落ち着く長い音で終える。"""
        stop = after[u]
        while stop - u < 4 and stop < limit - 1 and stop in after:
            stop = after[stop]                                                # 短い音で終わるなら、次の音まで伸ばす
        rest = next((k for k in range(u + 1, stop) if k not in pitch), stop)  # 主旋律が休む所では、そこで終える (短い音なら 4 分音符までのばす)
        stop = min(stop, limit, max(rest, u + 4))
        d = stop - u
        if d < 2:
            return 9.0, stop
        if free and stop == high:
            return moves(u, stop, True), stop
        settled = any(here.get(k) in goals for k in range(u, stop))
        return {2: 0.9, 3: 0.5}.get(d, 0.0) + (0.0 if settled else rule.unsettled) + moves(u, stop, True), stop

    def joined(p: int, u: int, li: int = -1, same: bool = False) -> Tuple[float, int]:
        """flow の、行の最後の文字の終わり。主旋律が続くあいだ、次の行 (u から) の手前までのばす。返すのは (点, 終わり)。"""
        lacking, ways = 2.0 if li in must or li < 0 else JOIN, []
        for gap in range(0, between + 1):
            limit = u - gap
            if limit - p < 2 or gap < between and li < 0 or gap == 0 and (same or li in must):
                continue
            for stop in {limit, *(h for h in heads if p + 2 <= h < limit)}:
                rest = next((k for k in range(p + 1, stop) if k not in pitch), stop)
                stop = min(stop, max(rest, min(limit, p + 4)))
                d = stop - p
                settled = any(here.get(k) in goals for k in range(p, stop)) or slow and li >= 0 and u == planned[li]      # 次の行が予定の小節の頭から入るなら、その手前で終えてよい
                turn = stays(p, stop, pitch, unit)
                slip = SLIP if turn < stop else 0.0
                ways.append(({2: 0.9, 3: 0.5}.get(round(d * unit / USUAL) if slow else d, 0.0) + (0.0 if settled else 0.5 * rule.unsettled) + moves(p, turn, True) + slip
                             + lacking * (between - gap) + SKIP * sum(stop <= h < u - between for h in heads), stop))
        return min(ways, default=(9.0, max(p + 1, u - 1)))

    def opening(li: int, u: int) -> float:
        """行の始まり。フレーズの切れ目 (長い音のあと、または予定の小節の頭) から入る。フレーズの途中や、落ち着く音そのものからは始めない。
        伴奏だけの所のあとの 1 行目は、前の節の終わりに割り込まない。ただし flow では、前のフレーズが長い音で落ち着いたあとなら、半小節の弱起から入る (曲 11 の主題)。"""
        late, before = u - planned[li], here.get(u - 1)
        fresh = late == 0 or before is None or before in goals
        cost = (0.06 if fresh else 0.20) * late if late > 0 else -(0.04 if fresh else 0.08) * late
        early = -8 if rule.flow and before in goals else -4
        if slow and li == 0:
            cost += SKIP * sum(planned[0] <= h < u for h in heads)             # ゆっくりした旋律の、区間の頭の長い音を、歌わずに飛ばさない
        if li == 0 and late < early and u % 16 and u - 1 in busy:
            cost += 1.0                                                        # 前のフレーズが鳴っている、小節の途中。1 拍までの弱起か、小節の頭か、休みのあとから入る
        if u not in head:
            return cost + 1.0
        cost += (0.0 if fresh else 0.6) + (0.25 if u in goals and before is not None and before not in goals else 0.0)
        return cost + (0.6 if late < (early if li == 0 else -10) else 0.0)

    long = {k for k, (a, b) in enumerate(zip(planned, [*planned[1:], high])) if rule.flow and (b - a) * unit > RUN}      # 1 行だけで RUN 秒を超える行

    def parted(s: dict, p: int, u: int, pause: bool) -> List[Tuple[float, int]]:
        """言葉の切れ目。前の文字を 4 分音符以上のばすか、16 分 1〜2 つの息を入れる。長い行 (long) の空白では、行のあいだと同じだけ、必ず休む。返すのは [(点, 前の文字の終わり)]"""
        need, tight = between if pause and s["line"] in long else 0, lambda d: {1: 2.0, 2: 1.0, 3: 0.5}.get(round(d * unit / USUAL) if slow else d, 0.0)
        ways = [(held(s, p, u) + tight(u - p) * pause + need, u)]
        for gap in range(1, max(2, need) + 1) if pause else (1,):
            v = u - gap
            if v - p >= 2 and all(t in pitch for t in range(p, v)):
                missed = LATE * sum(v <= h < u and weight(h) > weight(u) for h in heads) if rule.flow else 0.0
                ways.append((held(s, p, v) + 0.6 * tight(v - p) * pause + (0.0 if here.get(v - 1) in goals else 0.15) + max(0, need - gap) + missed, v))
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
                    lacking = 2.0 if s["line"] in must else 0.7                                            # 息継ぎの休みが、16 分 1 つ足りないごとの減点
                    if rule.flow:
                        extra, stop = joined(p, u, s["line"], len(s["phonemes"]) == 1 and s["phonemes"][0] == back["phonemes"][-1])
                    else:
                        extra, stop = min((close(p, u - g)[0] + lacking * (between - g), close(p, u - g)[1]) for g in range(1, between + 1) if u - g > p)
                        extra += skipped(stop, u)
                else:
                    if any(t not in pitch for t in range(p, u)):
                        continue
                    ways = parted(back, p, u, s["pause"]) if s["pause"] or s["same"] else [(held(back, p, u), u)]
                    extra, stop = min((c1 + onset(u, s, u - v), v) for c1, v in ways)
                    if rule.flow and s["word"] and not weight(u) and any(p < h < u and weight(h) == 2 for h in heads):
                        extra += LATE
                if pick is None or c + extra < pick[0]:
                    pick = (c + extra, p, stop)
            if pick:
                best[i][u] = (pick[0] + (opening(s["line"], u) if s["first"] else 0.0), pick[1], pick[2])
    finish = lambda u: joined(u, high + between) if rule.flow and not free else close(u, high)  # noqa: E731
    ends = {u: best[-1][u][0] + finish(u)[0] for u in best[-1]}
    if not ends:
        return float("inf"), []
    u = min(ends, key=ends.get)
    total, stop, out = ends[u], finish(u)[1], []
    for row in reversed(best):
        out.append((u, stop))
        _, u, stop = row[u]
    return total, out[::-1]


def settle(units: List[dict], one: Dict[int, int], strike: set, planned: List[int], low: int, high: int, size: int, again: bool, free: bool,
           rule: Rule, breath: Tuple[int, Set[int]] = (2, frozenset()), busy: Set[int] = frozenset(), unit: float = USUAL) -> Optional[Tuple[float, List[Tuple[int, int]], int]]:
    """行の置き方を決める。返すのは (点, 置き方, つないだ休みの長さ)。again = 続けてもう 1 回歌うので、次の歌い始めまでに終える。
    4 分休符までの休みは、いつもつなぐ。もっと長い休みは、つながないと早口になる (置けない) ときだけつないで、前の音の高さのまま歌う。"""
    near, ways, line = bridged(one, 4), [], None
    gaps = set(near) - set(one)
    for rest in (4, 8, 16, 64):
        if line == bridged(one, rest):
            continue
        line = bridged(one, rest)
        if again:
            tries = [place(units, line, strike, planned, u, min(high, u + size - breath[0] + 1), rule=rule, gaps=gaps, between=breath[0], must=breath[1], busy=busy, unit=unit) for u in range(low, 17)]
            tries = [t for t in tries if t[1] and t[1][-1][1] < t[1][0][0] + size]
        else:
            tries = [t for t in [place(units, line, strike, planned, low, high, free and high == size, rule=rule, gaps=gaps, between=breath[0], must=breath[1], busy=busy, unit=unit)] if t[1]]
        if tries:
            cost, got = min(tries, key=lambda t: t[0])
            ways.append((cost + IN_REST * sum(k not in near for u, v in got for k in range(u, v)), cost, got, rest))
    return min(ways, key=lambda w: w[0])[1:] if ways else None


def winded(units: List[dict], got: List[Tuple[int, int]], unit: float) -> Optional[int]:
    """1 行の中で、息を継がずに WINDED 秒より長く続く所があれば、その中で息を継ぐのに良い文節の頭 (何文字目か)。前の音が長くのびて、前後の長さが片寄らない所を選ぶ。"""
    begin = 0
    for k in range(1, len(got) + 1):
        if k < len(got) and not units[k]["first"] and got[k][0] == got[k - 1][1]:
            continue
        start, end = got[begin][0], got[k - 1][1]
        if (end - start) * unit > WINDED:
            good = {j: min(got[j][0] - start, end - got[j][0]) / (end - start) + 0.5 * min(1.0, (got[j - 1][1] - got[j - 1][0]) * unit)
                    for j in range(begin + 1, k) if units[j]["word"] and not units[j]["pause"]}
            if good:
                return max(good, key=good.get)
        begin = k
    return None


def inhaled(units: List[dict], put, unit: float) -> Tuple[List[dict], Optional[tuple]]:
    """flow の置き方。put(units) は settle の結果。歌詞に空白が無くても、息の続かない長い行 (winded) では、言葉の切れ目で息を継いで置き直す。"""
    settled = put(units)
    while settled:
        k = winded(units, settled[1], unit)
        if k is None:
            break
        units = [{**s, "pause": s["pause"] or i == k} for i, s in enumerate(units)]
        settled = put(units) or settled
    return units, settled


def ring(u: int, v: int, tune: Dict[int, int], room: int, unit: float) -> int:
    """flow で、しばらく歌の無い所の前の、最後の文字の終わり。主旋律が同じ高さを打ち直しているあいだは、のばし続ける。
    違う音へ進む所では、歌の終わりとして短すぎない長さ (REACH) まで、同じ高さのままのばす。room = ここまでなら、次の歌の前に息を継げる (16 分の番号)。"""
    now, most = tune.get(v - 1), min(room, u + round(HOLD / unit))
    while v < most and (tune.get(v) == now or v not in tune and any(tune.get(k) == now for k in range(v + 1, v + 3))):
        v += 1
    return max(v, min(room, u + round(REACH / unit)))


def landing(v: int, tune: Dict[int, int], last: int) -> Dict[int, int]:
    """歌の終わり v のすぐあとで、主旋律がとなりの高さ (全音まで) へ進み、そこで休むか、遠くへ跳んで別の音型を始めるなら、そこから先の高さ {16 分の番号: 高さ}。
    フレーズの落ち着く音なので、歌もそこまで行って終わる。なめらかに続いていくなら、楽器のフレーズの始まりなので、前の高さ last のまま (空)。"""
    while tune.get(v) == last:
        v += 1
    end = v
    while end in tune and tune[end] == tune[v]:
        end += 1
    if end - v < 3 or abs(tune[v] - last) > 2:
        return {}
    leaves = abs(tune[end] - tune[v]) >= LEAP if end in tune else not any(end + k in tune for k in range(4))
    return dict.fromkeys(range(v, v + 99), tune[v]) if leaves else {}


def matched(parts: List[Tuple[str, float, List[dict]]], lead: list, grid: Grid, late: float) -> dict:
    """この楽譜どおりに歌ったとき、主旋律と同じ高さ (オクターブ違いは同じとみなす) になる時間の割合。parts = 歌うかたまりごとの (見出し, 始まり秒, 音)。
    返すのは {"all": 全体, "parts": [[見出し, 始まり秒, 割合], …]}。歌ってみる前に、見込みのない割り付けに気づくためのもの (make_song.forecast)。"""
    tune = {k: p for a, b, p in lead for k in range(grid.index(a - late), grid.index(b - late))}
    rows = [[k in tune and (tune[k] - n["pitch"]) % 12 == 0 for n in notes if n["kana"] != "っ"
             for k in range(grid.index(n["start"] - late), max(grid.index(n["start"] - late) + 1, grid.index(n["end"] - late)))] for _, _, notes in parts]
    share = lambda hits: round(sum(hits) / max(1, len(hits)), 3)  # noqa: E731
    return {"all": share([x for row in rows for x in row]), "parts": [[label, round(start, 1), share(row)] for (label, start, _), row in zip(parts, rows)]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--name", default="lead")
    ap.add_argument("--rule", choices=list(RULES), default="words", help="歌詞の置き方。words = 言葉の頭を主旋律の音の頭にそろえる、loose = のばしている音の途中からも言葉を始める")
    ap.add_argument("--octave", type=int, help="主旋律から何半音ずらして歌うか。省くと、歌いやすい高さを選ぶ")
    ap.add_argument("--late", type=float, help="歌い始めを後ろへずらす秒数 (負なら前へ)。省くと、song.json の値 (拍に対する、主旋律の楽器のずれ)")
    ap.add_argument("--stem", type=Path, help="主旋律を弾いている楽器の WAV。省くと、song.json のもの")
    ap.add_argument("--lyrics", type=Path, help="歌詞を差し替える ([Verse 1] などの見出しと行の数は、元と同じにする)")
    a = ap.parse_args()
    plan, song, rule = json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8")), song_of(a.task), RULES[a.rule]
    late = song["late"] if a.late is None else a.late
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
    if rule.flow:
        same_keys(blocks, notes)
    first, last = blocks[0]["at"] - BEFORE, blocks[-1]["at"] + blocks[-1]["size"] + 8
    sound = sound_of(a.stem or Path(song["stem"]), HERE / "work" / a.task / "_lead" / "levels.npz", np.array([grid.when(u) + late for u in range(first, last)]), first,
                     tuple(song["band"]))
    groups = same_songs(blocks, notes)
    print(f"採譜 {len(raw)} 音、歌詞のかたまり {len(blocks)} (歌詞も旋律も同じ回をまとめて {len(groups)})")
    said = lambda b: f"{clock(grid.when(b['at']))} の {plan['sections'][b['section']]['label']}"  # noqa: E731
    for k, b in enumerate(blocks):
        first = next((x for x in blocks[:k] if words_of(x) == words_of(b)), None)
        if first:
            print(f"  {said(b)} は、{said(first)} と同じ歌詞。旋律は {alike(first, b, notes):.0%} 同じ" + ("" if any(first is x for g in groups if any(b is y for y in g) for x in g) else " → 弾き方が違うので、別の旋律として歌う"))

    # 何度も歌うかたまりから先に置く。続けて 2 回歌えるように、終わりは次の歌い始めより前にする
    for members in sorted(groups, key=len, reverse=True):
        level_out(members, notes)
        one, strike = agree(members, notes, sound)
        units, size = syllables(members[0]["lines"], rule.words), members[0]["size"]
        breath = breaths(members[0]["planned"], size, grid.unit, rule.flow)
        taken = [(b["at"] + b["got"][0][0], b["at"] + b["got"][-1][1]) for b in blocks if "got" in b]
        low = max([-BEFORE] + [e - m["at"] + 1 for m in members for s, e in taken if s < m["at"]])
        high = min([size] + [s - m["at"] - 1 for m in members for s, e in taken if s > m["at"]]
                   + [n["at"] + n["planned"][0] - m["at"] - breath[0] for m, n in zip(blocks, blocks[1:])
                      if rule.words and any(m is x for x in members) and "got" not in n and n["at"] + n["planned"][0] - m["at"] - size < 2])
        again = any(m["at"] + size == n["at"] for m in members for n in members)
        free = all(n is None or n["at"] + n["planned"][0] - m["at"] - size >= 8 for m, n in zip(blocks, blocks[1:] + [None]) if any(m is x for x in members))
        rings = [{k - m["at"] for u, v, _ in notes for k in range(u, v)} for m in members]
        busy = {u for u in range(-BEFORE - 1, 0) if 2 * sum(u in r for r in rings) >= len(members)}
        starts = graced(one, strike, grid.unit) if rule.flow else strike
        put = lambda us: settle(us, one, starts, members[0]["planned"], low, high, size, again, free, rule, breath, busy, grid.unit)  # noqa: E731, B023
        units, settled = inhaled(units, put, grid.unit) if rule.flow else (units, put(units))
        if settled is None:
            raise SystemExit(f"{plan['sections'][members[0]['section']]['label']}: 歌詞を主旋律に乗せられませんでした (文字が多すぎるか、旋律の無い所です)")
        cost, got, rest = settled
        for m in members:
            m.update(got=got, units=units, strike=strike, pitch=bridged(as_played(m, one, strike, notes, sound), rest), cost=cost)

    fixed = corrected(raw, blocks, grid, late)
    (HERE / "work" / a.task / "_lead" / "melody_checked.json").write_text(json.dumps(fixed), encoding="utf-8")
    # 区間の終わりで切れてしまう最後の音は、次の歌まで間があれば、合わせて付点 4 分までのばす。すぐ隣の音へ進む所なら、そこへ着いてからのばす
    lead = {k: p for u, v, p in notes for k in range(u, v)}
    for b, n in zip(blocks, blocks[1:] + [None]):
        (u, v), room = b["got"][-1], 10 ** 6 if n is None else n["at"] + n["got"][0][0] - b["at"] - b["got"][-1][1]
        if v == b["size"] and v - u < 6 and room >= 8:
            here, then = b["pitch"][v - 1], lead.get(b["at"] + v, 0) - b["transpose"] - b["lift"]
            hold = then if abs(then - here) <= 2 else here
            b["got"], b["pitch"] = b["got"][:-1] + [(u, u + 6)], {**b["pitch"], **{k: hold for k in range(v, u + 6)}}
        (u, v), last = b["got"][-1], b["pitch"].get(b["got"][-1][1] - 1)
        if rule.flow and room >= 8 and last is not None:                       # 歌の終わりを、ぷつりと切らない
            tune = {**{k - b["at"]: p - b["transpose"] - b["lift"] for k, p in lead.items() if v <= k - b["at"] < v + 99}, **{k: last for k in range(u, v)}}
            tune = {k: last if (p - last) % 12 == 0 else p for k, p in tune.items()}
            end = ring(u, v, tune, v + room - breaths([0], 0, grid.unit)[0] - 1, grid.unit)
            b["got"], b["pitch"] = b["got"][:-1] + [(u, end)], {**b["pitch"], **{k: landing(v, tune, last).get(k, last) for k in range(v, end)}}

    for b in blocks if rule.flow else ():                                      # 行の終わりぎわに一瞬だけ動く所と、楽器が合いの手を始める所は、前の高さのままのばす
        for (u, v), s, then in zip(b["got"], b["units"], b["units"][1:] + [{"first": True}]):
            turn = min(answers(u, v, b["pitch"]), stays(u, v, b["pitch"], grid.unit)) if then["first"] else v
            b["pitch"] = {**b["pitch"], **{k: b["pitch"][turn - 1] for k in range(turn, v)}}

    for b in blocks:                                                          # 1 文字のあいだに主旋律が動く所は、音を分ける
        b["parts"] = []
        for u, v in b["got"]:
            parts: List[list] = []
            for k in range(u, v):
                p = b["pitch"].get(k, parts[-1][2] if parts else None)          # 主旋律が休みに入ったあとは、同じ高さのまま
                if not parts or p != parts[-1][2]:
                    parts.append([k, k + 1, p])
                else:
                    parts[-1][1] = k + 1
            b["parts"].append(parts)
    if a.octave is None:                                                      # 同じ歌詞のかたまりは、どの回も同じ移し方にする (回ごとに音の数が違うときは、その回だけで決める)
        shape = lambda b: [(x, y) for parts in b["parts"] for x, y, _ in parts]  # noqa: E731
        sets: List[List[dict]] = []
        for b in blocks:
            same = next((g for g in sets if g[0]["units"] is b["units"] and shape(g[0]) == shape(b)), None)
            sets.append([b]) if same is None else same.append(b)
        rows = []
        for g in sets:
            calm = [[folded(parts, 0, 127) for parts in q["parts"]] for q in g]
            rows.append([((y - x) * grid.unit, s["line"], [c[i][j] + q["transpose"] for c, q in zip(calm, g)], j == 0)
                         for i, (s, parts) in enumerate(zip(g[0]["units"], g[0]["parts"])) for j, (x, y, _) in enumerate(parts)])
        ways = registers(rows)
        for g, way in zip(sets, ways):
            for b in g:
                b["shift"] = way
    else:
        for b in blocks:
            b["shift"] = [a.octave] * sum(map(len, b["parts"]))

    sections = [{"section": k + 1, "label": s["label"], "start": s["start"], "end": s["end"], "notes": []} for k, s in enumerate(plan["sections"])]
    count, moved = 0, set()
    for b in blocks:
        label, shift = plan["sections"][b["section"]]["label"], iter(b["shift"])
        print(f"\n{label} {clock(grid.when(b['at']))} (点 {b['cost']:.1f})")
        b["notes"] = []
        show: Dict[int, list] = {}
        for s, (u, v), parts in zip(b["units"], b["got"], b["parts"]):
            vowel = next((p for p in reversed(s["phonemes"]) if p in VOWELS), s["phonemes"][-1])
            lid = (b["section"] + 1) * 100 + b["line"] + s["line"]
            steps = [next(shift) for _ in parts]
            moved |= set(steps)
            parts = gentle([[x, y, p + b["transpose"] + up] for (x, y, p), up in zip(parts, steps)])
            rows = [{"start": round(grid.when(b["at"] + x) + late, 4), "end": round(grid.when(b["at"] + y) + late, 4), "pitch": p,
                     "kana": s["kana"] if j == 0 else "ー", "phonemes": s["phonemes"] if j == 0 else [vowel], "mora": count, "line": lid, "word_end": False}
                    for j, (x, y, p) in enumerate(parts)]
            count += 1
            if s["stop"]:
                cut = round(rows[-1]["end"] - min(STOP, 0.45 * (rows[-1]["end"] - rows[-1]["start"])), 4)      # 速い曲の 8 分音符では、半分弱まで
                rows.append({**rows[-1], "start": cut, "kana": "っ", "phonemes": s["stop"]["phonemes"], "mora": count})
                rows[-2]["end"] = cut
                count += 1
            rows[-1]["word_end"] = s["end"]
            sections[b["section"]]["notes"] += rows
            b["notes"] += rows
            show.setdefault(s["line"], []).append((u, v, s, parts))
        for li, row in show.items():
            print(f"  小節 {row[0][0] / 16 + 1:5.2f}〜{row[-1][1] / 16 + 1:5.2f} | " + " ".join(
                s["kana"] + ("っ" if s["stop"] else "") + "~".join(f"{NAMES[(p - b['transpose']) % 12]}{'' if y - x == 2 else y - x}" for x, y, p in parts) + ("/" if s["end"] else "")
                for _, _, s, parts in row))
    out, match = V3 / f"fs_{a.task}" / a.name, matched([(plan["sections"][b["section"]]["label"], grid.when(b["at"]), b["notes"]) for b in blocks], fixed, grid, late)
    out.mkdir(parents=True, exist_ok=True)
    (out / "score.json").write_text(json.dumps({"duration": plan["duration"], "tempo_beat_gap": 60 / plan["tempo"], "lyrics": [[ln["text"] for ln in s["lines"]] for s in plan["sections"]],
                                                "kana": [["".join(m["kana"] for m in ln["morae"]) for ln in s["lines"]] for s in plan["sections"]], "match": match, "sections": sections},
                                               ensure_ascii=False, indent=1), encoding="utf-8")
    every = [n for s in sections for n in s["notes"]]
    sung = [(n, grid.index((n["start"] - late) + 0.01 + k * grid.unit)) for n in every if n["kana"] != "っ" for k in range(max(1, round((n["end"] - n["start"]) / grid.unit)))]
    raw_pitch = {k: p for u, v, p in notes for k in range(u, v)}
    same = np.mean([u in raw_pitch and (raw_pitch[u] - n["pitch"]) % 12 == 0 for n, u in sung])
    held: List[float] = []
    for n in every:
        if n["kana"] == "ー" and held:                                            # のばした音は、前の文字の続き
            held[-1] += n["end"] - n["start"]
        elif n["kana"] != "っ":
            held.append(n["end"] - n["start"])
    shortest = min(held)
    print(f"\n{len(every)} 音、高さ {min(n['pitch'] for n in every)}〜{max(n['pitch'] for n in every)} (主旋律を {'・'.join(f'{m:+d}' for m in sorted(moved))} 半音)、いちばん短い文字 {shortest:.2f} 秒、"
          f"主旋律と同じ高さの時間 {match['all']:.0%} (採譜そのままとは {same:.0%})")


if __name__ == "__main__":
    main()
