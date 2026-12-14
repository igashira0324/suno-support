"""YuE2 の歌声ステムを元インストの時間軸に合わせる (歌詞基準の整列)。

YuE2 は譜面経由の再生成なので、歌い出しの前に独自の前奏や「ララ」を歌い、全体のテンポも
数 % ずれる。RMS の無声部トリムは有声の前奏には効かない (2026-11-01 の実測: 19.4 秒の
「ララ」の後に歌詞が始まり、トリム量 0 秒のまま歌詞 1〜4 行しかミックスに入らなかった)。

    1. Whisper (単語タイムスタンプ) で、歌詞の各行がステムのどこで歌われたかを探す
    2. 最初に見つかった行の歌い出しを、譜面上のその行の最初の音符の時刻へ平行移動する
    3. 最後に見つかった行の終わりまでの長さを譜面の長さに合わせる (一様なテンポ補正、Rubber Band)

譜面の時刻は SheetSage2 の ABC を公式パーサで読んだ四分音符数 × テンポで出し、採譜時に測った
ABC と音声のずれ (abc_offset_seconds: 拍グリッドの小節頭が音声の先頭より前にあると負) を足す。
歌詞の行と譜面の音符の対応は「行ごとのモーラ数の累積 ∝ 音符番号」の近似 (±数音符)。
行が 1 つも見つからなければ None を返し、呼び出し側が無声部トリムに戻る。
"""
from __future__ import annotations

import difflib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from lyrics_ja import SECTION_TAG, process_line

logger = logging.getLogger("SunoArchitect.VocalAlign")

KANA_ONLY = re.compile(r"[^ぁ-ゖー]")
MIN_LINE_RATIO = 0.55          # 行とみなす最低類似度 (かな文字列の SequenceMatcher ratio)
MIN_LINE_KANA = 4              # これより短い行は探さない (誤マッチしやすい)
STRETCH_MIN, STRETCH_MAX = 0.85, 1.18   # これを超えるテンポ差は歌い方の違いとみなして補正しない
MIN_SPAN_SECONDS = 8.0         # テンポ補正に使う最短の区間


@dataclass
class LyricLine:
    index: int
    text: str
    kana: str
    morae: int


@dataclass
class Word:
    text: str
    start: float
    end: float
    kana: str = ""


@dataclass
class LineMatch:
    line: int
    start: float
    end: float
    ratio: float
    heard: str


@dataclass
class AlignmentPlan:
    shift_seconds: float                 # 伸縮後のステムに掛ける平行移動 (負で先頭を切る)
    stretch_factor: float                # pedalboard.time_stretch の係数 (1.0 で無補正、>1 で短くなる)
    matches: List[LineMatch]
    score_first_note: float              # 最初に見つかった行の、譜面上の最初の音符の時刻 (インスト基準, 秒)
    sung_first: float                    # その行がステムで歌われ始めた時刻 (秒)
    score_span: Optional[float] = None
    sung_span: Optional[float] = None
    warnings: List[str] = field(default_factory=list)

    @property
    def matched(self) -> bool:
        return bool(self.matches)

    def summary(self) -> Dict[str, Any]:
        return {
            "method": "lyrics",
            "shift_seconds": round(self.shift_seconds, 3),
            "stretch_factor": round(self.stretch_factor, 4),
            "tempo_ratio": round(self.sung_span / self.score_span, 4) if self.score_span and self.sung_span else None,
            "score_first_note": round(self.score_first_note, 3),
            "sung_first": round(self.sung_first, 3),
            "matched_lines": [m.line + 1 for m in self.matches],
            "line_matches": [{"line": m.line + 1, "start": round(m.start, 2), "end": round(m.end, 2),
                              "ratio": round(m.ratio, 2)} for m in self.matches],
        }


# ── 歌詞 ──────────────────────────────────────────────────────────────────
def _kana(text: str) -> str:
    try:
        return KANA_ONLY.sub("", process_line(text, particles=True, numbers=True, kana=True).kana)
    except Exception:  # noqa: BLE001 - 読めない語はかな部分だけで比べる
        return KANA_ONLY.sub("", text)


