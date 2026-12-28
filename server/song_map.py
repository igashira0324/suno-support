"""伴奏の「地図」: 小節・和音・調・盛り上がり・区切りと、歌詞の各セクションを置く小節。

歌付与で「無理やり感」が出る大きな原因は、歌詞の位置が曲の構成と合っていないこと。歌詞の量から時間を割り振ると、
検証曲では A メロが前奏に乗り、サビが本当のサビより 7.5 秒遅れて間奏へはみ出していた (2026-12-23)。
ここでは音だけから次を求める (CPU・外部モデルなし):

    拍 (beats.py) → 小節の頭 → 小節ごとの和音の流れ・帯域ごとの音量 → 区切り (音量や和音が変わる小節)
    → 歌詞のセクションを順番を守って小節に置く (サビは盛り上がる所・同じ歌詞どうしは伴奏も同じ所)

4 拍子の曲だけを扱う。自信の無いときは confidence が下がる (呼び出し側は従来の割り振りに戻せる)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

from beats import swings, track
from music_key import KeyRegion, key_regions, note_name, region_at

SR, HOP = 22050, 512
BEATS = 4                         # 1 小節の拍数

QUIET_DB = 3.0                    # サビの音量より、これ以上小さい小節は「静か」
SAME_FLOW = 0.75                  # 和音の流れの一致度がこれを超えたら、サビがもう一度くり返されているとみる
FADED_DB = 14.0                   # 曲の終わりでこれより小さい小節は、余韻とみて歌を置かない
RINGING_DB = 25.0                 # 音量はあっても、600 Hz より上がこれより小さい終わりの小節も余韻 (最後の低い和音だけが鳴っている)
SILENT_DB = 30.0                  # 曲のどこでも、これより小さい小節には置かない (静かな A メロは残す。バラードでは −20 dB まで下がる)
HALF_SPEED = 1.5                  # 和音の変わり方が、拍の上より拍と拍の間でこれだけ大きい曲は、本当は倍の速さ
PASSAGE = 32                      # くり返しを探すときに比べる長さ (拍)
REPEAT_WEIGHT = 5.0               # くり返しの間隔が 4 拍の倍数になることの重み (小節の頭らしさの票に対して)
SWUNG = (0.0, 0.30, 2 / 3, 0.92, 1.0)   # はねる曲での、1 拍の中の 16 分の位置。採譜は、はねた裏拍を 3/4 か 1/2 の位置に書くので、どちらからも 2/3 がいちばん近い
TOLD = 1.5                        # 採譜が読んだ小節の頭の、1 小節あたりの票。票の差が 1 に届かない曲にだけ使う (lead_placement.map_of)
MOVE_COST = 90.0                  # 曲の途中で小節の頭を動かすのに要る証拠。動いた曲で 107 以上、動いていない曲で 79 以下だった (2026-12-24)
RATE_LOW = {"chorus": 1.2, "bridge": 1.2, "outro": 1.0}   # 1 秒あたりのモーラ数の下限の目安 (サビは音を伸ばす)
RATE_LOW_OTHER, RATE_HIGH = 2.0, 4.5
RATE_LIMIT = (0.9, 6.0)           # これを外れる置き方はしない (速すぎると歌詞が聞き取れない)
SLOWEST = 0.5                     # 主旋律に合わせて置くときの下限。1 小節に 1〜2 音しかない所では、1 行 4 小節を 8 文字で歌うのが旋律どおり (曲 11 の中間部は 0.82)
FASTEST = 7.0                     # 主旋律に合わせて置くときの上限。文字の数は音の数でも見るので、伴奏だけで置くときより速い行も許す
LINE_PACE = 2.6                   # 歌の速さの目安 (1 秒あたりのモーラ数)
PACE = (1.5, 0.75)                # 速さを目安に近づける重み (伴奏だけで置くとき, 主旋律も見るとき)。1.5 のままだと、同じ曲を遅くしただけで 1 行を 1 小節に詰める
# 主旋律をなぞって歌うときに、歌詞を置く所の選び方
TUNE = 6.0                        # 文字の数と区切りが、主旋律に合うことの重み
HOLD = 3                          # のばした音 1 つを割って、足せる文字の数 (もっと乗せると、同じ高さのまま早口になる)
FEW = 0.35                        # 音より文字が少ない罰 (のばして歌えるので、多い罰の 2.0 より軽い)
LONGEST = 13.0                    # 1 行にかけてよい長さ (秒)
ROUGH = 0.2                       # 行の頭の近くにフレーズの切れ目が無くて数えられないときに、おおまかな合いにくさに足す分
WAIT = 0.125                      # 行の途中で、次の音を 1 小節より長く待つことの罰 (1 拍ごと)。前のフレーズの終わりの長い音から、次の行を始めてしまわないように
NEAR = (-5 / 8, 3 / 8)            # そろえた小節の頭から、行の頭がずれてよい幅 (小節)。弱起と、少し遅れて入る所まで
FREE = 0.5                        # 行の長さをそろえない置き方の、ひかえめにする点。同じくらい合うなら、そろえた置き方を選ぶ
ODD = 0.2                         # そのとき、行が奇数番目の小節から始まることの罰 (1 行が平均 2 小節以上なら)。曲は 2・4 小節ずつ進むので、そこから始まる長い行は、数がたまたま合っただけのことが多い
SPLIT = 0.3                       # 長い音を割って、音より多い文字を乗せる罰。1 音 1 文字で歌える置き方があれば、そちらを選ぶ
AGAIN = 4.0                       # 2 回目からのサビが、1 回目と同じ旋律の所に来ることの重み
SAME_TUNE = 0.6                   # くり返しの主旋律は、これだけ同じ (research/vocal_add_v4/follow_lead.py と同じ値)
KIN_TUNE = 0.35                   # サビの歌詞を続けて 2 回歌うのは、あとの半分の主旋律もこれだけ同じ所だけ (認められた曲で 0.44、まるで違う旋律へ移る曲で 0.1)
JOIN = 0.6                        # A メロからサビまで、間をあけずに歌うこと
DENSE, SINGABLE = 0.6, 0.14       # 主旋律の音のうち 16 分の割合がこれ以上で、16 分がこれ (秒) より長い曲は、倍の速さの曲とみて歌う (finely)
SHORT_BAR = 1.7                   # 1 小節がこれ (秒) より短い曲 (141 BPM を超える) で主旋律も見るときは、歌わない間を、小節の数ではなく時間で数える
SLOW_LINE_SECONDS = 7.0           # サビの 1 行がこれより長くなる所では、半分の長さで 2 回歌う
BAND_WEIGHT = (1.5, 1.0, 0.8, 0.4)   # 前後 4 小節を比べるときの帯域の重み。高域はフィルインで 1 小節早く跳ねる
OFF_EDGE = 0.35                   # 区切りに選ばなかった小節の novelty は、手がかりの大きさにこれを掛ける


@dataclass
class Bar:
    start: float
    end: float
    chords: Tuple[str, str]       # 前半・後半の和音 (長短の三和音)
    key: KeyRegion
    level: float                  # 音量 (dB、曲の大きい所を 0 とする)
    novelty: float                # この小節から新しいセクションが始まるらしさ (0〜1)
    bright: float = 0.0           # 600 Hz より上の音の量 (dB)。サビでは全体の音量より確かに上がる


@dataclass
class SongMap:
    duration: float
    tempo: float
    beats: np.ndarray             # 曲の頭から終わりまでの拍
    heads: np.ndarray             # 小節の頭の拍の番号。最後に、終わりの小節線が付く。間に 2 拍の小節が挟まる所だけ、間隔が 4 より広い
    bars: List[Bar]
    keys: List[KeyRegion]
    similarity: np.ndarray        # 小節どうしの和音の流れの近さ (転調は揃えてある)
    confidence: float             # 小節の頭の決めやすさ (0〜1)
    strong: float = 1.0           # 1・3 拍目の決めやすさ (0〜1)。1 拍目と 3 拍目が見分けにくい曲では、confidence だけが低い
    swung: bool = False           # はねるリズムの曲
    told: str = ""                # 採譜の拍を使った曲なら、そのわけ (lead_placement.misread)

    def time(self, bar: float) -> float:
        """小節番号 (小数可) → 秒。"""
        k = int(np.clip(np.floor(bar), 0, len(self.heads) - 1))
        return float(np.interp(self.heads[k] + (bar - k) * BEATS, np.arange(len(self.beats)), self.beats))

    def unit(self, bar: int, sixteenth: float) -> float:
        """小節の頭から数えた 16 分の位置 → 秒。はねる曲では、はねた位置になる。"""
        if self.swung:
            beat, inside = divmod(sixteenth, 4)
            sixteenth = 4 * (beat + float(np.interp(inside, np.arange(5), SWUNG)))
        return self.time(bar + sixteenth / 16.0)

    def bar_at(self, time: float) -> float:
        beat = float(np.interp(time, self.beats, np.arange(len(self.beats))))
        k = int(np.clip(np.searchsorted(self.heads, beat, side="right") - 1, 0, len(self.heads) - 1))
        inside = (beat - self.heads[k]) / BEATS
        return k + (inside if k == len(self.heads) - 1 else min(inside, 1 - 1e-9))


# ── 解析 ───────────────────────────────────────────────────────────────
def chord_name(root: int, minor: bool, key: KeyRegion) -> str:
    return note_name(root, key.family) + ("m" if minor else "")


def _spread(values: np.ndarray) -> np.ndarray:
    return (values - np.median(values)) / (np.percentile(values, 90) - np.percentile(values, 10) + 1e-9)


def _per_span(matrix: np.ndarray, starts: np.ndarray, ends: np.ndarray, reduce=np.mean) -> np.ndarray:
    a, b = (np.clip((times * SR / HOP).astype(int), 0, matrix.shape[1] - 1) for times in (starts, ends))
    return np.stack([reduce(matrix[:, i:max(j, i + 1)], axis=1) for i, j in zip(a, b)], axis=1)


def _per_beat(matrix: np.ndarray, beats: np.ndarray, reduce=np.mean) -> np.ndarray:
    return _per_span(matrix, beats[:-1], beats[1:], reduce)


def _jumps(feature: np.ndarray, width: int) -> np.ndarray:
    """拍ごとに、直前 width 拍と直後 width 拍の平均の差の大きさ。"""
    n = feature.shape[1]
    out = np.zeros(n)
    total = np.concatenate([np.zeros((feature.shape[0], 1)), np.cumsum(feature, axis=1)], axis=1)
    for t in range(2, n - 1):
        a, b = max(0, t - width), min(n, t + width)
        out[t] = np.linalg.norm((total[:, b] - total[:, t]) / (b - t) - (total[:, t] - total[:, a]) / (t - a))
    return out


def _edges(change: np.ndarray, longest: int = 16) -> List[int]:
    """区切りの小節 (0 と最後を含む)。変わり目の大きさと、区切りの長さが 8 小節・4 小節の倍数になることの両方で、まとめて選ぶ。
    曲の頭と終わりは、半端な長さでもよい。"""
    n = len(change)
    change = np.append(change, 1.0)
    best, back = [0.0] + [np.inf] * n, [0] * (n + 1)
    for end in range(1, n + 1):
        for size in range(1, min(end, longest) + 1):
            odd = 0.0 if size % 8 == 0 else 0.1 if size % 4 == 0 else 0.3 if size % 2 == 0 else 0.55
            outer = size == end or end == n
            cost = best[end - size] + (0.36 if outer else 1.2) * odd + 1.4 - 2.0 * change[end]
            if size < 4:
                cost += 0.5 if outer else 1.1
            if cost < best[end]:
                best[end], back[end] = cost, end - size
    edges = [n]
    while edges[-1]:
        edges.append(back[edges[-1]])
    return edges[::-1]


def _pattern_change(similarity: np.ndarray, width: int = 4) -> np.ndarray:
    """小節ごとの、曲のほかの所とのくり返し方が変わる度合い。

    A メロの 2 回目が 1 回目と同じ流れなら、似ている相手がそこから先はずっと並んで続き、手前では並んでいない。
    音量の変わらない曲でも、セクションの頭が分かる。"""
    n, alike = len(similarity), np.maximum(0.0, similarity)
    apart = np.abs(np.subtract.outer(np.arange(n), np.arange(n)))
    total, count = np.zeros((2, n, n)), np.zeros((2, n, n))
    for i in range(width):
        total[0][:n - i, :n - i] += alike[i:, i:]                            # ここから先の width 小節
        count[0][:n - i, :n - i] += 1
        total[1][i + 1:, i + 1:] += alike[:n - i - 1, :n - i - 1]              # 手前の width 小節
        count[1][i + 1:, i + 1:] += 1
    after, before = total / np.maximum(1, count)
    far = (apart >= 4) & (count.min(0) >= 2)
    return np.sqrt((np.where(far, after - before, 0.0) ** 2).sum(1) / np.maximum(1, far.sum(1)))


def _novelty(bands: np.ndarray, high: np.ndarray, bright: np.ndarray, similarity: np.ndarray, level: np.ndarray,
             families: Sequence[int], home: Sequence[bool]) -> np.ndarray:
    """小節ごとの、そこから新しいセクションが始まるらしさ (0〜1)。

    bands: 小節 × 拍 × 帯域の音量 (dB / 10)、high: 小節 × 拍の 5 kHz より上の音量 (dB)、home: 主和音か、その平行短調の和音で始まる小節。
    セクションの最後の小節は、フィルインや「溜め」や休止で崩れることが多く、音の変わり目だけを見ると頭が 1 小節早くなる。
    そこで、頭の小節に多いもの (シンバル、主和音、くり返しの始まり) を足し、最後の小節に多いもの (前後の両方と違う、中で大きく動く) を引く。
    重みは、セクションの頭の分かる 12 曲 (歌入りと、歌を抜いたもの) と検証曲 3 曲で決めた (section_bench.py)。sections() の区切りが
    ちょうどの小節に当たる数は、197 か所中 143 (2026-12-23 の版は 57)。1 曲ずつ外して重みを決めても変わらない (2026-12-24)。
    """
    n = len(level)
    heard = level > -FADED_DB                                                # 終わりの余韻で尺度が決まらないように
    share = lambda x: np.minimum(1.5, x / (np.percentile(x[heard], 90) + 1e-9))  # noqa: E731
    size = lambda x: np.linalg.norm(x, axis=1)                                  # noqa: E731
    before = lambda x, width: np.array([x[max(0, k - width):max(1, k)].mean(0) for k in range(n)])  # noqa: E731
    after = lambda x, width: np.array([x[k:k + width].mean(0) for k in range(n)])                 # noqa: E731
    tone, light = bands.mean(1) * BAND_WEIGHT, bright[:, None]

    enter = np.vstack([np.zeros((1, bands.shape[2])), bands[1:, :2].mean(1) - bands[:-1, 2:].mean(1)])   # 前の小節の後ろ 2 拍から
    enter -= np.median(enter[1:], axis=0)
    fall = high[:, :2].mean(1) - high[:, 2:].mean(1)                         # 頭のシンバルが鳴って消えていく
    cymbal = np.maximum(0.0, fall - 0.5 * np.append(0.0, fall[:-1]))
    cymbal[0] = 0.0
    beat = 10 * np.log10((10 ** bands).sum(2) + 1e-9)                        # 拍ごとの音量 (dB)
    stop = np.array([0.0, 0.0] + [min(beat[k - 2].mean(), beat[k, :2].mean()) - beat[k - 1, 1:].mean() for k in range(2, n)])
    inner = np.abs(np.diff(beat, axis=1)).max(1)                             # 小節の中での動き
    both = np.column_stack([tone, 0.1 * light])
    odd = np.zeros(n)                                                       # 前の 2 小節とも後の 2 小節とも違う
    for k in range(2, n - 2):
        a, b, c = both[k - 2:k].mean(0), both[k], both[k + 1:k + 3].mean(0)
        odd[k] = max(0.0, np.linalg.norm(b - a) + np.linalg.norm(b - c) - np.linalg.norm(c - a))

    clue = 1.0 * share(size(tone - before(tone, 1))) + 0.6 * share(size(after(tone, 4) - before(tone, 4))) \
        + 0.5 * share(size(after(light, 4) - before(light, 4))) + 1.0 * share(size(enter)) + 1.0 * share(cymbal) \
        + 2.0 * share(_pattern_change(similarity, 4)) + 1.0 * share(_pattern_change(similarity, 8)) \
        + 1.0 * np.clip((stop - 3) / 5, 0.0, 1.5) \
        + 0.5 * np.array([0.0] + [float(a != b) for a, b in zip(families, families[1:])]) + 0.5 * np.asarray(home, float) \
        - 0.7 * share(odd) - 0.5 * share(np.maximum(0.0, inner - np.median(inner)))
    clue[0] = 0.0
    clue = np.clip(clue / (np.percentile(clue[heard], 95) + 1e-9), 0.0, 1.3)
    novelty = OFF_EDGE * np.minimum(1.0, clue)
    edges = _edges(clue)[1:-1]
    novelty[edges] = np.minimum(1.0, clue[edges])
    return novelty


def _chord_changes(chroma: np.ndarray) -> np.ndarray:
    """拍ごとの、直前の拍から和音が変わった度合い。chroma は拍ごとに長さ 1 にそろえたもの。"""
    return np.concatenate([[0.0], 1 - (chroma[:, 1:] * chroma[:, :-1]).sum(0)])


def _beat_chroma(chroma: np.ndarray, beats: np.ndarray) -> np.ndarray:
    per = _per_beat(chroma, beats, np.median)
    return per / (np.linalg.norm(per, axis=0) + 1e-9)


def _real_speed(chroma: np.ndarray, beats: np.ndarray) -> Tuple[np.ndarray, int]:
    """(拍, 何倍の速さに直したか)。

    170 BPM を超える曲は、beats.py が半分の速さで読む。そのとき裏拍を拍とみていると、和音が拍と拍の間でばかり変わり、
    小節の頭がどこにも合わない。拍の上との比は、そういう 3 曲で 2.0〜3.6、ほかの 40 曲で 1.0 以下 (2026-12-24)。
    """
    halves = np.sort(np.concatenate([beats, (beats[1:] + beats[:-1]) / 2]))
    change = _chord_changes(_beat_chroma(chroma, halves))
    return (halves, 2) if change[1::2].mean() > HALF_SPEED * change[2::2].mean() else (beats, 1)


def _head_votes(chroma: np.ndarray, bands: np.ndarray, kick: np.ndarray, snare: np.ndarray) -> np.ndarray:
    """拍ごとの、小節の頭らしさ。和音の変わり目・区切りの位置・キックとスネアの位置の 3 つで決める。
    重みは、小節の頭が楽譜から分かる 12 曲 (歌入りと伴奏だけ) と検証曲 3 曲のすべてで合うように決めた (2026-12-24)。"""
    n = chroma.shape[1]
    change, jump = _chord_changes(chroma), _jumps(bands, 8)
    strong = change > np.percentile(change, 75)                             # はっきり和音が変わった拍
    peaks = np.array([jump[t] if jump[t] == jump[max(0, t - 6):t + 7].max() else 0.0 for t in range(n)])
    peaks[:3] = 0.0

    def odd_beats(hits: np.ndarray) -> np.ndarray:
        """ここから 4 拍のうち、1・3 拍目が 2・4 拍目よりどれだけ強いか。"""
        x = np.append(hits, np.zeros(3))
        return (x[:n] - x[1:n + 1] + x[2:n + 2] - x[3:n + 3]) / 2 / (hits.std() + 1e-9)

    return change / (change.mean() + 1e-9) + strong / (strong.mean() + 1e-9) + 0.5 * peaks / (peaks.mean() + 1e-9) \
        + odd_beats(kick) - 0.5 * odd_beats(snare)


def _repeats(chroma: np.ndarray) -> np.ndarray:
    """同じ伴奏がもう一度出てくる所: (前の拍, 後の拍, 間隔を 4 で割った余り, 確かさ) の行。確かさは、ほかの余りで重ねたときとの差。"""
    unit = chroma - chroma.mean(1, keepdims=True)
    unit = unit / (np.linalg.norm(unit, axis=0) + 1e-9)
    alike, starts, found = unit.T @ unit, chroma.shape[1] - PASSAGE + 1, []
    if starts > PASSAGE + BEATS:
        passages = sum(alike[i:i + starts, i:i + starts] for i in range(PASSAGE)) / PASSAGE
        for a in range(0, starts - PASSAGE - BEATS, 2):
            later = passages[a, a + PASSAGE:]
            best = [later[k::BEATS].max() for k in range(BEATS)]
            k = int(np.argmax(best))
            if best[k] > 0.55:
                found.append((a, a + PASSAGE + k + BEATS * int(np.argmax(later[k::BEATS])), k, best[k] - sorted(best)[-2]))
    return np.array(found, dtype=float).reshape(-1, 4)


def _bar_lines(chroma: np.ndarray, bands: np.ndarray, kick: np.ndarray, snare: np.ndarray, steady: bool = False,
               other_half: bool = False, told: Optional[np.ndarray] = None) -> Tuple[np.ndarray, float, float]:
    """(小節の頭の拍の番号と、最後に終わりの小節線, 確かさ 0〜1, 1・3 拍目の確かさ 0〜1)。

    頭は 4 拍ごとに来る。ただし、途中に 2 拍だけの小節が挟まる曲や、拍の読み取りが 1 拍すべる曲があり、そこから先の小節が
    すべてずれる (正解の分かる伴奏 12 曲のうち 3 曲。2026-12-24)。票だけで頭を動かすと、和音が小節の真ん中で変わるだけの所でも
    動いてしまうので、くり返し (1 番と 2 番など) の間隔も合わせて見る。頭が本当に動いた所をまたぐくり返しは、間隔が 4 拍の倍数にならない。
    steady = True なら動かさない (拍の無い音源)。

    和音が 4 拍ごとより 3 拍ごとによく変わる曲は 3 拍子とみて、確かさを 0 にする。その比は手元の 35 曲 (すべて 4 拍子) で
    0.46〜0.86、和音の変わらない 4 拍子で 1.08 まで、作った 3 拍子の曲で 1.14 以上 (2026-12-24)。

    1・3 拍目は分かっても、どちらが 1 拍目かを決めきれない曲がある (手元の 35 曲のうち 3 曲)。other_half = True なら、もう一方を頭にする。
    和音が半拍早く変わる (食いの多い) 曲では、4 拍目が頭に見えることがある。told = 採譜が小節の頭とみた拍 (1 か 0) を渡すと、その票も足す (2026-12-27)。
    """
    n, votes = chroma.shape[1], _head_votes(chroma, bands, kick, snare)
    if told is not None:
        votes = votes + TOLD * told
    total = np.zeros((BEATS, n + 1))                                        # total[p, t]: 拍 p, p + 4, … のうち、t より前の票の和
    for p in range(BEATS):
        total[p, 1:] = np.cumsum(np.where(np.arange(n) % BEATS == p, votes, 0.0))
    before, after, apart, weight = _repeats(chroma).T

    def worth(moves: List[Tuple[int, int]]) -> Tuple[np.ndarray, float]:
        """moves (拍, 何拍動くか) のときの、(最初の頭が 0〜3 拍目それぞれの票の和, 全体の点)。"""
        lines, shift = np.zeros(BEATS), 0
        for (a, _), (b, step) in zip([(0, 0)] + moves, moves + [(n, 0)]):
            lines += [total[(p + shift) % BEATS, b] - total[(p + shift) % BEATS, a] for p in range(BEATS)]
            shift += step
        moved = [sum(step * (t + PASSAGE / 2 >= at) for at, step in moves) for t in (before, after)]
        fits = (moved[1] - moved[0] - apart) % BEATS == 0
        return lines, float(lines.max() + REPEAT_WEIGHT * weight[fits].sum() - MOVE_COST * len(moves))

    moves: List[Tuple[int, int]] = []
    while not steady and len(moves) < 3:
        more = [sorted(moves + [(t, step)]) for t in range(PASSAGE, n - PASSAGE + 1) for step in range(1, BEATS)
                if all(abs(t - at) >= PASSAGE for at, _ in moves)]
        best = max(more, key=lambda m: worth(m)[1], default=moves)
        if worth(best)[1] <= worth(moves)[1]:
            break
        moves = best

    lines = worth(moves)[0]
    top = int(np.argmax(lines))
    heads, phase = [], top + BEATS // 2 * other_half
    for (a, _), (b, step) in zip([(0, 0)] + moves, moves + [(n + 1, 0)]):
        part = [t for t in range(a, b) if t % BEATS == phase % BEATS]
        while heads and part and part[0] - heads[-1] < BEATS:               # 半端な拍は、前の小節の終わりに付ける
            heads.pop()
        heads += part
        phase += step

    change = _chord_changes(chroma)
    per_three, per_four = (max(change[p::m].mean() for p in range(m)) for m in (3, BEATS))
    per_four = max(per_four, change[heads[:-1]].mean())
    if per_three > 1.1 * per_four:
        return np.array(heads), 0.0, 0.0
    one, two, three = np.clip((lines[top] - np.roll(lines, -top)[1:]) / (n / BEATS), 0, 1)          # 1・2・3 拍ずれた頭との差
    return np.array(heads), float(min(one, two, three)), float(min(one, three))


def _chords(chroma: np.ndarray, bass: np.ndarray, keys: Sequence[KeyRegion], times: Sequence[float]) -> List[Tuple[int, bool]]:
    """半小節ごとの和音。クロマの形とベースの音で選び、調の中の和音と、同じ和音が続くことを少しだけ優先する。"""
    templates, names = [], []
    for root in range(12):
        for minor in (False, True):
            t = np.zeros(12)
            t[[root, (root + (3 if minor else 4)) % 12, (root + 7) % 12]] = (1.0, 0.8, 0.8)
            templates.append(t / np.linalg.norm(t))
            names.append((root, minor))
    score = np.array(templates) @ chroma
    for c, (root, minor) in enumerate(names):
        score[c] += 0.35 * bass[root]
        for t, time in enumerate(times):
            scale = region_at(keys, time).scale
            if {root, (root + (3 if minor else 4)) % 12, (root + 7) % 12} <= scale:
                score[c, t] += 0.08
    stay = 0.05
    best, back = score[:, 0].copy(), []
    for t in range(1, score.shape[1]):
        leader = int(np.argmax(best))
        keep = best + stay >= best[leader]
        back.append(np.where(keep, np.arange(len(names)), leader))
        best = np.where(keep, best + stay, best[leader]) + score[:, t]
    path = [int(np.argmax(best))]
    for step in reversed(back):
        path.append(int(step[path[-1]]))
    return [names[c] for c in reversed(path)]


def _told(beats: np.ndarray, heads: Sequence[float]) -> np.ndarray:
    """拍ごとに、採譜の小節の頭 heads (秒) がそこに来ているか。拍の間に落ちた頭は、別の数え方をしているので使わない。"""
    out = np.zeros(len(beats) - 1)
    for t in heads:
        k = int(np.abs(beats[:-1] - t).argmin())
        if abs(beats[k] - t) < 0.25 * float(np.median(np.diff(beats))):
            out[k] = 1.0
    return out


def analyze(y: np.ndarray, loose: bool = False, other_half: bool = False, told: Sequence[float] = (), sheet: Sequence[Sequence] = ()) -> Optional[SongMap]:
    """22.05 kHz モノラルの伴奏から SongMap を作る。拍が取れないか短すぎれば None。
    loose = True は拍の無い音源用で、0.5 秒ごとの目盛りを拍の代わりにする (tempo は 0。区切りを探すためだけに使う)。
    other_half = True なら、3 拍目とみた拍を 1 拍目にする (lead_placement.map_of が、主旋律を見て決める)。told = 採譜が読んだ小節の頭 (秒)。
    sheet = (拍の時刻, 小節の頭の拍の番号と終わりの小節線)。渡すと、音から拍を探さずに、そのまま使う (途中でテンポが変わる曲など。lead_placement.sheet_pulse)。"""
    import librosa

    duration = len(y) / SR
    pulse = None if loose or sheet else track(y, SR)
    if pulse is None and not loose and not sheet:
        return None
    beats, tempo = (pulse.beats, pulse.tempo) if pulse else (np.arange(0.0, duration, 0.5), 0.0)
    if sheet:
        beats = np.asarray(sheet[0], float)
        tempo = 60.0 / float(np.median(np.diff(beats)))
    if len(beats) < 8 * BEATS:
        return None
    chroma = np.nan_to_num(librosa.feature.chroma_cqt(y=librosa.effects.harmonic(y), sr=SR, hop_length=HOP))
    if pulse:
        beats, faster = _real_speed(chroma, beats)
        tempo *= faster
    keys = key_regions(chroma, HOP / SR, beats)

    power = np.abs(librosa.stft(y, n_fft=2048, hop_length=HOP)) ** 2
    freq = librosa.fft_frequencies(sr=SR, n_fft=2048)
    edges = [(30, 150), (150, 600), (600, 2500), (2500, 11025)]
    bands = np.stack([power[(freq >= a) & (freq < b)].sum(0) for a, b in edges])
    loud = 10 * np.log10(_per_beat(power.sum(0, keepdims=True), beats)[0] + 1e-9)
    band_db = 10 * np.log10(_per_beat(bands, beats) + 1e-6)
    band_db = np.maximum(band_db, band_db.max(1, keepdims=True) - 45) / 10.0
    flux = np.maximum(0, np.diff(10 * np.log10(bands + 1e-3), axis=1, prepend=0))
    frames = np.clip((beats[:-1] * SR / HOP).astype(int), 0, flux.shape[1] - 1)
    hit = lambda row: np.array([flux[row, max(0, f - 2):f + 3].max() for f in frames])  # noqa: E731

    beat_chroma = _beat_chroma(chroma, beats)
    if sheet:
        heads = np.asarray(sheet[1], int)
        sure = strong = float(np.mean(np.diff(heads) == BEATS))
    else:
        heads, sure, strong = _bar_lines(beat_chroma, band_db, hit(0), hit(3), steady=loose, other_half=other_half, told=_told(beats, told) if len(told) else None)
    n_bars = len(heads) - 1
    if n_bars < 8:
        return None

    # 半小節ごとの和音 (ベースは 250 Hz 以下の音名)
    low = np.nan_to_num(librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=HOP, fmin=librosa.note_to_hz("C1"),
                                                   n_octaves=3))
    halves = (heads[:-1, None] + [0, 2]).ravel()
    half_chroma, half_bass = (_per_span(row, beats[halves], beats[halves + 2]) for row in (chroma, low))
    names = _chords(half_chroma / (np.linalg.norm(half_chroma, axis=0) + 1e-9),
                    half_bass / (half_bass.max(0) + 1e-9), keys, beats[halves])

    # 小節ごとの特徴: 調を揃えた和音の流れ (4 拍 × 12) と、拍ごと・帯域ごとの音量
    starts = beats[heads[:-1]]
    per_bar = lambda row: row[..., heads[:-1, None] + np.arange(BEATS)]         # noqa: E731
    flow = np.zeros((n_bars, 12 * BEATS))
    for k, at in enumerate(heads[:-1]):
        flow[k] = np.roll(beat_chroma[:, at:at + BEATS], -region_at(keys, starts[k] + 0.05).family, axis=0).T.ravel()
    flow -= flow.mean(0)
    flow /= np.linalg.norm(flow, axis=1, keepdims=True) + 1e-9
    level = per_bar(loud).mean(1)
    level -= np.percentile(level, 90)
    high = per_bar(_per_beat(10 * np.log10(power[freq >= 5000].sum(0, keepdims=True) + 1e-6), beats)[0])
    by_band = per_bar(band_db)
    bright = (10 * by_band[2:].mean(2).sum(0) + high.mean(1)) / 3             # 600 Hz〜2.5 kHz、2.5 kHz〜、5 kHz〜 の平均
    bright -= np.percentile(bright, 90)

    similarity = flow @ flow.T
    families = [region_at(keys, t + 0.05).family for t in starts]
    novelty = _novelty(by_band.transpose(1, 2, 0), high, bright, similarity, level, families,
                       [(names[2 * k][0] - families[k]) % 12 in (0, 9) for k in range(n_bars)])

    bars = [Bar(float(starts[k]), float(beats[heads[k + 1]]),
                tuple(chord_name(*names[2 * k + h], region_at(keys, starts[k] + 0.05)) for h in (0, 1)),
                region_at(keys, starts[k] + 0.05), float(level[k]), float(novelty[k]), float(bright[k])) for k in range(n_bars)]
    return SongMap(duration, tempo, beats, heads, bars, keys, similarity, sure, strong, bool(pulse or sheet) and swings(y, beats))


@lru_cache(maxsize=6)
def _analyzed(path: str, size: int, changed: int, other_half: bool, told: Tuple[float, ...], sheet: Tuple[tuple, ...]) -> Optional[SongMap]:
    import librosa
    y, _ = librosa.load(path, sr=SR, mono=True)
    return analyze(y, other_half=other_half, told=told, sheet=sheet)


def analyze_file(path, other_half: bool = False, told: Sequence[float] = (), sheet: Sequence[Sequence] = ()) -> Optional[SongMap]:
    """読むのに 10〜20 秒かかるので、最近の曲は覚えておく (歌詞の位置を確かめてから歌付与を始めるときなど)。返した物は書き換えないこと。"""
    seen = Path(path).stat()
    return _analyzed(str(path), seen.st_size, seen.st_mtime_ns, other_half, tuple(told), tuple(tuple(part) for part in sheet))


# ── 曲の構成 ─────────────────────────────────────────────────────────────
@dataclass
class Section:
    bar: int
    bars: int
    level: float                  # 音量 (dB、Bar.level と同じ尺度)
    part: str                     # 和音の流れが同じ区間には同じ文字が付く (A, B, …)


def sections(song: SongMap, longest: int = 16) -> List[Section]:
    """曲を、音量や和音の流れが変わる小節で区切る。長さは 8 小節、次に 4 小節の倍数を優先する。"""
    edges = _edges(np.array([bar.novelty for bar in song.bars]), longest)
    found: List[Section] = []
    for a, b in zip(edges, edges[1:]):
        def alike(other: Section) -> float:
            size = min(b - a, other.bars)
            return float(np.mean(song.similarity[np.arange(a, a + size), np.arange(other.bar, other.bar + size)])) if size >= 4 else 0.0
        twin = max(found, key=alike, default=None)
        part = twin.part if twin and alike(twin) > 0.55 else chr(65 + min(25, len({s.part for s in found})))
        found.append(Section(a, b - a, float(np.mean([bar.level for bar in song.bars[a:b]])), part))
    return found


# ── 歌詞のセクションを置く ───────────────────────────────────────────────
@dataclass
class LyricBlock:
    label: str
    lines: List[str]
    morae: List[int]              # 行ごとのモーラ数
    kind: str = ""                # verse / chorus / bridge / outro / other
    after_rest: bool = False      # 歌詞のこの前に [Intro] や [Interlude] のような、歌わないセクションが書いてある
    at: Optional[int] = None      # 歌い出しの小節の指定
    within: Tuple[int, int] = (0, 10 ** 6)   # 歌ってよい小節の範囲の指定 (始め, 終わり)
    exact: bool = False           # 終わりを、[Interlude @1:10] のような歌わないセクションの時刻で決めてある。始まりも決めてあれば、そのあいだをぜんぶ使って歌う

    def __post_init__(self) -> None:
        self.kind = self.kind or kind_of(self.label)


@dataclass
class Placement:
    block: int
    bar: int                      # 始まりの小節
    bars: int                     # 使う小節数
    bars_per_line: float          # 行の長さをそろえないときは、平均
    times: int = 1                # 歌詞を何回歌うか (長いサビは 2 回)
    starts: Tuple[int, ...] = ()  # 行の長さがそろっていないとき (Way.free, Way.each) の、行の始まり (始まりの小節からの 16 分の番号)

    def line(self, k: int, lines: int) -> Tuple[float, float]:
        """k 行目を歌う所 (始まり, 長さ)。始まりの小節から数えた小節の数。"""
        if not self.starts:
            return k * self.bars_per_line, self.bars_per_line
        edges = [*self.starts, 16 * self.bars]
        return edges[k] / 16, (edges[k + 1] - edges[k]) / 16


class Way(NamedTuple):
    """1 つのセクションの歌い方。bars = 全部の小節の数。"""
    bars: int
    times: int = 1                # 同じ歌詞を何回歌うか
    free: bool = False            # 行の長さをそろえず、主旋律のフレーズの切れ目で行を分ける
    each: int = 0                 # 最後の行だけ長さを変えるときの、ほかの行の小節の数 (4 行を 4・4・4・2 小節で歌うなら、bars = 14, each = 4)。曲が先に終わるときと、終わりが見出しの時刻で決まっているとき

    def per(self, lines: int) -> float:
        """1 行の小節の数 (free では平均)。"""
        each = self.each or self.bars / (lines * self.times)
        return int(each) if each == int(each) else each


_KINDS = [("chorus", r"chorus|hook|refrain|サビ|drop"), ("pre", r"pre|b\s*メロ|bridge\s*to"),
          ("bridge", r"bridge|c\s*メロ|大サビ前|落ち"), ("outro", r"outro|ending|エンディング|後奏"),
          ("intro", r"intro|前奏|イントロ"), ("verse", r"verse|a\s*メロ|平歌")]


def kind_of(label: str) -> str:
    text = label.lower()
    if re.search(r"pre[-\s]?chorus|プリ.?サビ", text):
        return "pre"
    return next((kind for kind, pattern in _KINDS if re.search(pattern, text)), "verse")


def _rate_cost(block: LyricBlock, bars_per_line: float, tempo: float, fastest: float = RATE_LIMIT[1], slowest: float = RATE_LIMIT[0]) -> float:
    """1 秒あたりのモーラ数が歌いやすい範囲を外れるぶんの罰。範囲の外なら無限大。1 小節に 1 行より詰めることはしないので、そこでは遅すぎてもよい。"""
    seconds = bars_per_line * BEATS * 60.0 / tempo
    low, high = RATE_LOW.get(block.kind, RATE_LOW_OTHER), RATE_HIGH
    rates = [m / seconds for m in block.morae]
    if not rates or max(rates) > fastest or (bars_per_line > 1 and float(np.mean(rates)) < slowest):
        return float("inf")
    return float(np.mean([1.5 * max(0.0, np.log2(low / r)) + 4.0 * max(0.0, np.log2(r / high)) for r in rates]))


def finely(song: SongMap, lead: Optional[Sequence[Tuple[float, float, int]]]) -> int:
    """歌うときに、曲を何倍の速さとみるか (1 か 2)。

    170 BPM を超える曲は、半分の速さで読むことが多い。すると主旋律の 8 分音符がみな 16 分になり、飾り音として前の音にまとめられて、
    旋律が半分消える (同じ曲を 1.4 倍の速さにしただけで、主旋律と同じ高さで歌える見込みが 85% から 66% へ落ちた。2026-12-25)。
    そこで、主旋律の 6 割以上が 16 分なら、倍の速さの 8 分とみる (その曲は 81%、ふつうの曲は 50% 以下)。
    16 分が 0.14 秒より短い曲 (107 BPM を超える) では、1 音に 1 文字は歌えないので、これまでどおりまとめる。
    """
    if not lead or 60.0 / song.tempo / 4 < SINGABLE:
        return 1
    return 2 if np.mean([round(16 * (song.bar_at(end) - song.bar_at(start))) <= 1 for start, end, _ in lead]) >= DENSE else 1


class Tune:
    """インストの主旋律を、歌詞を 1 文字ずつ乗せる目で見たもの。lead = [(始まり秒, 終わり秒, 高さ), …]"""

    def __init__(self, song: SongMap, lead: Sequence[Tuple[float, float, int]]) -> None:
        at, long, self.per = [], [], 16 * finely(song, lead)                 # 1 小節の目盛りの数。倍の速さとみる曲では、下の 16 分も倍の速さの 16 分
        for start, end, _ in lead:
            u, d = round(self.per * song.bar_at(start)), max(1, round(self.per * (song.bar_at(end) - song.bar_at(start))))
            if d == 1 and u % 2 and at and at[-1] + long[-1] == u:           # 16 分の飾り音は、前の音のうち
                long[-1] += 1
            elif not at or u > at[-1]:
                at.append(u)
                long.append(d)
        self.bars = len(song.bars)
        self.pitch = np.full(self.per * (self.bars + 1), -1)                 # 目盛りごとの音名 (-1 = 鳴っていない)
        for start, end, pitch in lead:
            u, v = (round(self.per * song.bar_at(t)) for t in (start, end))
            self.pitch[max(0, u):max(0, u, v)] = pitch % 12
        self.pitch[-1] = -1                                                  # 曲の外は、鳴っていない
        self.at, held = np.array(at, int), np.array(long, int)
        self.gap = np.diff(self.at, prepend=-99)                             # 前の音からの間 (16 分)。最初の音の前は、ずっと休み
        edge = self.per * (self.bars + 8)
        count = lambda weight: np.concatenate([[0], np.cumsum(np.bincount(np.clip(self.at, 0, edge), weight, edge + 1))])  # noqa: E731
        self.notes, self.splits = count(None), count(np.minimum(HOLD, held // 4))                    # ここまでの音の数と、長い音を割って増やせる数
        self.unit, self.heads, self._costs = BEATS * 60.0 / song.tempo / self.per, self._heads(), {}
        before = np.searchsorted(self.at, self.heads) - 1                    # heads の前の音が鳴り終わってからの間 (拍)
        self.quiet = np.maximum(0, self.heads - np.where(before >= 0, (self.at + held)[before], 0)) * BEATS / self.per if len(self.at) else np.zeros(len(self.heads))
        self.phrase = np.isin(self.heads, self.at[self.gap >= self.per // 4])   # heads のうち、フレーズの切れ目 (4 分音符より長い音か、休みのあとの音)

    def alike(self, bar: int, others: Sequence[int], bars: int) -> np.ndarray:
        """bar から bars 小節の主旋律と、others のそれぞれの小節からの主旋律が、どれだけ同じか。どちらかが鳴っている時間のうち、同じ音名の割合。"""
        span = np.arange(self.per * bars)
        a, b = (self.pitch[np.minimum(self.per * np.asarray(k)[..., None] + span, len(self.pitch) - 1)] for k in (bar, others))
        return np.sum((a == b) & (a >= 0), axis=-1) / np.maximum(1, np.sum((a >= 0) | (b >= 0), axis=-1))

    def room(self, bar, bars: int):
        """bar から bars 小節の 1 行に、無理なく乗る文字の数 (最少, 最多)。前後の半小節は、となりの行の弱起かもしれないので幅を持たせる。"""
        a, b = (np.rint(self.per * np.asarray(x)).astype(int) for x in (bar, np.asarray(bar) + bars))
        inside, before, last = (self.notes[y] - self.notes[np.maximum(0, x)] for x, y in ((a, b), (a - 8, a), (b - 8, b)))
        least, most = inside - last, inside + before + self.splits[b] - self.splits[a]
        return (int(least), int(most)) if np.ndim(bar) == 0 else (least, most)

    def count(self, bar: int, bars: int) -> Tuple[int, int]:
        """bar から bars 小節で始まる音の数と、のばした音を割って乗せられる文字の数。"""
        a, b = self.per * bar, self.per * (bar + bars)
        notes = int(self.notes[b] - self.notes[a])
        return notes, notes + int(self.splits[b] - self.splits[a])

    def misfit(self, bar: np.ndarray, bars: int, morae: int) -> np.ndarray:
        """1 行を bar から bars 小節で歌うときの、主旋律との合いにくさ (0 = ちょうど)。文字が音より多い・少ない、フレーズの途中から始まる。"""
        a, (least, most) = self.per * bar, self.room(bar, bars)
        apiece = self.notes[a + self.per * bars] - self.notes[np.maximum(0, a - self.per // 2)]      # 1 音に 1 文字で乗る数 (前の半小節の弱起を足す)
        near = (self.at >= a[:, None] - 10) & (self.at <= a[:, None] + 6)
        apart = np.where(near, self.gap, 0).max(1) if len(self.at) else np.zeros(len(bar))           # 行の頭のすぐ前の、いちばん長い音か休み
        return 2.0 * np.maximum(0, morae - most) / morae + SPLIT * np.maximum(0, np.minimum(morae, most) - apiece) / morae + FEW * np.maximum(0, least - morae) / morae + 0.6 * np.maximum(0.0, 1 - np.where(near.any(1), apart, 99) / 6)

    def _heads(self) -> np.ndarray:
        """行を始めてよい所。前の音からの間が付点 8 分以上ある音の頭と、小節の頭 (目盛りの番号)。"""
        return np.unique(np.concatenate([self.at[self.gap >= 3 * self.per // 16], np.arange(0, self.per * self.bars + 1, self.per)]))

    def _waits(self, morae: int) -> np.ndarray:
        """行を heads[a] から heads[b] の手前まで歌うとき、途中で次の文字をいちばん長く待つ間 (拍)。歌い終わったあとの、楽器の合いの手は数えない。"""
        out, first = np.zeros((len(self.heads), len(self.heads))), np.searchsorted(self.at, self.heads)
        for a, k in enumerate(first):
            before = self.at[k] - self.heads[a] if k < len(self.at) else 0                           # 行の頭から、最初の音まで
            longest = np.maximum.accumulate(np.concatenate([[before], self.gap[k + 1:k + morae]]))
            out[a] = longest[np.clip(first - k - 1, 0, len(longest) - 1)]
        return out * BEATS / self.per

    def _between(self, morae: int) -> np.ndarray:
        """行を heads[a] から heads[b] の手前まで歌うときの合いにくさ (a の行 b の列)。1 音 1 文字で、フレーズの頭から始まるなら 0。"""
        if morae not in self._costs:
            at = np.minimum(self.heads, len(self.notes) - 1)
            notes = (self.notes[at][None, :] - self.notes[at][:, None]).astype(float)
            most = notes + self.splits[at][None, :] - self.splits[at][:, None]
            found = 2.0 * np.maximum(0, morae - most) / morae + SPLIT * np.maximum(0, np.minimum(morae, most) - notes) / morae + FEW * np.maximum(0, notes - morae) / morae
            starts = np.searchsorted(self.at, self.heads)
            on = (starts < len(self.at)) & (self.at[np.minimum(starts, len(self.at) - 1)] == self.heads)
            apart = np.where(on, self.gap[np.minimum(starts, len(self.at) - 1)], 0) * 16 / self.per
            found += np.where(on, 0.6 * np.maximum(0.0, 1 - apart / 6), 0.3)[:, None]                 # フレーズの途中から、または音の無い所から始める罰
            found += WAIT * np.maximum(0.0, self._waits(morae) - BEATS)
            seconds = (self.heads[None, :] - self.heads[:, None]) * self.unit
            found[(seconds <= 0) | (morae > FASTEST * np.maximum(seconds, 1e-9)) | (seconds > LONGEST)] = np.inf
            self._costs[morae] = found
        return self._costs[morae]

    def lines(self, bar: int, bars: int, morae: Sequence[int], even: int = 0) -> Tuple[float, Tuple[int, ...]]:
        """bar から bars 小節を、フレーズの切れ目で行に分ける。返すのは (合いにくさの平均, 行の始まり (bar からの 16 分の番号))。分けられなければ inf。
        even = 行の長さを even 小節にそろえるときの採点。行の頭は、そろえた小節の頭の近く (弱起と、少し遅れて入る所まで) だけ。
        そろえないときは、4 分音符より長い音か休みのあとでだけ行を分ける。切れ目の無い旋律をどこでも分けてよいことにすると、数だけ合う所へ動いてしまう。"""
        first, last = self.per * bar, self.per * (bar + bars)
        a, b = np.searchsorted(self.heads, [first + NEAR[0] * self.per, last + 1])
        spots, half = self.heads[a:b], self.per // 2
        odd = np.floor((spots - first) / self.per - NEAR[0]) % 2 if bars >= 2 * len(morae) else np.zeros(len(spots))      # 弱起は、次の小節の頭に入る行とみる
        best = np.where(np.abs(spots - first) <= -NEAR[0] * self.per, 0.0, np.inf)                     # 1 行目は、始まりの小節の頭か、その前後の弱起から
        came = []
        for k, m in enumerate(morae):
            step = best[:, None] + self._between(m)[a:b, a:b]
            if k == len(morae) - 1:                                                                  # 終わりの半小節は、次のセクションの弱起かもしれない
                step[:, spots < last - half] = np.inf
                step += WAIT * np.maximum(0.0, self.quiet[a:b] - BEATS)                              # 旋律の終わったあとまで、区間を伸ばさない
            came.append(step.argmin(axis=0))
            best = step.min(axis=0)
            if k < len(morae) - 1 and even:
                late = spots - first - (k + 1) * even * self.per
                best[(late < NEAR[0] * self.per) | (late > NEAR[1] * self.per)] = np.inf
            elif k < len(morae) - 1:
                best = np.where(self.phrase[a:b], best + ODD * odd, np.inf)
        end = int(best.argmin())
        total = float(best[end])
        if not np.isfinite(total):
            return total, ()
        path = []
        for back in reversed(came):
            end = int(back[end])
            path.append(int(round((spots[end] - first) * 16 / self.per)))
        return total / len(morae), (0, *path[::-1][1:])

    def cost(self, morae: Sequence[int], bars: int) -> np.ndarray:
        """行の並び (モーラ数) を、始まりの小節ごとに、1 行 bars 小節で歌ったときの合いにくさの平均。"""
        first = np.arange(self.bars + 1)
        return np.mean([self.misfit(np.minimum(first + k * bars, self.bars), bars, m) for k, m in enumerate(morae)], axis=0)


def place(song: SongMap, blocks: Sequence[LyricBlock], repeat: bool = True,
          lead: Optional[Sequence[Tuple[float, float, int]]] = None) -> Optional[Tuple[List[Placement], float]]:
    """歌詞の順番を守って、各セクションを始める小節と 1 行の長さを選ぶ。(置き方, 点) を返す。置けなければ None。

    lead = 主旋律。渡すと、文字の数と区切りが主旋律に合う所を選ぶ (主旋律をなぞって歌うとき)。

    点: 区切りで始まる +、途中に区切りを挟まない +、サビは明るく盛り上がる所 +、A メロなどは静かでサビと違う伴奏の所 +、
        同じ種類どうしは 1 行の長さをそろえ、2 回目のサビは 1 回目と和音の流れが同じ所 +、1 行が無理のない速さ +、
        間があきすぎる −、大きい所を歌わずに残す −。
    歌詞に [Interlude] のような歌わないセクションが書いてあれば、そこは 4 小節以上あけ、書いていない所は続けて歌う。
    at や within で場所の指定があるセクションはそれを守り、残りをその間に置く。
    repeat = True なら、サビの伴奏が歌詞の 2 倍続く所では同じ歌詞を 2 回歌う (times = 2)。
    1 行に 4 小節 (8 秒前後) かけると、間延びした譜割りになって、生成モデルが歌詞の入る所を見失い「うー」「あー」と歌う。
    1 回だけ歌って終えると、いちばん盛り上がる所で歌がなくなる (どちらも 2026-12-24)。

    重みは section_bench.py の曲で決めた。どれを 1.5 倍前後変えても、合う数はほとんど変わらない (主旋律の重みは check --lead --shake 8)。
    """
    from scipy.stats import rankdata

    n, bar_seconds = len(song.bars), BEATS * 60.0 / song.tempo
    level = np.array([b.level for b in song.bars])
    novelty = np.array([b.novelty for b in song.bars] + [1.0])
    bright = np.array([b.bright for b in song.bars])
    rank = (rankdata(bright) - 1) / max(1, n - 1)                            # 0 = いちばん静か, 1 = いちばん明るく大きい
    ranks = np.concatenate([[0.0], np.cumsum(rank)])
    loud = np.concatenate([[0.0], np.cumsum(level > -QUIET_DB)])            # 大きい小節の数の累計
    silent = level <= -SILENT_DB
    silent[np.flatnonzero((level > -FADED_DB) & (bright > -RINGING_DB)).max(initial=0) + 1:] = True
    silent_bars = np.concatenate([[0], np.cumsum(silent)])
    sounding = int(np.flatnonzero(~silent).max(initial=-1)) + 1              # 曲が鳴り終わる小節

    ends, starts = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
    narrow = min(1.0, bar_seconds / SHORT_BAR) if lead else 1.0              # 速い曲の小節は短い。数のまま比べると、前奏を埋めようとして 1 行を倍に伸ばす
    gap, skipped = narrow * (starts - ends), narrow * (loud[starts] - loud[ends])
    later = np.where(gap >= 0, 0.08 * skipped + 0.05 * gap + 0.05 * np.maximum(0, gap - 8), np.inf)   # 間奏は 8 小節まで
    first = np.where(gap >= 0, 0.08 * skipped + 0.1 * np.maximum(0, gap - 8) + 0.8 * (gap < 2), np.inf)
    weak = 0.8 * ((novelty < 0.12) & (starts > ends))                       # 区切りでも直後でもない所から始める罰
    later, first = later + weak, first + weak
    rest = 3.0 * np.clip((4 - gap) / 4, 0, 1)                                # 歌わないセクションが書いてあるのに、あけない罰
    joined = 0.25 * np.maximum(0, gap - 1) * any(b.after_rest for b in blocks)   # 書いてある歌詞で、書いていない所をあける罰

    # 曲は 4 小節ずつ進む。近くのはっきりした区切りから数えて 4 の倍数の小節で始める (途中に半端な小節がある曲もあるので、近い区切りほど重く)
    apart = np.arange(n + 1)[:, None] - np.arange(n)[None, :]
    pull = np.where(novelty[:n] >= 0.25, novelty[:n], 0.0) * np.exp(-np.abs(apart) / 12.0)
    square = (pull * (apart % 4 == 0)).sum(1) / (pull.sum(1) + 1e-9)

    tune = Tune(song, lead) if lead else None
    slowest, fastest, hurry = (SLOWEST, FASTEST, PACE[1]) if tune else (*RATE_LIMIT, PACE[0])

    def twice(block: LyricBlock, per: int) -> bool:
        """1 行が長くなりすぎるので、同じ歌詞を半分の長さで 2 回歌うサビ。"""
        return repeat and block.kind == "chorus" and per == 4 and per * bar_seconds > SLOW_LINE_SECONDS \
            and max(block.morae) <= RATE_HIGH * per / 2 * bar_seconds

    def ways_of(block: LyricBlock) -> List[Way]:
        """そのセクションの歌い方の候補。1 行 1・2・4 小節にそろえるか、主旋律があれば、4 小節の倍数をフレーズの切れ目で分ける。
        歌詞の最後のセクションは、曲が先に終わるなら、最後の行だけを短くしてもよい (そうしないと、その 1〜3 小節のために、曲全体が前へずれる)。
        始まりも、歌い終わりも (exact) 見出しの時刻で決まっていれば、その長さをちょうど使う置き方も試す (4 小節の倍数でないと、終わりが余る)。"""
        size, out = len(block.lines), []
        whole = block.within[1] - block.at if tune and block.exact and block.at is not None and block.within[1] <= n else 0
        for per in (1, 2, 4):
            if twice(block, per):
                out.append(Way(per * size, 2))
            if tune or not twice(block, per):
                out.append(Way(per * size))
        if tune and size > 1 and block is blocks[-1]:
            out += [Way(per * size - cut, each=per) for per in (2, 4) for cut in range(1, per)]
        if whole and size > 1:
            out += [Way(whole, each=per) for per in (1, 2, 4) if 0 < whole - per * (size - 1) < 2 * per and whole != per * size]
        if tune:
            out += [Way(bars, 1, True) for bars in sorted({whole, *range(4, 4 * size + 1, 4)} if size > 1 else {whole} - {1, 2, 4}) if 0.75 <= bars / size <= 4 and bars <= n]
        return out

    def base(block: LyricBlock, way: Way, even: np.ndarray) -> Optional[np.ndarray]:
        """始まりの小節ごとの点 (ほかのセクションに関係しない分)。置けない所は −∞、速さが合わなければ None。
        even = 行の長さをそろえたときの、近くでいちばん良い点。そろえない置き方は、これより良くなる所が 1 つも無ければ None (候補を増やすと遅くなる)。"""
        length, sung = way.bars, way.per(len(block.lines))
        whole_line = sung * way.times                                        # 2 回歌うサビの速さは、1 回ぶんの長さで見る
        if way.free:
            rate = sum(block.morae) / (length * bar_seconds)
            if not slowest <= rate <= fastest:
                return None
            fixed = FREE + hurry * float(np.log2(rate / LINE_PACE) ** 2) + 4.0 * max(0.0, float(np.log2(rate / RATE_HIGH)))
        else:
            if not np.isfinite(_rate_cost(block, whole_line, song.tempo, fastest, slowest)):
                return None
            pace = np.mean([np.log2(m / (sung * bar_seconds) / LINE_PACE) ** 2 for m in block.morae])
            fixed = _rate_cost(block, sung, song.tempo, fastest, slowest) + hurry * float(pace)
        inside = np.arange(1, length)
        out = np.full(n + 1, -np.inf)
        for s in range(max(0, block.within[0]), min(n, block.within[1]) - length + 1):
            if s != block.at and (block.at is not None or silent_bars[s + length] > silent_bars[s]) or way.each and s + length not in (sounding, block.within[1]):
                continue
            if tune and way.times == 2 and float(tune.alike(s, s + length // 2, length // 2)) < KIN_TUNE:
                continue
            crossing = novelty[s + 1:s + length]
            offbeat = crossing[inside % (4 if way.free else sung) != 0]
            whole = crossing[inside != length // 2] if way.times == 2 else crossing   # 2 回歌うサビは、真ん中が区切りでよい
            mean_rank = (ranks[s + length] - ranks[s]) / length
            out[s] = 2.0 * novelty[s] + 0.3 * novelty[s + length] + 0.5 * square[s] - fixed \
                - 0.8 * offbeat.max(initial=0.0) - 1.0 * max(0.0, whole.max(initial=0.0) - 0.5) \
                + (4.0 * (mean_rank - 0.5) if block.kind == "chorus" else -2.0 * mean_rank - 2.5 * max(0.0, mean_rank - 0.7))
        if not tune or way.free and not (out > even).any():
            return None if way.free else out
        rough = None if way.free else tune.cost(block.morae * way.times, sung)
        for s in np.flatnonzero(np.isfinite(out)):
            misfit = tune.lines(int(s), length, block.morae * way.times, 0 if way.free else sung)[0]
            out[s] -= TUNE * (misfit if way.free else min(misfit, rough[s] + ROUGH))
        return out if not way.free or (out > even).any() else None

    table: Dict[Tuple[int, Way], np.ndarray] = {}
    for i, block in enumerate(blocks):
        even = np.full(n + 5, -np.inf)                                       # 前後 2 小節までの、いちばん良い点
        for way in ways_of(block):                                           # そろえた置き方が先に来る
            near = np.max([even[k:n + 1 + k] for k in range(5)], axis=0) if way.free and not block.exact else np.full(n + 1, -np.inf)
            points = base(block, way, near) if way.bars <= n else None
            if points is None or not np.isfinite(points).any():
                continue
            table[i, way] = points
            if not way.free:
                even[2:n + 3] = np.maximum(even[2:n + 3], points)
        if block.exact and block.at is not None:
            found = [way for j, way in table if j == i]
            if any(way.bars == block.within[1] - block.at for way in found):
                for way in found:
                    if way.bars != block.within[1] - block.at:
                        del table[i, way]
    options = [[way for j, way in table if j == i] for i in range(len(blocks))]
    if not options or not all(options):
        return None

    choruses = [i for i, b in enumerate(blocks) if b.kind == "chorus"]
    anchors: List[Optional[Tuple[int, Way]]] = [None]                       # 1 回目のサビの (始まり, 歌い方)
    if choruses:
        told = blocks[choruses[0]].at
        anchors = [(t, way) for way in options[choruses[0]] for t in range(0, n - way.bars + 1)
                   if (novelty[t] > 0.12 if told is None else t == told) and np.isfinite(table[choruses[0], way][t])] or [None]
    kinds = sorted({b.kind for b in blocks if b.kind != "chorus"})
    # 種類ごとの 1 行の長さ。Verse 1 と Verse 2 は同じ長さで歌う。0 = 行の長さをそろえない
    pace_of = lambda i, way: 0 if way.free else way.per(len(blocks[i].lines)) * way.times  # noqa: E731
    paces = [{}]
    for kind in kinds:
        shared = set.intersection(*[{pace_of(i, way) for way in options[i]} for i, b in enumerate(blocks) if b.kind == kind])
        paces = [dict(p, **{kind: per}) for p in paces for per in (sorted(shared) or [None])]

    # 前のセクションの終わり (行) から次の始まり (列) までの間にかかる罰。サビの場所によらない
    between = []
    for i, block in enumerate(blocks):
        cost = (first if i == 0 else later) + (rest if block.after_rest else joined if i else 0.0)
        if tune and i and block.kind in ("pre", "chorus") and blocks[i - 1].kind in ("verse", "pre", "bridge") and not block.after_rest:
            cost = cost + JOIN * np.clip(gap - 1, 0, 8)                      # A メロ → B メロ → サビは、続けて歌う。間奏は、サビのあとに来る
        between.append(cost)

    best_total, best_path = -np.inf, None
    alike: Dict[tuple, np.ndarray] = {}                                     # 始まりの小節ごとの、1 回目のサビと似ている度合い。(1 回目のサビの始まりと長さ, サビか, 長さ) ごと
    tunes: Dict[Tuple[int, int], np.ndarray] = {}                           # (1 回目のサビの始まり, 比べる長さ) ごとの、旋律の似ている度合い
    allowed = [[[way for way in ways if pace.get(blocks[i].kind) is None or pace_of(i, way) == pace[blocks[i].kind]] for i, ways in enumerate(options)] for pace in paces]

    def most(anchor) -> float:
        """1 回目のサビをここに置いたときに、これより良くはならない点 (おおまかに)。"""
        rest = [max(table[i, way].max() for way in ways) + 3.5 * (blocks[i].kind == "chorus") for i, ways in enumerate(options) if anchor is None or i != choruses[0]]
        return sum(rest) + (0.0 if anchor is None else table[choruses[0], anchor[1]][anchor[0]])

    limits = {anchor: most(anchor) for anchor in anchors}
    for anchor in sorted(anchors, key=lambda anchor: -limits[anchor]):
        if limits[anchor] <= best_total:                                    # いちばん良い置き方に届かない。残りも同じ
            break
        # サビの場所が決まると、ほかのセクションの「サビと似ている度合い」と 2 回目のサビの一致度が決まる
        extra: Dict[Tuple[int, Way], np.ndarray] = {}
        for (i, way), values in table.items():
            block, length = blocks[i], way.bars
            bonus = np.zeros(n + 1)
            if anchor is not None:
                t, way_t = anchor
                span_t = way_t.bars
                spots, span = np.arange(max(0, n - length + 1)), np.arange(length)
                known = (t, span_t, block.kind == "chorus", length)
                if known not in alike:
                    here = spots[:, None] + span
                    alike[known] = (song.similarity[here, t + span % span_t].mean(1) if known[2]          # 1 回目より長ければ、続きも 1 回目のくり返しか
                                    else np.max([song.similarity[here, t + (span + k) % span_t].mean(1) for k in range(span_t)], axis=0))
                if block.kind == "chorus" and i != choruses[0]:
                    bonus[spots] = 4.0 * alike[known] - 0.5
                    if tune:
                        key = (t, min(length, span_t))
                        if key not in tunes:
                            tunes[key] = tune.alike(t, np.arange(n + 1), key[1])
                        bonus += AGAIN * (np.minimum(tunes[key], SAME_TUNE) / SAME_TUNE - 1)      # 読み違いがあっても 0.7 はあるので、それより上は同じとみる
                    pace, pace_t = way.per(len(block.lines)), way_t.per(len(blocks[choruses[0]].lines))
                    same = any(other.free == way_t.free and other.per(len(block.lines)) == pace_t for other in options[i])
                    if (pace != pace_t or way.free != way_t.free) and same:  # サビどうしは同じ速さで歌う
                        bonus[:] = -np.inf
                elif block.kind != "chorus":
                    bonus[spots] = -2.5 * np.maximum(0.0, alike[known] - 0.35)
            extra[i, way] = values + bonus
            if anchor is not None and i == choruses[0]:
                extra[i, way] = np.where(np.arange(n + 1) == anchor[0], extra[i, way], -np.inf) if way == anchor[1] else np.full(n + 1, -np.inf)
        tops = [{way: float(extra[i, way].max()) for way in ways} for i, ways in enumerate(options)]
        for chosen in allowed:                                              # あいだの罰を引く前の点でも届かない組み合わせは、調べない
            if sum(max(top[way] for way in ways) for top, ways in zip(tops, chosen)) <= best_total:
                continue
            best, back = np.full(n + 1, -np.inf), []
            best[0] = 0.0
            for i, block in enumerate(blocks):
                if not np.isfinite(best).any():                              # ここまでが置けない
                    back = None
                    break
                reach = best[:, None] - between[i]
                source = np.argmax(reach, axis=0)
                arrive = reach[source, np.arange(n + 1)]
                following, how = np.full(n + 1, -np.inf), np.zeros((3, n + 1), int)      # how = 終わりの小節ごとの (前の終わり, 始まり, 歌い方の番号)
                for way in chosen[i]:
                    if not np.isfinite(tops[i][way]):
                        continue
                    length = way.bars
                    values = arrive + extra[i, way]
                    s = np.flatnonzero(values[:n - length + 1] > following[length:])
                    following[s + length] = values[s]
                    how[:, s + length] = source[s], s, np.full(len(s), options[i].index(way))
                best = following
                back.append(how)
            if back is None:
                continue
            final = best - 0.05 * narrow * (loud[n] - loud)
            end = int(np.argmax(final))
            if final[end] > best_total:
                path = []
                for i, how in reversed(list(enumerate(back))):
                    e, s, k = map(int, how[:, end])
                    path.append((s, options[i][k]))
                    end = e
                best_total, best_path = float(final.max()), path[::-1]
    if best_path is None:
        return None
    placed = []
    for i, (s, way) in enumerate(best_path):
        per, starts = way.per(len(blocks[i].lines)), tune.lines(s, way.bars, blocks[i].morae)[1] if way.free else ()
        if way.each:
            starts = tuple(16 * per * k for k in range(len(blocks[i].lines)))
        elif per in (1, 2, 4) and all(NEAR[0] <= at / 16 - k * per <= NEAR[1] for k, at in enumerate(starts)):
            starts = ()                                                      # どの行も、そろえた小節の頭の近くから始まる。そろえた置き方と同じこと
        placed.append(Placement(i, s, way.bars, per, way.times, starts))
    for p, after in zip(placed, placed[1:] + [None]):
        block, more, end = blocks[p.block], p.bar + p.bars, p.bar + 2 * p.bars
        limit = min(after.bar if after else n, block.within[1])
        if not repeat or block.kind != "chorus" or p.times == 2:
            continue
        if end <= limit and level[more:end].mean() > level[p.bar:more].mean() - QUIET_DB \
                and song.similarity[np.arange(p.bar, more), np.arange(more, end)].mean() > SAME_FLOW \
                and (tune is None or float(tune.alike(p.bar, more, p.bars)) > KIN_TUNE):
            p.starts = p.starts and (*p.starts, *(16 * p.bars + at for at in p.starts))
            p.bars, p.times = 2 * p.bars, 2
    return placed, best_total
