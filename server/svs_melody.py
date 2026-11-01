"""採譜した旋律を「歌える 1 本の歌メロ」に整え、歌詞の行を割り当てる。

SheetSage2 の出力は音符・拍・小節頭・曲の構成をすべて原曲の絶対時刻 (秒) で持つ。
その時刻をそのまま歌の時刻に使うので、合成した歌は後から位置合わせをしなくても原曲に同期する。

    旋律 (楽器の主旋律 or 既存の歌)
      → 声域に収める (曲全体をオクターブ移動 → はみ出した音だけ折り返す)
      → 歌える区間 (イントロ・間奏・アウトロ以外) の小節を、歌詞 1 行ぶんの枠に区切る
      → 枠ごとに、拍を等分した格子の上へモーラの数だけ音符を置き、その時刻の旋律の高さを採る

楽器の旋律は歌には細かすぎることが多い (16 分音符の連続など)。音符をそのまま使わず、
モーラが入る最も粗い格子 (8 分音符など) で旋律をなぞることで、歌える速さに落とす。
"""
from __future__ import annotations

import bisect
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Dict, List, Optional, Sequence, Tuple

from diffsinger_engine import SungNote
from svs_lyrics import Mora

# 歌が入らない区間 (SheetSage2 の構成ラベル)。
NON_VOCAL_SECTIONS = {"silence", "intro", "outro", "interlude", "fade-out", "instrumental",
                      "inst", "solo", "preshot"}
MIN_NOTE_SEC = 0.11          # これより短い音符は子音と母音が入りきらない
TARGET_MORA_SEC = 0.34       # 1 モーラの長さの目安 (テンポ 90〜120 の 8 分音符前後)
FASTEST_MORA_SEC = 0.16      # これより速い割り当ては早口すぎて聞き取れない
GRID_PER_BEAT = (0.5, 1, 2, 4)  # 歌の音符を置く格子 (1 拍あたりの点数): 2 拍 / 拍 / 8 分 / 16 分
MAX_LEAP_SEMITONES = 7       # これを超える跳躍はオクターブ違いに寄せる
BARS_PER_LINE_CHOICES = (1, 2, 4, 8)


class MelodyError(RuntimeError):
    """歌メロを作れない。メッセージはそのまま UI に出す。"""


@dataclass
class MelodyNote:
    start: float
    end: float
    pitch: int


@dataclass
class Transcription:
    notes: List[MelodyNote]
    source: str                                   # "vocal" | "instrumental"
    beats: List[Tuple[float, int]]                # (時刻, 小節内の拍番号 1 始まり)
    downbeats: List[float]
    sections: List[Tuple[float, float, str]]
    duration: float
    key: Optional[str] = None


@dataclass
class VocalPlan:
    phrases: List[List[SungNote]]                 # 1 行 = 1 フレーズ
    warnings: List[str] = field(default_factory=list)
    info: Dict[str, object] = field(default_factory=dict)


# ── SheetSage2 の出力を読む ──────────────────────────────────────────────────