def lyric_lines(lyrics: str) -> List[LyricLine]:
    lines: List[LyricLine] = []
    for raw in lyrics.replace("\r\n", "\n").split("\n"):
        if not raw.strip() or SECTION_TAG.match(raw):
            continue
        processed = process_line(raw)
        lines.append(LyricLine(index=len(lines), text=raw.strip(), kana=KANA_ONLY.sub("", processed.kana),
                               morae=processed.morae))
    return lines


# ── Whisper ──────────────────────────────────────────────────────────────
def whisper_words(audio_path: Path, language: Optional[str] = "ja") -> List[Word]:
    """単語タイムスタンプ付きで文字起こしする。hallucination 対策に前文脈の条件付けは切る。"""
    import librosa
    import whisper_service

    duration = float(librosa.get_duration(path=str(audio_path)))
    result = whisper_service.get_whisper_service().transcribe_words(str(audio_path), language=language)
    words: List[Word] = []
    for segment in result.get("segments", []):
        for w in segment.get("words", []) or []:
            start, end = float(w.get("start", 0.0)), float(w.get("end", 0.0))
            if start >= duration - 0.05:
                continue  # 音声の長さを超える位置の語は幻覚 (末尾の繰り返し)
            text = str(w.get("word", "")).strip()
            if not text:
                continue
            words.append(Word(text=text, start=start, end=min(end, duration), kana=_kana(text)))
    return words


