"""インストの主旋律をなぞって歌うときの、歌詞の置き場所。

「ACE Music」タブで始める前に確かめるとき (song_vocal_service.where) と、作るとき (research/vocal_add_v3/compose_song.py plan) の
両方がここを使う。同じ決め方なので、確かめた位置のとおりに歌う。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

from beats import smoothed
from lead_melody import FOUR, lead_notes, meter
from lyrics_ja import spoken_particles
from overlay_sections import MIN_CONFIDENCE, _blocks, set_times
from song_map import BEATS, FASTEST, RATE_LIMIT, LyricBlock, Placement, SongMap, Tune, analyze_file, finely, place, sections
from svs_lyrics import LyricsError, Mora, only_kana, parse_lyrics, split_lines, to_kana, to_morae

Lead = Sequence[Tuple[float, float, int]]
EARLY = 0.02                      # 採譜の時刻は 8〜26 ms 早い (research/vocal_add_v4/follow_lead.py と同じ値)
# 主旋律をフレーズに分ける (phrases)。フレーズの頭は、前の音との間が、まわりよりあいた音
WIDE = 8                          # 「まわり」に数える、前後の音の数
REST, SPEED = 0.5, 0.3            # 休みのあと、次の音から速くなる所は、切れ目らしい
FEWEST, MOST, ONE = 5, 16, 0.8    # 1 フレーズの音の数。少なすぎる・多すぎる分け方と、フレーズを増やすことの減点
KIN = 0.5                         # 前後 3 小節の旋律がこれだけ同じ所は、くり返し。同じ位置の切れ目らしさを平均する
GRID, SWAY = 0.8, 3 / 8           # 行の頭になる小節から、これ (小節) より離れて始まるフレーズの、1 小節ごとの減点。切れ目のはっきりしない、続いた旋律を、小節の並びで分ける
CLEAR = 1.2                       # フレーズの頭の切れ目らしさの平均がこれより弱い所は、切れ目のはっきりしない、続いた旋律。小節の割りで数えるほうが、好評だった歌の行の頭に合う (曲 4・5 の連打や分散和音)
# 伴奏から読んだ拍 (beats.py) ではなく、採譜の拍を使う曲 (misread)
CHANGE, STAY = 1.025, 32          # 採譜の速さが、これだけ (拍) 続く所どうしで、これより (倍) 違えば、途中でテンポが変わる曲
SLID, OFTEN = 0.2, 0.1            # 伴奏から読んだ拍が、いつもの位置からこれ (拍) より滑っている所が、これより多ければ、テンポの変化を追えていない
HALF_AWAY, AWAY = 0.5, 2.0        # 採譜の小節の頭を並べ直すとき (sheet_pulse)、頭が採譜の 3 拍目に来る・2 か 4 拍目に来ることの、1 小節ごとの減点
EXTRA, LOST = 0.2, 6.0            # 4 拍より長い小節を 1 つ作ることと、はみ出た所で主旋律を失うこと (1 秒ごと) の減点
BACK = 0.7                        # 倍の速さの曲を半分の速さで読み、その拍のこれだけが、採譜の 2・4 拍目に当たるなら、裏拍を拍と取り違えている
NOT_IN_FOUR = "小節の頭が決まりません (3 拍子の曲など)。このやり方では 4 拍子の曲しか歌えません"


class CannotPlace(ValueError):
    """置けない理由。文章は、そのまま画面に出す。"""


class Sung(NamedTuple):
    """歌うセクション 1 つ。"""
    written: Dict[str, Any]       # 歌詞のタグ (label・row・time・ignored)
    block: LyricBlock
    lines: List[list]             # 行ごとの読み (Mora の並び)
    at: Placement


class Heard(list):
    """採譜の主旋律 [(始まり秒, 終わり秒, 高さ), …]。heads = 同じ採譜が読んだ小節の頭 (秒)、beats = 同じ採譜の拍 [(秒, 小節の何拍目か), …] (4 拍子の曲だけ)。"""
    heads: Tuple[float, ...] = ()
    beats: Tuple[Tuple[float, int], ...] = ()


def lead_in(lab: Path) -> Heard:
    """採譜の主旋律と小節の頭。時刻は、伴奏で鳴っている時刻に直したもの。"""
    lead, heads = Heard((start + EARLY, end + EARLY, pitch) for start, end, pitch in lead_notes(lab)), lab.with_name("downbeat.lab")
    if heads.exists():
        lead.heads = tuple(float(row.split()[0]) + EARLY for row in heads.read_text(encoding="utf-8").splitlines() if row.strip())
    if meter(lab.parent) in FOUR:
        rows = (row.split() for row in lab.with_name("beat.lab").read_text(encoding="utf-8").splitlines() if row.strip())
        lead.beats = tuple((float(at) + EARLY, int(count)) for at, count, *_ in rows)
    return lead


def begins_late(song: SongMap, lead: Lead) -> bool:
    """1 拍目は、いま頭とみている拍より半小節うしろか。休みのあとの音と、のばした音は、1 拍目の 1 拍半前から半拍うしろまでに多い。

    小節の頭が分かっている 24 曲のうち、23 曲で当たった (2026-12-25)。
    """
    at, end = (np.array([BEATS * song.bar_at(t) for t in times]) for times in zip(*[(start, stop) for start, stop, _ in lead]))
    rest, held = at - np.append(-99.0, np.maximum.accumulate(end)[:-1]), end - at
    weight = np.clip(rest, 0, 4) * (rest >= 1) + np.clip(held, 0, 4) * (held >= 2)
    ours = (at + 1.5) % BEATS < BEATS / 2
    return bool(weight[ours].sum() < weight[~ours].sum())


def misread(song: SongMap, lead: Optional[Lead]) -> str:
    """伴奏から読んだ拍 (1 つのテンポで通す) が、この曲に合っていないわけ。合っていれば空。

    「テンポ」= 途中でテンポが変わり、読んだ拍が滑っていく。「裏拍」= 170 BPM を超える曲を半分の速さで読み、2・4 拍目を拍と取り違えている。
    どちらも、採譜の拍 (曲に合わせて動く) と比べて見分ける。テンポの変わらない曲で、位置がいつも同じだけ違うのは、頭の取り方の違いなので、ここでは直さない (曲 5)。
    手元の 14 曲では、曲 8・9・12・13・14 だけが当たる (2026-12-28)。
    """
    beats = getattr(lead, "beats", ())
    if len(beats) < 2 * STAY:
        return ""
    at, count = np.array([t for t, _ in beats]), np.array([n for _, n in beats])
    ours = np.interp(at, song.beats, np.arange(len(song.beats)))             # 採譜の拍は、読んだ拍の何番目か
    fine = 2 if np.median(np.diff(ours)) < 0.75 else 1                       # 採譜のほうが倍の速さ
    turn = np.exp(2j * np.pi * fine * ours)
    slid = np.abs(np.angle(turn * np.conj(turn.sum()))) / (2 * np.pi)        # いつもの位置から、何拍滑っているか
    pace = (at[STAY:] - at[:-STAY]) / STAY
    if pace.max() / pace.min() > CHANGE and np.mean(slid > SLID) > OFTEN:
        return "テンポ"
    inside = song.beats[(song.beats > at[0]) & (song.beats < at[-1])]
    near = count[np.abs(inside[:, None] - at[None, :]).argmin(1)]
    return "裏拍" if fine == 2 and np.mean(near % 2 == 0) > BACK else ""


def sheet_pulse(lead: Lead, duration: float) -> Tuple[Tuple[float, ...], Tuple[int, ...]]:
    """採譜の拍を、曲の頭から終わりまでの (拍の時刻, 小節の頭の拍の番号と終わりの小節線) に直す。

    地図の小節は、どれも 4 拍以上で、4 拍からはみ出た所には歌を置けない。2 拍だけの小節が挟まる曲では、はみ出た所に主旋律が鳴らず、
    小節の頭がなるべく採譜どおりになる並べ方を選ぶ (2 拍の小節が 2 つあれば、そのあいだを半小節ずらすと、はみ出る所が無くなる)。
    """
    at, count = smoothed([t for t, _ in lead.beats]), [n for _, n in lead.beats]
    first, last = (float(np.median(np.diff(part))) for part in (at[:9], at[-9:]))
    before, after = int(at[0] / first + 0.25), max(0, int((duration - at[-1]) / last + 0.25))
    beats = np.concatenate([at[0] - first * np.arange(before, 0, -1), at, at[-1] + last * np.arange(1, after + 1)])
    count = [(count[0] - 1 - k) % BEATS + 1 for k in range(before, 0, -1)] + count + [(count[-1] - 1 + k) % BEATS + 1 for k in range(1, after + 1)]
    away = [HALF_AWAY if n == 3 else 0.0 if n == 1 else AWAY for n in count]
    ringing = np.concatenate([[0.0], np.cumsum([sum(end - begin for begin, end, _ in lead if a - 0.03 <= begin < b - 0.03) for a, b in zip(beats, beats[1:])])])      # ここまでに始まる主旋律の長さ
    end = len(beats) - 1
    best, back = [away[b] if b < BEATS else np.inf for b in range(end + 1)], [-1] * (end + 1)
    for b in range(BEATS, end + 1):
        for size in range(BEATS, min(b, 2 * BEATS - 1) + 1):
            value = best[b - size] + away[b] + (size > BEATS) * EXTRA + LOST * float(ringing[b] - ringing[b - size + BEATS])
            if value < best[b]:
                best[b], back[b] = value, b - size
    heads = [min(range(max(0, end - BEATS + 1), end + 1), key=lambda b: best[b])]
    while back[heads[0]] >= 0:
        heads.insert(0, back[heads[0]])
    return tuple(float(t) for t in beats), tuple(heads)


def map_of(audio, lead: Optional[Lead] = None) -> Optional[SongMap]:
    """伴奏の地図。拍は伴奏の音から読む。途中でテンポが変わる曲と、裏拍を拍と取り違えた曲 (misread) では、採譜の拍を使う。"""
    song = _from_audio(audio, lead)
    why = misread(song, lead) if song else ""
    found = analyze_file(audio, sheet=sheet_pulse(lead, song.duration)) if why else None
    return replace(found, told=why) if found else song


def _from_audio(audio, lead: Optional[Lead]) -> Optional[SongMap]:
    """伴奏の音から読んだ拍の地図。どこが 1 拍目かを伴奏だけでは決めきれない曲 (手元の 35 曲のうち 3 曲) は、採譜の小節の頭と主旋律で決める。"""
    song, told = analyze_file(audio), getattr(lead, "heads", ())
    if song is not None and told and song.confidence < 1:
        song = analyze_file(audio, told=told)
    if song is None or not lead or song.confidence >= MIN_CONFIDENCE or song.strong < MIN_CONFIDENCE or not begins_late(song, lead):
        return song
    return analyze_file(audio, other_half=True, **({"told": told} if told else {}))


def too_long(blocks: Sequence[LyricBlock], song: SongMap, fastest: float) -> str:
    """歌詞が曲に入りきらない理由と、直し方。"""
    bar, need, long = BEATS * 60 / song.tempo, 0, []
    for block in blocks:
        worst = max(range(len(block.morae)), key=lambda k: block.morae[k])
        per = next((per for per in (1, 2, 4) if block.morae[worst] <= fastest * per * bar), None)
        if per is None:
            return f"「{block.lines[worst]}」は {block.morae[worst]} 文字あり、1 行として歌うには長すぎます。2 行に分けてください"
        need += per * len(block.lines)
        long += [(morae, text, int(fastest * per / 2 * bar)) for text, morae in zip(block.lines, block.morae) if per > 1 and morae > fastest * per / 2 * bar]
    if need <= len(song.bars):
        return "歌詞が曲に収まりません。行を減らすか、見出しに歌い出しの時刻を [Verse 1 @0:15] のように書いてください"
    morae, text, most = max(long, default=(0, "", 0))
    return f"歌詞が曲に収まりません。この歌詞を歌うには {need} 小節いりますが、曲は {len(song.bars)} 小節です。行を減らしてください" + (
        f"。この曲の速さでは {most} 文字より長い行に倍の小節がいるので、「{text}」({morae} 文字) のような行を短くしても入ります" if long else "")


def place_lyrics(lyrics: str, song: Optional[SongMap], phonemes_for: Callable, lead: Optional[Lead] = None) -> List[Sung]:
    """歌詞の順に、各セクションをどの小節で歌うか。lead = 主旋律。渡すと、文字の数と区切りが主旋律に合う所へ置く。"""
    if song is None or song.strong < MIN_CONFIDENCE:
        raise CannotPlace(NOT_IN_FOUR)
    written, sung, rest = _blocks(lyrics), [], False
    for b in written:
        if not b["lines"]:
            rest = True
            continue
        text = "\n".join(b["lines"])
        try:
            lines, texts = parse_lyrics(text, phonemes_for), split_lines(text)
        except LyricsError as problem:
            raise CannotPlace(f"[{b['label']}] {problem}") from problem
        if len(lines) != len(texts):
            raise CannotPlace(f"[{b['label']}] に、読みの分からない行があります。かなで書くか、記号だけの行を消してください")
        sung.append((b, LyricBlock(b["label"], texts, [len(line) for line in lines], after_rest=rest), lines))
        rest = False
    if not sung:
        raise CannotPlace("歌詞がありません")
    blocks = [block for _, block, _ in sung]
    set_times(blocks, written, song)
    found = place(song, blocks, lead=lead)
    if found is None:
        raise CannotPlace(too_long(blocks, song, FASTEST if lead else RATE_LIMIT[1]))
    return [Sung(*sung[p.block], p) for p in found[0]]


def line_bars(song: SongMap, tune: Tune) -> int:
    """歌詞の 1 行は、ふつう何小節か (1・2・4)。1 行が 4 秒前後で、音の多い行でも 14 文字前後になる長さ。"""
    def cost(per: int) -> float:
        busy = [n for n, _ in (tune.count(bar, per) for bar in range(0, len(song.bars) - per + 1, per)) if n >= 3]
        return abs(np.log2(per * BEATS * 60 / song.tempo / 4)) + (abs(np.log2(np.percentile(busy, 75) / 14)) if busy else 9.0)
    return min((2, 1, 4), key=cost)


def edges(tune: Tune) -> np.ndarray:
    """音ごとの、フレーズの頭らしさ (大きいほど切れ目)。同じ旋律がほかの所にもあれば、そこの同じ音と平均する (片方だけの読み違いに引かれない)。"""
    at, gap, count = tune.at, tune.gap.astype(float), len(tune.at)
    ends = np.array([next((v for v in range(u, stop) if tune.pitch[v] < 0), stop) for u, stop in zip(at, [*at[1:], len(tune.pitch)])])
    alone = np.zeros(count)
    for i in range(1, count):
        usual = np.median(np.r_[gap[max(1, i - WIDE):i], gap[i + 1:i + 1 + WIDE], gap[i:i + 1]])
        alone[i] = np.clip(np.log2(gap[i] / usual), -1, 2.5) + REST * (at[i] > ends[i - 1]) + (SPEED * np.clip(np.log2(gap[i] / gap[i + 1]), -1, 1) if i + 1 < count else 0.0)
    where, out, kin = {int(u): i for i, u in enumerate(at)}, alone.copy(), {}
    for i, u in enumerate(at):
        first = max(0, int(u) // tune.per - 1)
        if first not in kin:
            others = np.arange(first % 2, max(0, tune.bars - 2), 2)
            kin[first] = [int(b) - first for b, like in zip(others, tune.alike(first, others, 3)) if like >= KIN] if len(others) else []
        same = [where.get(int(u) + away * tune.per) for away in kin[first]]
        out[i] = np.mean([alone[i], *(alone[j] for j in same if j)])
    return out


def phrases(tune: Tune, longest: float = 6.0, lines: Sequence[float] = (), strong: Optional[np.ndarray] = None) -> List[Tuple[int, int]]:
    """主旋律をフレーズに分ける。返すのは [(はじめの音の番号, 次のフレーズのはじめの番号), …]。longest = 1 フレーズの長さの目安 (秒)、lines = 行の頭になる小節、strong = edges(tune)"""
    count = len(tune.at)
    strong, best, back = edges(tune) if strong is None else strong, [0.0] + [np.inf] * count, [0] * (count + 1)
    if len(lines) and count:
        away = np.abs(tune.at[:, None] / tune.per - np.asarray(lines)[None, :]).min(1)
        strong = strong - GRID * np.maximum(0, away - SWAY) - 0.1 * away          # ほかに手がかりが無ければ、小節の頭で切る
    for j in range(1, count + 1):
        for i in range(max(0, j - 2 * MOST), j):
            cost = best[i] + ONE + 0.35 * max(0, FEWEST - (j - i)) + 0.12 * max(0, j - i - MOST) + 0.5 * max(0.0, (tune.at[j - 1] - tune.at[i]) * tune.unit - longest) - (strong[i] if i else 0.0)
            if cost < best[j]:
                best[j], back[j] = cost, i
    out, j = [], count
    while j:
        out.append((back[j], j))
        j = back[j]
    return out[::-1]


def parted(tune: Tune, spans: Sequence[Tuple[float, float]], lines: Sequence[float] = (), longest: float = 6.0) -> List[List[Tuple[int, int]]]:
    """spans = [(始まりの小節, 終わりの小節), …] のそれぞれに入るフレーズ。弱起は、長く重なるほうに入れる。どこにも重ならないものと、切れ目のはっきりしない所のものは入れない。"""
    out, strong = [[] for _ in spans], edges(tune)
    for a, b in phrases(tune, longest, lines, strong):
        first, stop = tune.at[a] / tune.per, (tune.at[b - 1] + 1) / tune.per
        shared = [min(stop, y) - max(first, x) for x, y in spans]
        if shared and max(shared) > 0:
            out[int(np.argmax(shared))].append((a, b))
    return [own if own and np.mean([strong[a] for a, _ in own if a] or [0.0]) >= CLEAR else [] for own in out]


def melody(song: Optional[SongMap], lead: Optional[Lead]) -> Dict[str, Any]:
    """歌詞を書く前の目安。曲の区切りごとに、1 行ぶんの小節で主旋律の音がいくつ鳴るか (notes) と、のばす音を割って乗せられる文字の数 (most)。
    phrases = その区切りの、フレーズごとの始まりと音の数 (切れ目のはっきりした所だけ)。弱起の曲や、1 行の中で旋律が切れる曲では、こちらに合わせて書くと、言葉の切れ目が旋律とそろう。
    bars = 1 行の小節の数 (倍の速さとみる曲では、倍の速さで数えたもの)"""
    if song is None or song.strong < MIN_CONFIDENCE:
        raise CannotPlace(NOT_IN_FOUR)
    if not lead:
        raise CannotPlace("主旋律を読めませんでした。GPU をほかの作業が使っているか、旋律を読み取れない曲です。少し待って、もう一度押してください")
    tune = Tune(song, lead)
    per, spans, parts, heads = line_bars(song, tune), [(s.bar, s.bar + s.bars) for s in sections(song)], [], []
    for bar, end in spans:
        counts = [(at, *tune.count(at, min(per, end - at))) for at in range(bar, end, per)]
        heads += [at for at, _, _ in counts]
        parts.append({"start": round(song.time(bar), 2), "end": round(song.time(end), 2),
                      "lines": [{"start": round(song.time(at), 2), "notes": notes, "most": most} for at, notes, most in counts]})
    seconds = per * BEATS * 60 / song.tempo
    for part, own in zip(parts, parted(tune, spans, heads, 1.25 * seconds)):
        part["phrases"] = [{"start": round(song.time(tune.at[a] / tune.per), 2), "notes": b - a} for a, b in own]
    return {"bars": per * finely(song, lead), "seconds": round(seconds, 1), "parts": parts}


def spaced(text: str, line: List[Mora], phonemes_for: Callable) -> List[List[Mora]]:
    """その行を、歌詞の空白で分けたもの。語だけを読むと助詞の「は・へ」が変わることがある (あすへ 行こう) ので、読みは行のものを使い、文字の数で分ける。数が合わない行は、分けない。"""
    ends = np.cumsum([0, *(len(to_morae(to_kana(word), phonemes_for)) for word in text.split())])
    return [line[a:b] for a, b in zip(ends, ends[1:]) if b > a] if ends[-1] == len(line) else [line]


def reading(text: str, line: List[Mora], phonemes_for: Callable) -> str:
    """その行を歌うときの読み。空白で区切って読んでも同じなら、歌詞と同じ所に空白を入れて見やすくする。"""
    return " ".join("".join(m.kana for m in part) for part in spaced(text, line, phonemes_for))


def preview(lyrics: str, song: Optional[SongMap], phonemes_for: Callable, lead: Optional[Lead] = None) -> Dict[str, Any]:
    """始める前に見せる、歌うセクションの位置 (overlay_sections.preview と同じ形)。

    tuned = 主旋律も見て置いたか。unfit = 主旋律の音の数と、文字の数が合わない行 (そのままでも作れるが、早口になるか、間延びする)
    readings = 漢字や数字のある行を、どう読んで歌うか。違う読みになる言葉は、歌詞にかなで書いてもらう
    literal = かなだけの行で、助詞らしい「は・へ」のあるもの (書いたとおり「は・へ」と歌う) と、「わ・え」に書き直した行 (better)
    lines = 歌詞の空白で分けた文字の数 (morae) と、そこで鳴る主旋律のフレーズごとの音の数 (phrases。切れ目のはっきりしない所では、行ぜんぶの音の数)。続けて歌う回数だけ並ぶ
    """
    tune, sections, spans = Tune(song, lead) if song and lead else None, [], []
    for k, s in enumerate(place_lyrics(lyrics, song, phonemes_for, lead), 1):
        unfit, lines = [], []
        for j in range(len(s.block.lines) * s.at.times):
            at, long = s.at.line(j, len(s.block.lines) * s.at.times)
            text, line = s.block.lines[j % len(s.block.lines)], s.lines[j % len(s.block.lines)]
            lines.append({"line": text, "morae": [len(part) for part in spaced(text, line, phonemes_for)], "phrases": [int(np.sum((tune.at >= tune.per * (s.at.bar + at)) & (tune.at < tune.per * (s.at.bar + at + long))))] if tune else []})
            spans.append((s.at.bar + at, s.at.bar + at + long))
        for j, (text, morae) in enumerate(zip(s.block.lines, s.block.morae)) if tune else ():
            at, long = s.at.line(j, len(s.block.lines) * s.at.times)
            least, most = tune.room(s.at.bar + at, long)
            if morae > most + 1 or 2 * morae < least:             # 1 文字の余りは、音を割って歌える (練習曲の 17 文字と 16 音は、合格線を全部通った)
                unfit.append({"line": text, "morae": morae, "least": least, "most": most})
        sections.append({"label": s.written["label"] or f"区間 {k}", "row": s.written.get("row"), "start": round(song.time(s.at.bar), 2), "end": round(song.time(s.at.bar + s.at.bars), 2),
                         "first_line": s.block.lines[0], "n_lines": len(s.block.lines), "times": s.at.times, "timed": s.written["time"] is not None,
                         "ignored": bool(s.written.get("ignored")), "unfit": unfit, "lines": lines,
                         "readings": [{"line": text, "kana": reading(text, line, phonemes_for)} for text, line in zip(s.block.lines, s.lines) if not only_kana(text)],
                         "literal": [{"line": text, "better": better} for text in s.block.lines if only_kana(text) for better in [spoken_particles(text)] if better]})
    for line, own in zip([line for s in sections for line in s["lines"]], parted(tune, spans, [first for first, _ in spans]) if tune else ()):
        line["phrases"] = [b - a for a, b in own] or line["phrases"]
    return {"placement": "map", "tuned": tune is not None, "sections": sections}