def _read_rows(path: Path) -> List[List[str]]:
    if not path.exists():
        return []
    return [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _read_melody(path: Path) -> List[MelodyNote]:
    notes = [MelodyNote(float(r[0]), float(r[1]), int(float(r[2]))) for r in _read_rows(path)
             if len(r) >= 3]
    return sorted((n for n in notes if n.end > n.start), key=lambda n: n.start)


def load_sheetsage(directory: Path, prefer: str = "auto", time_offset: float = 0.0) -> Transcription:
    """SheetSage2 の出力フォルダから旋律と拍・構成を読む。

    prefer: "vocal" (既存の歌・仮歌をなぞる) / "instrumental" (楽器の主旋律) /
            "auto" (歌が十分に採れていれば歌、無ければ楽器)。
    time_offset: 採譜の時刻すべてに足す秒数 (正で遅らせる)。SheetSage2 の時刻は実際の音の
            立ち上がりより少し早いので、呼び出し側が補正値を渡す (core/config.py 参照)。
    """
    directory = Path(directory)

    def at(seconds: float) -> float:
        return max(0.0, seconds + time_offset)

    vocal = [MelodyNote(at(n.start), at(n.end), n.pitch)
             for n in _read_melody(directory / "melody_vocal.lab")]
    instrumental = [MelodyNote(at(n.start), at(n.end), n.pitch)
                    for n in _read_melody(directory / "melody_instrumental.lab")]
    if prefer == "auto":
        # 歌の無いインストでも数音だけ歌と誤認されることがあるので、量で判断する。
        prefer = "vocal" if len(vocal) >= max(8, len(instrumental) // 2) else "instrumental"
    notes = vocal if prefer == "vocal" else instrumental
    if not notes:
        label = "歌（ボーカル）" if prefer == "vocal" else "楽器"
        raise MelodyError(f"この音源から{label}の旋律を採譜できませんでした。")
    duration = max(n.end for n in vocal + instrumental)
    result_path = directory / "result.json"
    if result_path.exists():
        try:
            duration = float(json.loads(result_path.read_text(encoding="utf-8"))["duration_seconds"])
        except Exception:  # noqa: BLE001 - 尺は音符の終わりで代用できる
            pass
    key_rows = _read_rows(directory / "key.lab")
    return Transcription(
        notes=notes, source=prefer,
        beats=[(at(float(r[0])), int(float(r[1]))) for r in _read_rows(directory / "beat.lab")
               if len(r) >= 2],
        downbeats=[at(float(r[0])) for r in _read_rows(directory / "downbeat.lab")],
        sections=[(at(float(r[0])), at(float(r[1])), r[2].strip())
                  for r in _read_rows(directory / "structure.lab") if len(r) >= 3],
        duration=duration,
        key=key_rows[0][2].strip() if key_rows and len(key_rows[0]) >= 3 else None,
    )


# ── 声域 ────────────────────────────────────────────────────────────────────

def _fit_range(notes: Sequence[MelodyNote], low: int, high: int) -> Tuple[List[MelodyNote], int]:
    """旋律の形を保つため、まず曲全体をオクターブ単位で動かし、残った音だけを折り返す。"""
    def coverage(shift: int) -> float:
        return sum(n.end - n.start for n in notes if low <= n.pitch + shift <= high)

    shift = max((-24, -12, 0, 12, 24), key=lambda s: (coverage(s), -abs(s)))
    fitted = []
    for n in notes:
        pitch = n.pitch + shift
        while pitch > high:
            pitch -= 12
        while pitch < low:
            pitch += 12
        fitted.append(MelodyNote(n.start, n.end, pitch))
    return fitted, shift


def _smooth_leaps(notes: List[SungNote], low: int, high: int) -> None:
    """折り返しや間引きで生じた大きな跳躍を、オクターブ違いの近い音に寄せる。"""
    for prev, cur in zip(notes, notes[1:]):
        if cur.pitch - prev.pitch > MAX_LEAP_SEMITONES and cur.pitch - 12 >= low - 2:
            cur.pitch -= 12
        elif prev.pitch - cur.pitch > MAX_LEAP_SEMITONES and cur.pitch + 12 <= high + 2:
            cur.pitch += 12


# ── 小節と枠 ────────────────────────────────────────────────────────────────

def _bars(tr: Transcription) -> List[Tuple[float, float]]:
    """小節 (開始, 終了) の列。小節頭が採れていなければ拍 4 つごとに区切る。"""
    downbeats = sorted(tr.downbeats)
    if len(downbeats) < 2:
        beat_times = [t for t, _ in tr.beats]
        downbeats = beat_times[::4]
    if len(downbeats) < 2:
        raise MelodyError("この音源から拍・小節を検出できませんでした。")
    bar = median(b - a for a, b in zip(downbeats, downbeats[1:]))
    bars = list(zip(downbeats, downbeats[1:]))
    # 最後の小節頭から曲の終わりまでも、1 小節ぶんあれば小節として扱う。
    if tr.duration - downbeats[-1] >= 0.75 * bar:
        bars.append((downbeats[-1], min(tr.duration, downbeats[-1] + bar)))
    return bars


def _singable_regions(tr: Transcription, bars: Sequence[Tuple[float, float]]) -> List[List[Tuple[float, float]]]:
    """歌える小節を、構成の区切りごとのまとまりにする (枠は区切りをまたがない)。"""
    def section_of(t: float) -> Optional[int]:
        for index, (start, end, _) in enumerate(tr.sections):
            if start <= t < end:
                return index
        return None

    def regions(skip: set) -> List[List[Tuple[float, float]]]:
        out: List[List[Tuple[float, float]]] = []
        previous = object()
        for bar in bars:
            section = section_of((bar[0] + bar[1]) / 2)
            label = tr.sections[section][2] if section is not None else ""
            if label in skip:
                previous = object()
                continue
            if section != previous:
                out.append([])
                previous = section
            out[-1].append(bar)
        return out

    # 全体が「instrumental」等と判定された曲でも歌えるよう、除外を段階的に緩める。
    for skip in (NON_VOCAL_SECTIONS, {"silence", "intro", "outro", "fade-out"}, set()):
        found = [r for r in regions(skip) if r]
        if found:
            return found
    return []


def _slots(regions: Sequence[Sequence[Tuple[float, float]]], per_line: int,
           bar_sec: float) -> List[Tuple[float, float]]:
    """歌える小節を per_line 小節ずつの枠 (歌詞 1 行ぶん) に区切る。"""
    slots = []
    for region in regions:
        for index in range(0, len(region), per_line):
            group = region[index: index + per_line]
            # 端数は半分以上あれば 1 行ぶんとして使う。区切りの手前には 1 小節に満たない
            # 半端な小節が採譜されることがあるので、小節の数ではなく長さで判断する。
            if group[-1][1] - group[0][0] >= 0.5 * per_line * bar_sec:
                slots.append((group[0][0], group[-1][1]))
    return slots


def _breath(meter: "_Meter", per_line: int, bar_sec: float) -> float:
    """行の終わりに空ける息継ぎの間 (1 拍、ただし枠の 1/4 まで)。"""
    return min(meter.beat, 0.25 * per_line * bar_sec)


def _has_melody(melody: Sequence[MelodyNote], start: float, end: float) -> bool:
    return any(n.start < end and n.end > start for n in melody)


def _capacity(meter: "_Meter", start: float, end: float) -> int:
    """聞き取れる速さ (1 モーラ FASTEST_MORA_SEC 以上) で [start, end) に置ける音符の数。"""
    return max([len(meter.grid(start, end, per_beat)) for per_beat in GRID_PER_BEAT
                if meter.beat / per_beat >= FASTEST_MORA_SEC] or [0])


def _choose_bars_per_line(regions, meter: "_Meter", bar_sec: float, line_morae: Sequence[int],
                          melody: Sequence[MelodyNote]) -> int:
    """歌詞 1 行に使う小節数を選ぶ。

    優先順: 聞き取れる速さで歌えること > 歌える行数が多いこと > 1 モーラの長さが目安に近いこと。
    全行を入れるために早口にするより、入る行だけを聞き取れる速さで歌う (入らなかった行は警告で知らせる)。
    """
    beats_per_bar = max(1, round(bar_sec / meter.beat))
    best, best_key = BARS_PER_LINE_CHOICES[-1], None
    for per_line in BARS_PER_LINE_CHOICES:
        window_beats = per_line * beats_per_bar - 1   # 行末の息継ぎに 1 拍
        if window_beats < 1:
            continue

        def mora_seconds(morae: int) -> float:
            """その行を歌うのに要る格子の細かさ (16 分でも入らなければ 0)。"""
            for per_beat in GRID_PER_BEAT:
                if window_beats * per_beat >= morae:
                    return meter.beat / per_beat
            return 0.0

        typical = mora_seconds(int(median(line_morae)))
        too_fast = mora_seconds(max(line_morae)) < FASTEST_MORA_SEC   # 最も長い行が早口になり過ぎる
        breath = _breath(meter, per_line, bar_sec)
        usable = [s for s in _slots(regions, per_line, bar_sec) if _has_melody(melody, s[0], s[1] - breath)]
        unsung = max(0, len(line_morae) - len(usable))
        key = (too_fast, unsung, abs(math.log(typical / TARGET_MORA_SEC)) if typical else 20.0)
        if best_key is None or key < best_key:
            best, best_key = per_line, key
    return best


# ── 枠の中に歌の音符を置く ──────────────────────────────────────────────────

class _Meter:
    """拍の格子。採譜された拍の実時刻を使うので、テンポが揺れる曲でも歌が拍に乗る。"""

    def __init__(self, tr: Transcription) -> None:
        self.times = [t for t, _ in tr.beats]
        self.numbers = [n for _, n in tr.beats]
        self.beat = median(b - a for a, b in zip(self.times, self.times[1:])) if len(self.times) > 1 else 0.5

    def weight(self, t: float) -> float:
        """時刻 t がどれだけ強い拍か (小節頭 4 > 拍 3 > 8 分裏 2 > 16 分 1)。"""
        if not self.times:
            return 1.0
        index = min(max(bisect.bisect_right(self.times, t + 1e-6) - 1, 0), len(self.times) - 1)
        position = (t - self.times[index]) / self.beat * 4          # 16 分音符の何個目か
        sixteenth = round(position)
        if abs(position - sixteenth) > 0.3:
            return 0.5                                               # 3 連符など、格子に乗らない音
        if sixteenth % 4 == 0:
            index = min(max(index + sixteenth // 4, 0), len(self.numbers) - 1)
            return 4.0 if self.numbers[index] == 1 else 3.0
        return 2.0 if sixteenth % 2 == 0 else 1.0

    def grid(self, start: float, end: float, per_beat: float) -> List[float]:
        """[start, end) を 1 拍あたり per_beat 個 (0.5 = 2 拍に 1 個) に区切った時刻。"""
        beats = [t for t in self.times if start - 0.05 <= t < end - 0.05]
        if len(beats) < 2 or abs(beats[0] - start) > 0.05:
            # 拍が採れていない、または枠が拍に乗っていない: 一定のテンポとみなす。
            beats = [start + k * self.beat for k in range(max(1, round((end - start) / self.beat)))]
        if per_beat < 1:
            return beats[::2]
        edges = beats + [beats[-1] + (beats[-1] - beats[-2] if len(beats) > 1 else self.beat)]
        divisions = int(per_beat)
        points = [a + (b - a) * k / divisions for a, b in zip(edges, edges[1:]) for k in range(divisions)]
        return [p for p in points if p < end - MIN_NOTE_SEC]


def _fit_to_grid(melody: Sequence[MelodyNote], starts: Sequence[float], count: int, start: float,
                 end: float, meter: _Meter) -> List[MelodyNote]:
    """枠 [start, end) の拍の格子に count 個の音符を置き、その時刻に鳴っている旋律の高さを採る。

    楽器の旋律の音符をそのまま使うと 16 分音符の連続にモーラが乗って聞き取れなくなる。
    count 個が入る最も粗い格子 (2 拍 → 拍 → 8 分 → 16 分) を選び、余る格子点は
    旋律の音の頭と強拍を優先して残す (間引かれた点は前の音符が伸びる)。
    """
    points: List[float] = []
    for per_beat in GRID_PER_BEAT:
        points = meter.grid(start, end, per_beat)
        if len(points) >= count:
            break

    def score(t: float) -> float:
        index = bisect.bisect_left(starts, t - 0.045)
        has_onset = index < len(starts) and starts[index] <= t + 0.045
        return (2.0 if has_onset else 0.0) + meter.weight(t)

    # 先頭の格子点 (枠の頭) は必ず使う。同点なら前の方を残し、行末の音を長くする。
    onsets = points[:1] + sorted(sorted(points[1:], key=lambda t: (-score(t), t))[: count - 1])
    notes: List[MelodyNote] = []
    for index, onset in enumerate(onsets):
        until = onsets[index + 1] if index + 1 < len(onsets) else end
        at = bisect.bisect_right(starts, onset + 0.02) - 1
        if at >= 0 and melody[at].end > onset + 0.02:
            pitch = melody[at].pitch                    # その時刻に鳴っている音
        elif at + 1 < len(melody) and melody[at + 1].start < until:
            pitch = melody[at + 1].pitch                # 休符なら、この音符の間に始まる次の音
        else:
            pitch = notes[-1].pitch if notes else melody[min(at + 1, len(melody) - 1)].pitch
        notes.append(MelodyNote(onset, until, pitch))
    return notes


# ── 計画 ────────────────────────────────────────────────────────────────────

def plan_vocal_line(tr: Transcription, lines: Sequence[Sequence[Mora]], *, range_low: int = 60,
                    range_high: int = 74, bars_per_line: Optional[int] = None) -> VocalPlan:
    """歌詞の各行を曲の小節に割り当て、歌う音符の列 (行ごと) を作る。"""
    plan = VocalPlan(phrases=[])
    bars = _bars(tr)
    bar_sec = median(b - a for a, b in bars)
    regions = _singable_regions(tr, bars)
    if not regions:
        raise MelodyError("歌を入れられる区間が見つかりませんでした。")
    meter = _Meter(tr)
    melody, shift = _fit_range(tr.notes, range_low, range_high)
    starts = [n.start for n in melody]
    if bars_per_line not in BARS_PER_LINE_CHOICES:
        bars_per_line = _choose_bars_per_line(regions, meter, bar_sec, [len(line) for line in lines],
                                              melody)
    slots = _slots(regions, bars_per_line, bar_sec)
    breath = _breath(meter, bars_per_line, bar_sec)
    full_slot = bars_per_line * bar_sec

    line_index, dropped_morae, silent_slots, short_slots = 0, 0, 0, 0
    fast_lines: List[int] = []
    for slot_start, slot_end in slots:
        if line_index >= len(lines):
            break
        sing_end = slot_end - breath
        if not _has_melody(melody, slot_start, sing_end):
            silent_slots += 1
            continue  # 旋律が鳴っていない枠は飛ばし、同じ行を次の枠で歌う
        line = list(lines[line_index])
        if slot_end - slot_start < 0.8 * full_slot and len(line) > _capacity(meter, slot_start, sing_end):
            short_slots += 1
            continue  # 区切りの手前の半端な枠。この行は聞き取れる速さでは入らないので次の枠で歌う
        line_index += 1
        fitted = _fit_to_grid(melody, starts, len(line), slot_start, sing_end, meter)
        dropped_morae += len(line) - len(fitted)
        if any(n.end - n.start < FASTEST_MORA_SEC for n in fitted):
            fast_lines.append(line_index)
        phrase = [SungNote(n.start, n.end, n.pitch, mora.kana, list(mora.phonemes))
                  for n, mora in zip(fitted, line)]
        _smooth_leaps(phrase, range_low, range_high)
        plan.phrases.append(phrase)

    if not plan.phrases:
        raise MelodyError("歌える区間に旋律がありませんでした。")
    if line_index < len(lines):
        unused = [f"{count} 行ぶんは{why}" for count, why in
                  ((silent_slots, "旋律が鳴っておらず"), (short_slots, "短すぎて")) if count]
        reason = (f"1 行 {bars_per_line} 小節で歌える区間 {len(slots)} 行ぶんのうち、"
                  f"{'、'.join(unused)}使えません" if unused else
                  f"1 行 {bars_per_line} 小節で、歌える区間が {len(slots)} 行ぶんしかありません")
        plan.warnings.append(
            f"歌詞 {len(lines)} 行のうち {line_index} 行までを割り当てました（{reason}）。")
    if fast_lines:
        plan.warnings.append(
            f"{'・'.join(str(n) for n in fast_lines)} 行目は文字数が多く、早口になっています"
            "（行を分けるか、1 行あたりの小節数を増やしてください）。")
    if dropped_morae:
        plan.warnings.append(
            f"音符が足りず、行末の合計 {dropped_morae} モーラを省きました（歌詞を短くするか、"
            "1 行あたりの小節数を増やしてください）。")
    last_end = plan.phrases[-1][-1].end
    if tr.duration - last_end > 4 * bar_sec:
        plan.warnings.append(
            f"歌は {last_end:.0f}秒 で終わり、それ以降（{tr.duration:.0f}秒 まで）はインストのみです。")
    plan.info = {
        "melody_source": tr.source, "key": tr.key, "octave_shift": shift // 12,
        "bars_per_line": bars_per_line, "bar_seconds": round(bar_sec, 3),
        "lines_total": len(lines), "lines_sung": len(plan.phrases),
        "notes_in_melody": len(tr.notes), "notes_sung": sum(len(p) for p in plan.phrases),
    }
    return plan