def whisper_words_cached(audio_path: Path, language: Optional[str] = "ja") -> List[Word]:
    """同じステムに何度も Whisper を掛けない (remix はこのキャッシュを使う)。"""
    cache = audio_path.with_suffix(".words.json")
    if cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            return [Word(**w) for w in data["words"]]
        except Exception as exc:  # noqa: BLE001 - 壊れたキャッシュは作り直す
            logger.info(f"Ignoring unreadable word cache {cache.name}: {exc}")
    words = whisper_words(audio_path, language=language)
    try:
        cache.write_text(json.dumps({"words": [w.__dict__ for w in words]}, ensure_ascii=False, indent=0),
                         encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        logger.info(f"Could not write word cache {cache.name}: {exc}")
    return words


# ── 歌詞の行 ↔ 歌われた位置 ──────────────────────────────────────────────
def match_lines(lines: List[LyricLine], words: List[Word]) -> List[LineMatch]:
    """各行のかな文字列に最も似た語の並びを、順序を保ったまま探す。"""
    kana_all = "".join(w.kana for w in words)
    owner: List[int] = []            # 連結かな文字列の各文字がどの語か
    for i, w in enumerate(words):
        owner += [i] * len(w.kana)
    matches: List[LineMatch] = []
    cursor = 0                       # 前の行の終わり (文字位置)。順序を保つ
    for line in lines:
        target = line.kana
        n = len(target)
        if n < MIN_LINE_KANA or cursor >= len(kana_all):
            continue
        best: Optional[Tuple[float, int, int]] = None
        for length in sorted({max(MIN_LINE_KANA, int(round(n * f))) for f in (0.8, 0.9, 1.0, 1.1, 1.2)}):
            for pos in range(cursor, max(cursor, len(kana_all) - length) + 1):
                window = kana_all[pos:pos + length]
                if not window:
                    continue
                ratio = difflib.SequenceMatcher(None, target, window, autojunk=False).ratio()
                if best is None or ratio > best[0]:
                    best = (ratio, pos, pos + len(window))
        if best is None or best[0] < MIN_LINE_RATIO:
            continue
        ratio, lo, hi = best
        first_word, last_word = words[owner[lo]], words[owner[min(hi, len(owner)) - 1]]
        matches.append(LineMatch(line=line.index, start=first_word.start, end=last_word.end, ratio=ratio,
                                 heard="".join(w.text for w in words[owner[lo]:owner[min(hi, len(owner)) - 1] + 1])))
        cursor = hi
    return matches


def match_lines_global(lines: List[LyricLine], words: List[Word], per_line: int = 6) -> List[LineMatch]:
    """match_lines の全体最適版: 行ごとに候補位置を複数持ち、順序を保つ組み合わせのうち類似度の合計が最大のものを選ぶ。

    match_lines は前の行の終わりから先だけを順に探すので、1 行を後ろの似た箇所に取り違えると
    その間の行をすべて落とす。3 分の歌声 (2026-11-15) では、別の書き起こしで 24 行中 22 行が
    6 割以上一致していたテイクを 11 行と数えた。こちらは歌付与の採点と区間の位置決めに使う。
    """
    kana_all = "".join(w.kana for w in words)
    owner: List[int] = []
    for i, w in enumerate(words):
        owner += [i] * len(w.kana)
    if not kana_all:
        return []
    candidates: List[List[Tuple[float, int, int]]] = []       # 行ごとの (類似度, 開始, 終了)
    for line in lines:
        target, n = line.kana, len(line.kana)
        found: List[Tuple[float, int, int]] = []
        if n >= MIN_LINE_KANA:
            scored: List[Tuple[float, int, int]] = []
            for length in sorted({max(MIN_LINE_KANA, int(round(n * f))) for f in (0.8, 0.9, 1.0, 1.1, 1.2)}):
                for pos in range(0, max(0, len(kana_all) - length) + 1):
                    ratio = difflib.SequenceMatcher(None, target, kana_all[pos:pos + length], autojunk=False).ratio()
                    if ratio >= MIN_LINE_RATIO:
                        scored.append((ratio, pos, pos + length))
            scored.sort(reverse=True)
            for cand in scored:                               # 重なる候補は類似度の高いものだけ残す
                if all(cand[2] <= kept[1] or cand[1] >= kept[2] for kept in found):
                    found.append(cand)
                    if len(found) >= per_line:
                        break
        candidates.append(found)

    # best[i][c]: 行 i の候補 c を採ったとき、行 0..i で得られる類似度の合計の最大。
    best: List[List[float]] = []
    back: List[List[Optional[Tuple[int, int]]]] = []
    for i, cands in enumerate(candidates):
        row, row_back = [], []
        for ratio, lo, _hi in cands:
            top, top_from = 0.0, None
            for j in range(i):
                for c, (_r, _lo, hi_prev) in enumerate(candidates[j]):
                    if hi_prev <= lo and best[j][c] > top:
                        top, top_from = best[j][c], (j, c)
            row.append(top + ratio)
            row_back.append(top_from)
        best.append(row)
        back.append(row_back)
    end: Optional[Tuple[int, int]] = None
    end_score = 0.0
    for i, row in enumerate(best):
        for c, value in enumerate(row):
            if value > end_score:
                end_score, end = value, (i, c)
    matches: List[LineMatch] = []
    while end is not None:
        i, c = end
        ratio, lo, hi = candidates[i][c]
        first_word, last_word = words[owner[lo]], words[owner[min(hi, len(owner)) - 1]]
        matches.append(LineMatch(line=lines[i].index, start=first_word.start, end=last_word.end, ratio=ratio,
                                 heard="".join(w.text for w in words[owner[lo]:owner[min(hi, len(owner)) - 1] + 1])))
        end = back[i][c]
    matches.reverse()
    return matches


# ── 譜面の時刻 ────────────────────────────────────────────────────────────
def score_note_times(parsed: Any, abc_offset_seconds: float = 0.0) -> List[Tuple[float, float]]:
    """Vocal 声部の鳴る音符を (開始秒, 終了秒) にする。インスト基準の時刻。"""
    bpm = float(parsed.bpm)
    times = []
    for onset, _pitch, duration in sorted(parsed.voices["Vocal"].notes, key=lambda n: n[0]):
        start = float(onset) * 60.0 / bpm + abc_offset_seconds
        times.append((start, start + float(duration) * 60.0 / bpm))
    return times


def line_note_ranges(lines: List[LyricLine], n_notes: int) -> List[Tuple[int, int]]:
    """行ごとの (最初の音符番号, 最後の音符番号)。モーラ数の累積を音符数に比例配分する。"""
    total = sum(line.morae for line in lines) or 1
    ranges: List[Tuple[int, int]] = []
    before = 0
    for line in lines:
        start = int(round(before * n_notes / total))
        end = int(round((before + line.morae) * n_notes / total)) - 1
        start = min(max(0, start), n_notes - 1)
        end = min(max(start, end), n_notes - 1)
        ranges.append((start, end))
        before += line.morae
    return ranges


# ── 計画と適用 ────────────────────────────────────────────────────────────
def plan_alignment(*, parsed: Any, lyrics: str, words: List[Word], stem_seconds: float,
                   abc_offset_seconds: float = 0.0, tempo_correction: bool = True) -> AlignmentPlan:
    lines = lyric_lines(lyrics)
    times = score_note_times(parsed, abc_offset_seconds)
    plan = AlignmentPlan(shift_seconds=0.0, stretch_factor=1.0, matches=[], score_first_note=0.0, sung_first=0.0)
    if not lines or not times:
        plan.warnings.append("歌詞基準の整列をスキップしました（歌詞か Vocal 声部の音符がありません）。")
        return plan
    matches = match_lines(lines, words)
    if not matches:
        plan.warnings.append(
            "歌詞基準の整列をスキップしました（Whisper の聞き取りに歌詞の行が見つかりませんでした）。無声部トリムで代用します。")
        return plan
    ranges = line_note_ranges(lines, len(times))
    first = matches[0]
    score_first = times[ranges[first.line][0]][0]
    plan.matches = matches
    plan.score_first_note = score_first
    plan.sung_first = first.start
    stretch = 1.0
    last = matches[-1]
    if tempo_correction and last.line > first.line:
        score_end = times[ranges[last.line][1]][1]
        score_span = score_end - score_first
        sung_span = last.end - first.start
        plan.score_span, plan.sung_span = score_span, sung_span
        if score_span >= MIN_SPAN_SECONDS and sung_span >= MIN_SPAN_SECONDS:
            ratio = sung_span / score_span
            if STRETCH_MIN <= ratio <= STRETCH_MAX:
                stretch = ratio
            else:
                plan.warnings.append(
                    f"歌のテンポが譜面と {ratio:.2f} 倍ずれているため、テンポ補正はせず歌い出しだけ揃えました。")
    plan.stretch_factor = stretch
    # 伸縮すると歌い出しの時刻も 1/stretch 倍になるので、その後の平行移動を求める。
    plan.shift_seconds = score_first - first.start / stretch
    if first.start > stem_seconds:
        plan.warnings.append("歌い出しの位置がステムの長さを超えています。")
    return plan


def apply_alignment(vox: np.ndarray, sr: int, plan: AlignmentPlan, extra_offset: float = 0.0) -> np.ndarray:
    """(channels, samples) の歌声にテンポ補正と平行移動を掛ける。extra_offset は手動オフセット (秒)。"""
    out = vox
    if abs(plan.stretch_factor - 1.0) > 1e-3:
        import pedalboard
        out = pedalboard.time_stretch(out.astype(np.float32), sr, stretch_factor=float(plan.stretch_factor),
                                      high_quality=True, preserve_formants=True)
    shift = int(round((plan.shift_seconds + extra_offset) * sr))
    if shift > 0:
        out = np.pad(out, ((0, 0), (shift, 0)), mode="constant")
    elif shift < 0:
        out = out[:, min(-shift, out.shape[1]):]
    return np.ascontiguousarray(out, dtype=np.float32)


def transcription_abc_offset(transcription_dir: Path, parsed: Any) -> Optional[float]:
    """採譜ディレクトリの .lab (音声の絶対時刻) と ABC の音符時刻のずれの中央値 (秒)。

    SheetSage2 の ABC は拍グリッドの小節頭を 0 とするので、音声が小節の途中から始まる
    録音では ABC の時刻が音声より遅れる (2026-11-01 の実測: -0.27 秒)。
    """
    bpm = float(parsed.bpm)
    for voice, name in (("Vocal", "melody_vocal.lab"), ("Ins", "melody_instrumental.lab")):
        notes = sorted(parsed.voices[voice].notes, key=lambda n: n[0])
        lab = transcription_dir / name
        if not notes or not lab.exists():
            continue
        onsets = []
        for line in lab.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                try:
                    onsets.append(float(parts[0]))
                except ValueError:
                    continue
        n = min(len(onsets), len(notes))
        if n < 4:
            continue
        diffs = sorted(onsets[i] - float(notes[i][0]) * 60.0 / bpm for i in range(n))
        median = diffs[n // 2]
        spread = diffs[int(n * 0.9)] - diffs[int(n * 0.1)]
        if spread > 0.5:
            logger.info(f"ABC offset from {name} is unstable (spread {spread:.2f}s); ignoring")
            continue
        return round(median, 3)
    return None
