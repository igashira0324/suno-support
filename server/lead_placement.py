"""インストの主旋律をなぞって歌うときの、歌詞の置き場所。

「ACE Music」タブで始める前に確かめるとき (song_vocal_service.where) と、作るとき (research/vocal_add_v3/compose_song.py plan) の
両方がここを使う。同じ決め方なので、確かめた位置のとおりに歌う。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

from lead_melody import lead_notes
from overlay_sections import MIN_CONFIDENCE, _blocks, set_times
from song_map import BEATS, FASTEST, RATE_LIMIT, LyricBlock, Placement, SongMap, Tune, analyze_file, finely, place, sections
from svs_lyrics import LyricsError, Mora, only_kana, parse_lyrics, split_lines, to_kana, to_morae

Lead = Sequence[Tuple[float, float, int]]
EARLY = 0.02                      # 採譜の時刻は 8〜26 ms 早い (research/vocal_add_v4/follow_lead.py と同じ値)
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
    """採譜の主旋律 [(始まり秒, 終わり秒, 高さ), …]。heads = 同じ採譜が読んだ小節の頭 (秒)。"""
    heads: Tuple[float, ...] = ()


def lead_in(lab: Path) -> Heard:
    """採譜の主旋律と小節の頭。時刻は、伴奏で鳴っている時刻に直したもの。"""
    lead, heads = Heard((start + EARLY, end + EARLY, pitch) for start, end, pitch in lead_notes(lab)), lab.with_name("downbeat.lab")
    if heads.exists():
        lead.heads = tuple(float(row.split()[0]) + EARLY for row in heads.read_text(encoding="utf-8").splitlines() if row.strip())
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


def map_of(audio, lead: Optional[Lead] = None) -> Optional[SongMap]:
    """伴奏の地図。どこが 1 拍目かを伴奏だけでは決めきれない曲 (手元の 35 曲のうち 3 曲) は、採譜の小節の頭と主旋律で決める。"""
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


def melody(song: Optional[SongMap], lead: Optional[Lead]) -> Dict[str, Any]:
    """歌詞を書く前の目安。曲の区切りごとに、1 行ぶんの小節で主旋律の音がいくつ鳴るか (notes) と、のばす音を割って乗せられる文字の数 (most)。
    bars = 1 行の小節の数 (倍の速さとみる曲では、倍の速さで数えたもの)"""
    if song is None or song.strong < MIN_CONFIDENCE:
        raise CannotPlace(NOT_IN_FOUR)
    if not lead:
        raise CannotPlace("主旋律を読めませんでした。GPU をほかの作業が使っているか、旋律を読み取れない曲です。少し待って、もう一度押してください")
    tune = Tune(song, lead)
    per, parts = line_bars(song, tune), []
    for s in sections(song):
        end = s.bar + s.bars
        counts = [(bar, *tune.count(bar, min(per, end - bar))) for bar in range(s.bar, end, per)]
        parts.append({"start": round(song.time(s.bar), 2), "end": round(song.time(end), 2),
                      "lines": [{"start": round(song.time(bar), 2), "notes": notes, "most": most} for bar, notes, most in counts]})
    return {"bars": per * finely(song, lead), "seconds": round(per * BEATS * 60 / song.tempo, 1), "parts": parts}


def reading(text: str, line: List[Mora], phonemes_for: Callable) -> str:
    """その行を歌うときの読み。空白で区切って読んでも同じなら、歌詞と同じ所に空白を入れて見やすくする。"""
    sung = "".join(m.kana for m in line)
    parts = ["".join(m.kana for m in to_morae(to_kana(part), phonemes_for)) for part in text.split()]
    return " ".join(parts) if "".join(parts) == sung else sung


def preview(lyrics: str, song: Optional[SongMap], phonemes_for: Callable, lead: Optional[Lead] = None) -> Dict[str, Any]:
    """始める前に見せる、歌うセクションの位置 (overlay_sections.preview と同じ形)。

    tuned = 主旋律も見て置いたか。unfit = 主旋律の音の数と、文字の数が合わない行 (そのままでも作れるが、早口になるか、間延びする)
    readings = 漢字や数字のある行を、どう読んで歌うか。違う読みになる言葉は、歌詞にかなで書いてもらう
    """
    tune, sections = Tune(song, lead) if song and lead else None, []
    for k, s in enumerate(place_lyrics(lyrics, song, phonemes_for, lead), 1):
        unfit = []
        for j, (text, morae) in enumerate(zip(s.block.lines, s.block.morae)) if tune else ():
            least, most = tune.room(s.at.bar + j * s.at.bars_per_line, s.at.bars_per_line)
            if morae > most + 1 or 2 * morae < least:             # 1 文字の余りは、音を割って歌える (練習曲の 17 文字と 16 音は、合格線を全部通った)
                unfit.append({"line": text, "morae": morae, "least": least, "most": most})
        sections.append({"label": s.written["label"] or f"区間 {k}", "row": s.written.get("row"), "start": round(song.time(s.at.bar), 2), "end": round(song.time(s.at.bar + s.at.bars), 2),
                         "first_line": s.block.lines[0], "n_lines": len(s.block.lines), "times": s.at.times, "timed": s.written["time"] is not None,
                         "ignored": bool(s.written.get("ignored")), "unfit": unfit,
                         "readings": [{"line": text, "kana": reading(text, line, phonemes_for)} for text, line in zip(s.block.lines, s.lines) if not only_kana(text)]})
    return {"placement": "map", "tuned": tune is not None, "sections": sections}
