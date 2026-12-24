"""YuE2 / SheetSage2 の 2 声部 ABC を扱う小道具 (公式 abc_tools の方言に限る)。

    - セクション (`% chorus` コメントで区切られたグループ) ごとの Vocal 音符数
    - 純インストの採譜で Ins 声部にだけ入った旋律を Vocal 声部へ写す (オクターブ調整つき)
    - 歌詞のモーラ数と譜面の音符数の突き合わせ

SheetSage2 は歌の無い録音の旋律を楽器トラック (Ins) に書き、Vocal は全休符にする仕様
(技術報告 arXiv 2610.05336)。YuE2 が歌うのは Vocal 声部なので、そのままでは歌が乗らない。
ここでは構造 (行の並び) だけを扱い、音符の妥当性の検証は公式 abc_tools.parse_abc に任せる。
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

HEADER_LINES = 8
# 歌が入らないのが普通のセクション。ここは Vocal を休符のまま残す。
SKIP_SECTIONS = {"intro", "outro", "interlude", "instrumental", "inst", "solo", "break"}
TOKEN = re.compile(
    r'"(?P<chord>[^"\n]*)"|\[K:(?P<key>[^\]\n]+)\]|'
    r"(?P<acc>\^\^|__|\^|_|=)?(?P<note>[A-Ga-gz])(?P<oct>[,']*)(?P<duration>[0-9]*)(?P<tie>-?)"
)
NATURAL = dict(zip("CDEFGAB", (0, 2, 4, 5, 7, 9, 11)))
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


class AbcDialectError(ValueError):
    """公式方言の行構造 (ヘッダ 8 行 + `V: Vocal` / `V: Ins` の組) になっていない。"""


@dataclass
class Group:
    section: str
    vocal_line: int
    ins_line: int


_WOMAN = re.compile(r"\b(female|woman|women|girls?)\b|女")
_MAN = re.compile(r"\b(male|man|men|boys?)\b|男")       # 語として見る ("human voice" や "German" は男声の指定ではない)


def vocal_target_midi(style: Optional[str]) -> int:
    """スタイル文から歌メロの目標中央値を決める。女性 F4 (65) / 男性 A3 (57) / 不明 D4 (62)。"""
    lower = (style or "").lower()
    if _WOMAN.search(lower):
        return 65
    if _MAN.search(lower):
        return 57
    return 62


def midi_name(midi: float) -> str:
    value = int(round(midi))
    return f"{NOTE_NAMES[value % 12]}{value // 12 - 1}"


def split_groups(lines: List[str]) -> List[Group]:
    """abc_tools.parse と同じ歩き方で、各グループの Vocal / Ins 音楽行の行番号を集める。"""
    cursor = HEADER_LINES
    section = ""
    groups: List[Group] = []
    while cursor < len(lines):
        while cursor < len(lines) and lines[cursor].startswith("% "):
            section = lines[cursor][2:].strip().lower()
            cursor += 1
        if cursor >= len(lines):
            break
        indexes: Dict[str, int] = {}
        for name in ("Vocal", "Ins"):
            if lines[cursor] != f"V: {name}":
                raise AbcDialectError(f"line {cursor + 1}: expected 'V: {name}', got {lines[cursor]!r}")
            cursor += 1
            while cursor < len(lines) and lines[cursor].startswith(("M:", "K:")):
                cursor += 1
            if cursor >= len(lines):
                raise AbcDialectError(f"{name}: missing music line")
            indexes[name] = cursor
            cursor += 1
        groups.append(Group(section, indexes["Vocal"], indexes["Ins"]))
    return groups


def iter_notes(line: str) -> List[Tuple[int, bool]]:
    """音楽行の音符を (MIDI 番号 (臨時記号は無視), タイで前の音から続いているか) の列にする。"""
    notes: List[Tuple[int, bool]] = []
    tied = False
    for match in TOKEN.finditer(line):
        if match.group("chord") is not None or match.group("key") is not None:
            continue
        note = match.group("note")
        if note == "z":
            tied = False
            continue
        octave = match.group("oct")
        midi = 60 + NATURAL[note.upper()] + (12 if note.islower() else 0)
        midi += 12 * (octave.count("'") - octave.count(","))
        notes.append((midi, tied))
        tied = bool(match.group("tie"))
    return notes


def count_notes(line: str) -> int:
    """鳴る音符の数 (タイで繋いだ音は 1 つに数える)。"""
    return sum(1 for _, tied in iter_notes(line) if not tied)


def has_chords(line: str) -> bool:
    return any(m.group("chord") is not None for m in TOKEN.finditer(line))


def transpose_line(line: str, octaves: int) -> str:
    """音楽行の音符をオクターブ単位で移す (C, → C → c → c')。休符・コード・調号はそのまま。"""
    if octaves == 0:
        return line

    def shift(match: re.Match) -> str:
        if match.group("chord") is not None or match.group("key") is not None or match.group("note") == "z":
            return match.group(0)
        note = match.group("note")
        marks = match.group("oct")
        level = (1 if note.islower() else 0) + marks.count("'") - marks.count(",") + octaves
        letter = note.upper()
        new = letter + "," * (-level) if level <= 0 else letter.lower() + "'" * (level - 1)
        return (match.group("acc") or "") + new + (match.group("duration") or "") + (match.group("tie") or "")

    return TOKEN.sub(shift, line)


def _split(abc: str) -> Tuple[List[str], str]:
    text = abc.replace("\r\n", "\n")
    body = text.rstrip("\n")
    return body.split("\n"), text[len(body):]


def section_names(abc: str) -> List[str]:
    lines, _ = _split(abc)
    names: List[str] = []
    for group in split_groups(lines):
        if not names or names[-1] != group.section:
            names.append(group.section)
    return names


def vocal_note_counts(abc: str) -> List[Tuple[str, int]]:
    """セクション順の (名前, Vocal の音符数)。同名でも離れていれば別の項目 (2 回目のサビなど)。"""
    lines, _ = _split(abc)
    counts: List[Tuple[str, int]] = []
    for group in split_groups(lines):
        n = count_notes(lines[group.vocal_line])
        if counts and counts[-1][0] == group.section:
            counts[-1] = (group.section, counts[-1][1] + n)
        else:
            counts.append((group.section, n))
    return counts


def adopt_instrumental_melody(abc: str, *, octave_shift: Optional[int] = None, target_midi: int = 62,
                              skip_sections: set = SKIP_SECTIONS) -> Tuple[str, Dict[str, Any]]:
    """Vocal が全休符で Ins に旋律があるとき、Ins の旋律を Vocal 声部へ写す。

    octave_shift を省くと、採用する旋律の中央値が target_midi (既定 D4) に最も近づく
    オクターブ (±2 まで) を選ぶ。intro / outro などは休符のまま残す。
    戻り値は (譜面, 情報)。情報の adopted が False のときは譜面は変わらない。
    """
    lines, trailing = _split(abc)
    groups = split_groups(lines)
    info: Dict[str, Any] = {"adopted": False, "reason": "", "sections": [], "skipped": [],
                            "octave_shift": 0, "median_midi": None, "notes": 0, "target_midi": target_midi}
    if any(count_notes(lines[g.vocal_line]) for g in groups):
        info["reason"] = "vocal_has_notes"
        return abc, info
    if any(has_chords(lines[g.vocal_line]) for g in groups):
        # cot=full の譜面: コード記号は Vocal 声部に書かれる。旋律と合成する手段が無いので触らない。
        info["reason"] = "vocal_has_chords"
        return abc, info
    adoptable: List[Group] = []
    skipped: List[str] = []
    for group in groups:
        if group.section in skip_sections:
            if group.section not in skipped:
                skipped.append(group.section)
            continue
        if count_notes(lines[group.ins_line]) == 0:
            continue
        adoptable.append(group)
    info["skipped"] = skipped
    if not adoptable:
        info["reason"] = "ins_has_no_notes"
        return abc, info
    midis = [midi for g in adoptable for midi, tied in iter_notes(lines[g.ins_line]) if not tied]
    median = float(statistics.median(midis))
    if octave_shift is None:
        shift = int(max(-2, min(2, round((target_midi - median) / 12))))
    else:
        shift = int(octave_shift)
    for group in adoptable:
        lines[group.vocal_line] = transpose_line(lines[group.ins_line], shift)
    sections: List[str] = []
    for group in adoptable:
        name = group.section or "(無題)"
        if name not in sections:
            sections.append(name)
    info.update({"adopted": True, "sections": sections, "octave_shift": shift,
                 "median_midi": median, "notes": len(midis)})
    return "\n".join(lines) + trailing, info


def compare_lyrics_to_score(score_sections: List[Tuple[str, int]], lyric_sections: List[Tuple[str, int]],
                            tolerance: float = 0.2) -> Dict[str, Any]:
    """譜面の Vocal 音符数と歌詞のモーラ数を突き合わせる。

    歌のある節 (音符 > 0) と歌詞のある節の数が一致すれば位置で対応づけ、
    そうでなければ合計だけを比べる。許容差は max(2, tolerance × 音符数)。
    """
    score = [(name, n) for name, n in score_sections if n > 0]
    lyrics = [(name, n) for name, n in lyric_sections if n > 0]
    total_notes = sum(n for _, n in score)
    total_morae = sum(n for _, n in lyrics)
    if score and lyrics and len(score) == len(lyrics):
        mode = "by_position"
        pairs = list(zip(score, lyrics))
    else:
        mode = "total"
        pairs = [(("合計", total_notes), ("合計", total_morae))]
    rows: List[Dict[str, Any]] = []
    mismatched = 0
    for (score_name, notes), (lyric_name, morae) in pairs:
        diff = morae - notes
        allowed = max(2, int(round(tolerance * notes)))
        ok = notes > 0 and abs(diff) <= allowed
        if not ok:
            mismatched += 1
        rows.append({"score_section": score_name, "lyric_section": lyric_name, "notes": notes,
                     "morae": morae, "diff": diff, "ratio": (diff / notes) if notes else None, "ok": ok})
    return {"mode": mode, "rows": rows, "ok": mismatched == 0, "mismatched": mismatched,
            "total_notes": total_notes, "total_morae": total_morae}
