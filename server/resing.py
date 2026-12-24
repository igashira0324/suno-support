"""歌付与の「歌い直し」 — 生成モデルの仮歌から旋律と間合いだけを借り、DiffSinger 音源で歌詞どおりに歌い直す。

    歌付与 (ACE-Step lego) の採用テイク (区間ごとの歌声ステム + Whisper の単語時刻)
      → pYIN で基本周波数 → 音符に区切る → 調の音階へ丸める・拍の 16 分へ寄せる
      → 歌詞を文節に分け、文節の途中で長く伸ばしたり休んだりしないようにモーラを音符へ割り当てる
      → 伴奏の和音から外れた長い音を寄せる・行の間に息継ぎをあける
      → DiffSinger (CPU) で歌わせる → 元インストは加工せず、音作りした歌だけを重ねる

生成モデルの歌は旋律と間合いは自然だが、歌詞を歌い落とす。DiffSinger は発音が指定どおりになる。
両方の良いところを使う (2026-12 の検証: 1 行ごとのかな誤り率が、仮歌 0.36〜0.61 → 歌い直し 0.03〜0.05)。
GPU は使わない。試作と測定は research/vocal_add_v2 (melody_v4.py) にある。
"""
from __future__ import annotations

import difflib
import json
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from beats import track
from mix_utils import VOICE_LEVEL_DB as DEFAULT_LEVEL_DB, limit_true_peak, place_voice
from music_key import KeyRegion, key_regions, region_at, region_between, steps_between

logger = logging.getLogger(__name__)

SR = 22050                # 解析用
HOP = 256
FRAME = HOP / SR
MIX_SR = 44100
PITCH_SPLIT = 0.8         # 半音。これ以上の変化が続いたら別の音符
PITCH_HOLD = 5            # その変化が続くフレーム数 (約 58ms)
MIN_NOTE = 0.07           # 秒。これより短い音符は隣に吸収
ONSET_SPLIT_MIN = 0.16    # 秒。これより長い音符だけを子音の立ち上がりで分ける
LONG_IOI = 0.7            # 秒。文節の途中でこれより長く伸ばすと罰
LONG_REST = 0.3           # 秒。文節の途中でこれより長く休むと罰
ANCHOR_CAP = 4.0          # 仮歌の聞き取り時刻からのずれの罰の上限
HOLD_CAP = 20.0           # 文節の途中の伸ばし・休みの罰の上限
BREATH = 0.2              # 行と行の間にあけたい秒数
FINAL_MIN = 0.35          # 文節の最後の音符の最低の長さ (後ろが休みのとき)
PHRASE_GAP = 0.25         # これ以上あいたら別のフレーズとして合成する
LEGATO_MAX_GAP = 1.6      # 語の途中の空きは、ここまでなら前の音を伸ばしてつなぐ
WORD_BREATH = 0.35        # 文節の切れ目でこれ以上あいていれば、伸ばさずに息継ぎにする
RANGE_MARGIN = 5          # 音源の得意な声域から、これだけはみ出してよい (半音)
REPEAT_REACH = 6          # 同じ歌詞の区間の旋律を写すとき、伴奏の繰り返しを前後何拍まで探すか
NOTES_VERSION = 1         # segment_notes の結果が変わる直しをしたら増やす (保存した音符を使い回さない)
ENGINE_VERSION = 2        # 同じテイクから違う歌ができる直しをしたら増やす (UI が「作り直せます」と知らせる)
CONTENT_POS = ("名詞", "動詞", "形容詞", "副詞", "連体詞", "接続詞", "感動詞", "接頭詞")


class ResingError(RuntimeError):
    """歌い直せない。メッセージはそのまま UI に出す。"""


@dataclass
class Note:
    start: float
    end: float
    midi: float
    pitch: int = 0


@dataclass
class Source:
    index: int             # 1 始まり
    label: str
    start: float           # 曲頭からの秒
    end: float
    lyrics: str
    stem: Path             # 採用テイクの歌声ステム
    stem_offset: float     # ステムの 0 秒が曲のどこか (区間ごとのステムは区間の頭、通しのステムは 0)


# ── 素材 ───────────────────────────────────────────────────────────────
def sources_of(meta: Dict) -> List[Source]:
    """overlay.json から、区間ごとの (歌詞, 採用テイクのステム) を取り出す。"""
    takes = meta["takes"]
    result = meta["result"]
    out: List[Source] = []
    if result.get("sections"):
        for sec in result["sections"]:
            take = next((t for t in takes if t.get("section") == sec["section"] and t.get("selected")), None) \
                or next((t for t in takes if t.get("section") == sec["section"]
                         and t.get("take") == sec.get("selected_take")), None)
            if take is None or not take.get("vocal_path") or not Path(take["vocal_path"]).exists():
                continue                                  # その区間は歌わない (下で警告する)
            out.append(Source(int(sec["section"]), str(sec.get("label") or ""), float(sec["start"]),
                              float(sec["end"]), sec["lyrics"], Path(take["vocal_path"]), float(sec["start"])))
    else:
        take = next((t for t in takes if t.get("selected")), None) \
            or next((t for t in takes if t.get("take") == result.get("selected_take")), None)
        if take and take.get("vocal_path") and Path(take["vocal_path"]).exists():
            out.append(Source(1, "", 0.0, float(meta["duration"]), result.get("lyrics_used") or "",
                              Path(take["vocal_path"]), 0.0))
    if not out:
        raise ResingError("採用テイクの歌声が残っていないため、歌い直せません。")
    return out


def _words(stem: Path) -> List[dict]:
    """テイク採点のときに保存した単語時刻。無ければ空 (Whisper は GPU を使うので、ここでは走らせない)。"""
    cache = stem.with_suffix(".words.json")
    if not cache.exists():
        return []
    try:
        return json.loads(cache.read_text(encoding="utf-8"))["words"]
    except Exception as exc:  # noqa: BLE001
        logger.info(f"Ignoring unreadable word cache {cache.name}: {exc}")
        return []


def _kana(text: str) -> str:
    from vocal_align import _kana as kana
    return kana(text)


# ── 調・拍・和音 ───────────────────────────────────────────────────────
def to_scale(midi: float, pcs) -> int:
    """音階の中でいちばん近い高さ。"""
    cands = [c for c in (int(np.floor(midi)) + d for d in range(-2, 3)) if c % 12 in pcs]
    return min(cands, key=lambda c: abs(c - midi))


def fold(pitch: int, low: int, high: int) -> int:
    """歌える高さに入るまでオクターブ単位で動かす。"""
    while pitch < low:
        pitch += 12
    while pitch > high:
        pitch -= 12
    return pitch


def extend_beats(beats: np.ndarray, duration: float) -> np.ndarray:
    """拍を、同じ間隔で曲の頭より前と終わりより後まで延ばす。"""
    gap = float(np.median(np.diff(beats)))
    head = int(np.ceil(beats[0] / gap)) + 2
    tail = int(np.ceil((duration - beats[-1]) / gap)) + 2
    return np.concatenate([[beats[0] - gap * k for k in range(head, 0, -1)], beats,
                           [beats[-1] + gap * k for k in range(1, tail + 1)]])


def sixteenth_grid(beats: np.ndarray, duration: float) -> np.ndarray:
    ext = extend_beats(beats, duration)
    grid = [a + (b - a) * q / 4 for a, b in zip(ext, ext[1:]) for q in range(4)]
    return np.array([g for g in grid if -0.5 <= g <= duration + 0.5])


def repeat_lags(chroma: np.ndarray, ext: np.ndarray, start: float, end: float, nominal: float,
                step: int, reach: int = REPEAT_REACH) -> List[Tuple[float, int]]:
    """start〜end 秒の伴奏が、だいたい nominal 秒後に繰り返されるとき、何拍後かの候補を (一致度, 拍数) の良い順に返す。

    区間の境目は歌詞の位置から決めているので、同じ歌詞の区間どうしでも拍単位でずれる。和音の流れで合わせ直さないと、
    旋律が小節の違う場所に乗る。step は転調の半音数。
    """
    ft = 512 / SR
    edges = np.clip((ext / ft).astype(int), 0, chroma.shape[1])
    beat = np.zeros((12, len(ext) - 1))
    for k, (a, b) in enumerate(zip(edges, edges[1:])):
        if b > a:
            beat[:, k] = np.median(chroma[:, a:b], axis=1)
    beat = np.nan_to_num(beat)
    beat -= beat.mean(0)
    beat /= np.linalg.norm(beat, axis=0) + 1e-9
    gap = float(np.median(np.diff(ext)))
    first, last = int(np.searchsorted(ext, start)), int(np.searchsorted(ext, end))
    around = int(round(nominal / gap))
    out = []
    for lag in range(around - reach, around + reach + 1):
        idx = np.arange(first, last)
        idx = idx[(idx + lag >= 0) & (idx + lag < beat.shape[1]) & (idx < beat.shape[1])]
        if len(idx) >= 8:
            out.append((float((np.roll(beat[:, idx], step, axis=0) * beat[:, idx + lag]).sum() / len(idx)), lag))
    return sorted(out, key=lambda x: (-round(x[0], 2), abs(x[1] - around)))


def snap(t: float, grid: np.ndarray) -> float:
    return float(grid[np.argmin(np.abs(grid - t))])


def estimate_chords(y: np.ndarray, beats: np.ndarray):
    """拍ごとの和音 (長・短の三和音 24 種)。(拍の時刻, 構成音名の集合, 確信度, クロマ) を返す。"""
    import librosa
    C = librosa.feature.chroma_cqt(y=librosa.effects.harmonic(y), sr=SR, hop_length=512)
    Cb = librosa.util.sync(C, librosa.time_to_frames(beats, sr=SR, hop_length=512),
                           aggregate=np.median)[:, 1:len(beats)]
    Cb = Cb / (np.linalg.norm(Cb, axis=0, keepdims=True) + 1e-9)
    temps, tones = [], []
    for root in range(12):
        for third in (4, 3):
            pcs = [root, (root + third) % 12, (root + 7) % 12]
            t = np.zeros(12)
            t[pcs] = 1.0
            temps.append(t / np.linalg.norm(t))
            tones.append(set(pcs))
    S = np.array(temps) @ Cb
    T = S.shape[1]
    stay = 0.12                                   # 同じ和音が続くことへの加点
    dp, bk = np.zeros_like(S), np.zeros(S.shape, dtype=int)
    dp[:, 0] = S[:, 0]
    for t in range(1, T):
        best_prev = int(np.argmax(dp[:, t - 1]))
        for c in range(24):
            if dp[c, t - 1] + stay >= dp[best_prev, t - 1]:
                dp[c, t], bk[c, t] = dp[c, t - 1] + stay + S[c, t], c
            else:
                dp[c, t], bk[c, t] = dp[best_prev, t - 1] + S[c, t], best_prev
    path = [int(np.argmax(dp[:, -1]))]
    for t in range(T - 1, 0, -1):
        path.append(int(bk[path[-1], t]))
    path.reverse()
    conf = [float(S[c, t] - max(S[k, t] for k in range(24) if len(tones[k] & tones[c]) < 2))
            for t, c in enumerate(path)]
    return beats[:T], [tones[c] for c in path], np.array(conf), C


# ── 仮歌 → 音符 ────────────────────────────────────────────────────────
def segment_notes(stem: np.ndarray) -> List[Note]:
    import librosa
    from scipy.ndimage import median_filter
    f0, vflag, vprob = librosa.pyin(stem, fmin=80, fmax=900, sr=SR, hop_length=HOP)
    rms = librosa.feature.rms(y=stem, hop_length=HOP)[0][: len(f0)]
    if rms.max() <= 0:
        return []
    loud = 20 * np.log10(rms + 1e-9) > 20 * np.log10(rms.max() + 1e-9) - 35
    voiced = vflag[: len(rms)] & (vprob[: len(rms)] > 0.4) & loud
    if not voiced.any():
        return []
    midi = np.where(voiced, librosa.hz_to_midi(np.nan_to_num(f0[: len(rms)], nan=1.0)), np.nan)
    sm = midi.copy()
    sm[voiced] = median_filter(midi[voiced], size=5)
    onsets = librosa.onset.onset_detect(y=stem, sr=SR, hop_length=HOP, backtrack=True, units="frames")

    notes: List[Note] = []
    i, n = 0, len(sm)
    while i < n:
        if not voiced[i]:
            i += 1
            continue
        j = i
        while j < n and (voiced[j] or (j + 2 < n and voiced[j + 1:j + 3].any())):
            j += 1
        start, k = i, i
        while k < j:                                  # 有声区間 i..j を音高の変化で切る
            ref = np.nanmedian(sm[start:k + 1])
            if k - start >= PITCH_HOLD and not np.isnan(sm[k:k + PITCH_HOLD]).any() \
                    and np.all(np.abs(sm[k:k + PITCH_HOLD] - ref) > PITCH_SPLIT):
                notes.append(Note(start * FRAME, k * FRAME, float(np.nanmedian(sm[start:k]))))
                start = k
            k += 1
        notes.append(Note(start * FRAME, j * FRAME, float(np.nanmedian(sm[start:j]))))
        i = j
    out: List[Note] = []                              # 同じ高さで続く音節を子音の立ち上がりで分ける
    onset_t = onsets * FRAME
    for note in notes:
        cuts = [t for t in onset_t if note.start + 0.08 < t < note.end - 0.08] \
            if note.end - note.start >= ONSET_SPLIT_MIN else []
        edges = [note.start] + cuts + [note.end]
        for a, b in zip(edges, edges[1:]):
            fa, fb = int(a / FRAME), max(int(b / FRAME), int(a / FRAME) + 1)
            core = sm[fa + (fb - fa) // 5: fb - (fb - fa) // 5 or fb]
            out.append(Note(a, b, float(np.nanmedian(core)) if np.isfinite(core).any() else note.midi))
    merged: List[Note] = []                           # 短すぎる音符を前の音符へ吸収
    for note in out:
        if not np.isfinite(note.midi):
            continue
        if merged and note.end - note.start < MIN_NOTE and note.start - merged[-1].end < 0.03:
            merged[-1].end = note.end
        elif note.end - note.start >= MIN_NOTE * 0.6:
            merged.append(note)
    return merged


def notes_of_take(path: Path) -> List[Note]:
    """テイクの歌声ステムの音符。音程の検出が歌い直しの準備でいちばん長いので、結果をテイクの横に残して使い回す。"""
    import librosa
    cache = path.with_suffix(".notes.json")
    stat = path.stat()
    key = [NOTES_VERSION, stat.st_size, stat.st_mtime_ns]
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if saved["key"] == key:
            return [Note(*n) for n in saved["notes"]]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    stem, _ = librosa.load(str(path), sr=SR, mono=True)
    notes = segment_notes(stem)
    try:
        cache.write_text(json.dumps({"key": key, "notes": [[float(n.start), float(n.end), float(n.midi)] for n in notes]}),
                         encoding="utf-8")
    except OSError as exc:
        logger.info(f"Could not cache the notes of {path.name}: {exc}")
    return notes


# ── 歌詞 ───────────────────────────────────────────────────────────────
def mora_anchors(morae_kana: List[str], words: List[dict]) -> List[Optional[float]]:
    """歌詞のモーラごとに、テイクの中でその音が歌われた目安時刻 (見つからなければ None)。"""
    tgt_chars, tgt_owner = [], []
    for idx, kana in enumerate(morae_kana):
        for ch in _kana(kana) or kana:
            tgt_chars.append(ch)
            tgt_owner.append(idx)
    heard_chars, heard_time = [], []
    for w in words:
        k = _kana(w.get("kana") or w["text"])
        if not k:
            continue
        step = (w["end"] - w["start"]) / len(k)
        for c, ch in enumerate(k):
            heard_chars.append(ch)
            heard_time.append(w["start"] + c * step)
    anchors: List[Optional[float]] = [None] * len(morae_kana)
    sm = difflib.SequenceMatcher(None, "".join(tgt_chars), "".join(heard_chars), autojunk=False)
    for a, b, size in sm.get_matching_blocks():
        if size < 2:                                  # 1 文字だけの一致は偶然が多い
            continue
        for d in range(size):
            owner = tgt_owner[a + d]
            if anchors[owner] is None:
                anchors[owner] = heard_time[b + d]
    return anchors


def word_ends(line: str, n_morae: int, phonemes_for) -> List[bool]:
    """行のモーラごとに「文節の最後のモーラか」。空白は必ず文節の切れ目。数が合わなければ空白だけを使う。"""
    from svs_lyrics import to_kana, to_morae

    def count(text: str) -> int:
        return len(to_morae(to_kana(text), phonemes_for))

    ends = [False] * n_morae
    try:
        from lyrics_ja import _tokenizer
        pos_m = 0
        for chunk in line.split():
            toks = list(_tokenizer().tokenize(chunk))
            whole = count(chunk)
            starts, counts, acc, prev, prev_prefix = [], [], "", 0, False
            for t in toks:
                parts = t.part_of_speech.split(",")
                starts.append(parts[0] in CONTENT_POS and parts[1] not in ("非自立", "接尾") and not prev_prefix)
                prev_prefix = parts[0] == "接頭詞"
                acc += t.surface
                c = count(acc)
                counts.append(c - prev)
                prev = c
            if prev != whole or pos_m + whole > n_morae:
                raise ValueError("mora count mismatch")
            p = pos_m
            for k, (c, st) in enumerate(zip(counts, starts)):
                if k > 0 and st and p > pos_m:
                    ends[p - 1] = True
                p += c
            pos_m += whole
            if pos_m > 0:
                ends[pos_m - 1] = True
        if pos_m != n_morae:
            raise ValueError("mora count mismatch")
    except Exception:  # noqa: BLE001 - 形態素解析が使えない・数が合わないときは空白だけ
        ends, p = [False] * n_morae, 0
        for chunk in line.split():
            p += count(chunk)
            if 0 < p <= n_morae:
                ends[p - 1] = True
    if n_morae:
        ends[-1] = True
    return ends


# ── モーラと音符の対応 (動的計画法) ─────────────────────────────────────
def align(anchors: List[Optional[float]], line_start: List[bool], wend: List[bool], notes: List[Note]):
    """1 モーラ = 1〜3 音符 (メリスマ)、1 音符を 2〜3 モーラに分割、余った音符は休符。

    文節の途中で長く伸ばす・休む・音符を飛ばすことに罰をつける (語が割れて聞き取れなくなる)。
    """
    m, n = len(anchors), len(notes)
    INF = 1e18
    cost = np.full((m + 1, n + 1), INF)
    back: Dict[Tuple[int, int], tuple] = {}
    cost[0][0] = 0.0

    def ac(i: int, t: float) -> float:
        a = anchors[i]
        return 0.0 if a is None else min(abs(a - t) / 0.15, ANCHOR_CAP)

    def hold(i: int, j_first: int, j_next: int) -> float:
        if wend[i] or j_next >= n:
            return 0.0
        over = max(notes[j_next].start - notes[j_first].start - LONG_IOI, 0.0) \
            + max(notes[j_next].start - notes[j_next - 1].end - LONG_REST, 0.0)
        return 0.0 if over <= 0 else min(HOLD_CAP, 3.0 + 6.0 * over)

    for i in range(m + 1):
        for j in range(n + 1):
            c = cost[i][j]
            if c >= INF:
                continue
            if j < n:
                if i == 0 or i == m or line_start[i]:
                    skip = 0.8
                elif wend[i - 1]:
                    skip = 1.5
                else:                                 # 文節の途中で飛ばすと、その音符のぶん語の途中が空く
                    lost = (notes[j + 1].start if j + 1 < n else notes[j].end) - notes[j].start
                    skip = min(HOLD_CAP, 4.0 + 6.0 * max(0.0, lost - 0.3))
                if c + skip < cost[i][j + 1]:
                    cost[i][j + 1], back[(i, j + 1)] = c + skip, ("skip", i, j)
            if i == m or j == n:
                continue
            gap_before = 9.0 if j == 0 else notes[j].start - notes[j - 1].end
            ls = 2.0 if (line_start[i] and i > 0 and gap_before < BREATH) else 0.0
            for k in range(1, 4):
                if j + k > n:
                    break
                if k > 1 and notes[j + k - 1].start - notes[j + k - 2].end > 0.06:
                    break
                nc = c + ac(i, notes[j].start) + 0.35 * (k - 1) + ls + hold(i, j, j + k)
                if nc < cost[i + 1][j + k]:
                    cost[i + 1][j + k], back[(i + 1, j + k)] = nc, ("take", i, j, k)
            dur = notes[j].end - notes[j].start
            for r in (2, 3):
                if i + r > m or dur < r * 0.11 or any(line_start[i + q] for q in range(1, r)):
                    continue
                nc = c + sum(ac(i + q, notes[j].start + dur * q / r) for q in range(r)) + 0.6 * (r - 1) + ls \
                    + hold(i + r - 1, j, j + 1)
                if nc < cost[i + r][j + 1]:
                    cost[i + r][j + 1], back[(i + r, j + 1)] = nc, ("split", i, j, r)
    finals = [cost[m][j] + 0.8 * (n - j) for j in range(n + 1)]
    best_j = int(np.argmin(finals))
    if cost[m][best_j] >= INF:
        return None, float("inf")                     # 音符が足りず、歌詞を置ききれない
    steps, state = [], (m, best_j)
    while state != (0, 0):
        op = back[state]
        steps.append(op)
        state = (op[1], op[2])
    steps.reverse()
    return steps, float(cost[m][best_j])


def refine(clean: list, line_of: list, wend: list, keys: List[KeyRegion], chords, pitch_range: Tuple[int, int],
           stats: dict) -> list:
    """割り当てた音符 [start, end, pitch, kana, phonemes, mora] (時刻順) の後処理。"""
    def line(s):
        return line_of[s[5]]
    low, high = pitch_range
    # 短い音符の大きな飛びを戻す (pYIN のオクターブ誤り)
    for k, s in enumerate(clean):
        prev = clean[k - 1] if k > 0 and line(clean[k - 1]) == line(s) else None
        nxt = clean[k + 1] if k + 1 < len(clean) and line(clean[k + 1]) == line(s) else None
        ref = prev or nxt
        if ref is None:
            continue
        ioi = (clean[k + 1][0] - s[0]) if k + 1 < len(clean) else s[1] - s[0]
        far_prev = prev is None or abs(s[2] - prev[2]) >= 7
        far_next = nxt is None or abs(s[2] - nxt[2]) >= 5
        if far_prev and far_next and (min(ioi, s[1] - s[0]) < 0.3 or abs(s[2] - ref[2]) >= 9):
            s[2] = ref[2]
            stats["pitch_outliers"] += 1
    # 短い飾りの音符 (メリスマ) を前の音符にまとめる
    out: list = []
    for k, s in enumerate(clean):
        nxt_start = clean[k + 1][0] if k + 1 < len(clean) else s[1]
        if s[3] == "ー" and out and (nxt_start - s[0] < 0.15 or s[1] - s[0] < 0.1):
            out[-1][1] = max(out[-1][1], s[1])
            stats["melisma_merged"] += 1
            continue
        out.append(s)
    clean = out
    # 伴奏の和音から外れた長い音符を寄せる (和音の確信が高く、その音名が伴奏で弱いときだけ)
    bt, tones, conf, C = chords
    ft = 512 / SR
    for k, s in enumerate(clean):
        nxt_start = clean[k + 1][0] if k + 1 < len(clean) and line(clean[k + 1]) == line(s) else s[1]
        dur = max(s[1], min(nxt_start, s[1] + LEGATO_MAX_GAP)) - s[0]
        if dur < 0.4 or not len(tones):
            continue
        b0 = int(np.clip(np.searchsorted(bt, s[0] + 0.05) - 1, 0, len(tones) - 1))
        b1 = int(np.clip(np.searchsorted(bt, s[0] + dur - 0.05) - 1, 0, len(tones) - 1))
        idx = max(range(b0, b1 + 1), key=lambda b: min(s[0] + dur, bt[b + 1] if b + 1 < len(bt) else 1e9)
                  - max(s[0], bt[b]))
        if conf[idx] < 0.08 or s[2] % 12 in tones[idx]:
            continue
        a, b = int(s[0] / ft), max(int((s[0] + dur) / ft), int(s[0] / ft) + 1)
        c = C[:, a:b].mean(1)
        if not np.isfinite(c).all() or list(np.argsort(-c)).index(s[2] % 12) < 5:
            continue                                  # 伴奏でもよく鳴っている音名は触らない (7th・9th など)
        scale = region_at(keys, s[0]).scale
        cands = [p for p in range(s[2] - 2, s[2] + 3)
                 if p % 12 in tones[idx] and p % 12 in scale and low <= p <= high]
        if cands:
            s[2] = min(cands, key=lambda p: (abs(p - s[2]), -c[p % 12]))
            stats["chord_snapped"] += 1
    # 行と行の間をあける
    for a, b in zip(clean, clean[1:]):
        a[1] = min(a[1], b[0])
        if line(a) != line(b) and b[0] - a[1] < BREATH and b[0] - BREATH - a[0] >= 0.18:
            a[1] = b[0] - BREATH
    # 文節の最後の音が短いまま休みに入ると聞き取れない。休みに余裕があれば伸ばす
    for k, a in enumerate(clean):
        nxt = clean[k + 1][0] if k + 1 < len(clean) else a[1] + 9.0
        last_of_mora = k + 1 >= len(clean) or clean[k + 1][5] != a[5] or line(clean[k + 1]) != line(a)
        if wend[a[5]] and last_of_mora and nxt - a[1] >= 0.3 and a[1] - a[0] < FINAL_MIN:
            a[1] = min(a[0] + FINAL_MIN, nxt - BREATH)
    return clean


def _repeat_melody(source: List[dict], sec: Dict, by_idx: Dict[int, Dict], originals: Dict[int, List[dict]],
                   chroma: np.ndarray, ext: np.ndarray, keys: List[KeyRegion], grid: np.ndarray,
                   pitch_range: Tuple[int, int]) -> Optional[List[dict]]:
    """同じ歌詞の別の区間の旋律 source を、伴奏の繰り返しに合わせて sec へ写す。置けなければ None。"""
    k = sec["section"]
    origin = by_idx[source[0]["line"] // 100]
    before = max((n["end"] for j, ns in originals.items() if j < k for n in ns), default=-1.0)
    after = min((n["start"] for j, ns in originals.items() if j > k for n in ns), default=float("inf"))
    old = region_between(keys, source[0]["start"], source[-1]["end"])
    new = region_between(keys, sec["start"], sec["end"])
    lags = repeat_lags(chroma, ext, source[0]["start"], source[-1]["end"], sec["start"] - origin["start"],
                       steps_between(old, new))
    at = np.arange(len(ext), dtype=float)
    for _, lag in lags[:4]:
        def move(t: float) -> float:
            return float(np.interp(np.interp(t, ext, at) + lag, at, ext))
        moved = []
        for nt in source:
            st = snap(move(nt["start"]), grid)
            a, b = region_at(keys, nt["start"]), region_at(keys, st)
            pitch = nt["pitch"]
            if a.family != b.family:                      # 転調した後の繰り返し (最後のサビの半音上げなど)
                pitch = fold(to_scale(pitch + steps_between(a, b), b.scale), *pitch_range)
            moved.append(dict(nt, start=round(st, 4), end=round(st + move(nt["end"]) - move(nt["start"]), 4),
                              line=k * 100 + nt["line"] % 100, pitch=int(pitch)))
        for a, b in zip(moved, moved[1:]):
            a["end"] = min(a["end"], b["start"])
        if moved[0]["start"] >= before and moved[-1]["end"] <= after \
                and all(a["start"] < b["start"] for a, b in zip(moved, moved[1:])):
            return moved
    return None


# ── 楽譜を作る ─────────────────────────────────────────────────────────
def build_score(meta: Dict, voice, *, range_low: int = 60, range_high: int = 74,
                progress: Optional[Callable[[float, str], None]] = None) -> Dict:
    """overlay.json の内容から、歌い直しの楽譜 (区間ごとの音符列) を作る。"""
    import librosa
    from svs_lyrics import parse_lyrics, split_lines

    def tell(fraction: float, stage: str) -> None:
        if progress:
            progress(fraction, stage)

    low, high = range_low - RANGE_MARGIN, range_high + RANGE_MARGIN
    duration = float(meta["duration"])
    sources = sources_of(meta)
    warnings: List[str] = []
    wanted = {int(s["section"]) for s in (meta["result"].get("sections") or [])}
    missing = sorted(wanted - {s.index for s in sources})
    if missing:
        warnings.append("歌声が残っていない区間は歌いません: 区間 " + "・".join(map(str, missing)))

    tell(0.02, "伴奏の調・拍・和音を解析中")
    y, _ = librosa.load(meta["instrumental_path"], sr=SR, mono=True)
    pulse = track(y, SR)
    if pulse is None:
        raise ResingError("伴奏の拍を検出できませんでした。")
    beats = pulse.beats[(pulse.beats > 0.05) & (pulse.beats < len(y) / SR - 0.05)]
    grid = sixteenth_grid(beats, duration)
    ext = extend_beats(beats, duration)
    chords = estimate_chords(y, beats)
    keys = key_regions(chords[3], 512 / SR, beats)       # 転調する曲では、時刻ごとにその調の音階へ丸める
    voice._load_dictionary()

    per_source = []
    for n_done, src in enumerate(sources):
        tell(0.10 + 0.60 * n_done / len(sources), f"仮歌の旋律を採っています {n_done + 1}/{len(sources)}")
        notes = notes_of_take(src.stem)
        for nt in notes:
            nt.start += src.stem_offset
            nt.end += src.stem_offset
        notes = [nt for nt in notes if src.start - 0.5 <= nt.start < src.end + 0.5]
        per_source.append(notes)
    all_midi = [nt.midi for notes in per_source for nt in notes for _ in range(max(1, int((nt.end - nt.start) / 0.05)))]
    if not all_midi:
        raise ResingError("採用テイクから旋律を採れませんでした（歌声が入っていません）。")
    centre = (range_low + range_high) / 2
    shift = min((-24, -12, 0, 12, 24), key=lambda sh: abs(float(np.median(all_midi)) + sh - centre))

    sections, report = [], []
    for src, notes in zip(sources, per_source):
        texts = split_lines(src.lyrics)
        try:
            lines = parse_lyrics(src.lyrics, voice.phonemes_for)
        except Exception as exc:  # noqa: BLE001 - LyricsError (読めない漢字など) は利用者に見せる
            raise ResingError(f"区間 {src.index} の歌詞を読めません: {exc}") from exc
        if len(texts) != len(lines):
            texts = [""] * len(lines)                  # 歌えない行が落ちた。文節は使わず行だけで割り当てる
        morae = [mo for line in lines for mo in line]
        line_start = [k == 0 for line in lines for k in range(len(line))]
        line_of = [src.index * 100 + li for li, line in enumerate(lines) for _ in line]
        wend = [e for text, line in zip(texts, lines)
                for e in (word_ends(text, len(line), voice.phonemes_for) if text
                          else [False] * (len(line) - 1) + [True])]
        words = [dict(w, start=w["start"] + src.stem_offset, end=w["end"] + src.stem_offset)
                 for w in _words(src.stem)]
        anchors = mora_anchors([mo.kana for mo in morae], words)
        steps, total = align(anchors, line_start, wend, notes) if notes else (None, float("inf"))
        if steps is None:
            warnings.append(f"区間 {src.index}: 仮歌の音符が足りず、歌詞を置けませんでした（この区間は歌いません）。")
            continue
        for nt in notes:
            nt.pitch = fold(to_scale(nt.midi + shift, region_at(keys, (nt.start + nt.end) / 2).scale), low, high)
        sung = []
        for op in steps:
            if op[0] == "take":
                _, i, j, k = op
                for q in range(k):
                    nt, mo = notes[j + q], morae[i]
                    kana, ph = (mo.kana, list(mo.phonemes)) if q == 0 else ("ー", [mo.phonemes[-1]])
                    sung.append([nt.start, nt.end, nt.pitch, kana, ph, i])
            elif op[0] == "split":
                _, i, j, r = op
                nt = notes[j]
                d = (nt.end - nt.start) / r
                for q in range(r):
                    mo = morae[i + q]
                    sung.append([nt.start + d * q, nt.start + d * (q + 1), nt.pitch, mo.kana, list(mo.phonemes), i + q])
        for s in sung:
            s[0] = snap(s[0], grid)
        sung.sort(key=lambda s: (s[5], s[0]))
        clean: list = []
        for s in sung:
            if clean and s[0] <= clean[-1][0] + 0.06:   # 同じ升目にぶつかったら次の 16 分へ
                later = grid[grid > clean[-1][0] + 0.06]
                s[0] = float(later[0]) if len(later) else clean[-1][0] + 0.13
            clean.append(s)
        for a, b in zip(clean, clean[1:]):
            a[1] = min(max(a[1], a[0] + MIN_NOTE), b[0])
        clean[-1][1] = max(clean[-1][1], clean[-1][0] + MIN_NOTE)
        stats = {"pitch_outliers": 0, "melisma_merged": 0, "chord_snapped": 0}
        clean = refine(clean, line_of, wend, keys, chords, (low, high), stats)
        mid = sum(1 for a, b in zip(clean, clean[1:])
                  if line_of[a[5]] == line_of[b[5]] and a[5] != b[5] and not wend[a[5]]
                  and (b[0] - a[0] > LONG_IOI + 0.3 or b[0] - a[1] > LONG_REST + 0.3))
        report.append({"section": src.index, "label": src.label, "morae": len(morae),
                       "notes_in_take": len(notes), "notes_sung": len(clean), "dp_cost": round(total, 1),
                       "anchored": sum(a is not None for a in anchors), "midword_long_holds": mid, **stats})
        sections.append({"section": src.index, "label": src.label, "start": src.start, "end": src.end,
                         "lyrics_key": "".join(split_lines(src.lyrics)),
                         "notes": [{"start": round(s[0], 4), "end": round(s[1], 4), "pitch": int(s[2]),
                                    "kana": s[3], "phonemes": s[4], "mora": s[5], "line": line_of[s[5]],
                                    "word_end": bool(wend[s[5]])} for s in clean]})
    if not sections:
        raise ResingError("どの区間にも歌詞を置けませんでした。" + " ".join(warnings))

    # 同じ歌詞の繰り返し (2 回目のサビなど) は、うまく割り当てられた方の旋律を時刻をずらして使う。
    by_idx = {sec["section"]: sec for sec in sections}
    rep_by = {r["section"]: r for r in report}
    per_mora = {k: (rep_by[k]["dp_cost"] + 4 * rep_by[k]["midword_long_holds"]) / max(1, rep_by[k]["morae"])
                for k in rep_by}

    def span(sec_: Dict) -> float:
        return sec_["notes"][-1]["end"] - sec_["notes"][0]["start"]
    originals = {k: list(sec["notes"]) for k, sec in by_idx.items()}
    for k, sec in by_idx.items():
        twins = [j for j in by_idx if j != k and by_idx[j]["lyrics_key"] == sec["lyrics_key"]
                 and abs((by_idx[j]["end"] - by_idx[j]["start"]) - (sec["end"] - sec["start"])) < 2.0]
        if not twins:
            continue
        best = min(twins, key=lambda j: per_mora[j])
        cramped = (originals[k][-1]["end"] - originals[k][0]["start"]) \
            < 0.75 * (originals[best][-1]["end"] - originals[best][0]["start"])
        if per_mora[best] * 1.5 >= per_mora[k] and not cramped:
            continue
        moved = _repeat_melody(originals[best], sec, by_idx, originals, chords[3], ext, keys, grid, (low, high))
        if moved is None:                                 # 前後の区間の歌とぶつかる
            continue
        sec["notes"] = moved
        rep_by[k]["borrowed_from"] = best
    for sec in sections:
        sec.pop("lyrics_key", None)
    main = region_between(keys, 0.0, duration)
    return {"key": [int(main.tonic), main.mode],
            "keys": [{"start": round(r.start, 2), "end": round(r.end, 2), "name": r.name} for r in keys],
            "tempo_beat_gap": float(np.median(np.diff(beats))), "shift": int(shift),
            "duration": duration, "sections": sections, "report": report, "warnings": warnings}


def phrases_of(score: Dict) -> list:
    """楽譜 → DiffSinger に渡すフレーズ。語の途中の空きはつなぎ、文節の切れ目の休みは息継ぎとして残す。"""
    from diffsinger_engine import SungNote
    notes = sorted((n for sec in score["sections"] for n in sec["notes"]), key=lambda n: n["start"])
    phrases, cur, cur_line, prev_word_end = [], [], None, False
    for n in notes:
        gap = n["start"] - cur[-1].end if cur else 0.0
        breath_ok = prev_word_end and gap >= WORD_BREATH
        if cur and n["line"] == cur_line and 0 < gap < LEGATO_MAX_GAP and not breath_ok:
            cur[-1].end = n["start"]
            gap = 0.0
        cur_line, prev_word_end = n["line"], bool(n.get("word_end"))
        if cur and gap >= PHRASE_GAP:
            phrases.append(cur)
            cur = []
        start = max(n["start"], cur[-1].end) if cur else n["start"]
        cur.append(SungNote(start=start, end=max(n["end"], start + MIN_NOTE), pitch=int(n["pitch"]),
                            kana=n["kana"], phonemes=list(n["phonemes"])))
    if cur:
        phrases.append(cur)
    return phrases


# ── 音作りとミックス ────────────────────────────────────────────────────
def vocal_chain(v: np.ndarray) -> np.ndarray:
    """モノラルの歌 → ステレオの歌 (ハイパス → ディエッサー → コンプ → EQ → 短いリバーブを少し)。"""
    from pedalboard import (Compressor, HighpassFilter, HighShelfFilter, LowpassFilter, PeakFilter,
                            Pedalboard, Reverb)
    dry = Pedalboard([HighpassFilter(110)])(v, MIX_SR)
    hi = Pedalboard([HighpassFilter(6000)])(dry, MIX_SR)                       # 6 kHz 以上だけ強めに圧縮
    dry = (dry - hi) + Pedalboard([Compressor(threshold_db=-34, ratio=6, attack_ms=1, release_ms=40)])(hi, MIX_SR)
    dry = Pedalboard([
        Compressor(threshold_db=-22, ratio=3.0, attack_ms=8, release_ms=120),
        PeakFilter(cutoff_frequency_hz=320, gain_db=-2.5, q=1.0),
        PeakFilter(cutoff_frequency_hz=3000, gain_db=3.0, q=0.9),
        HighShelfFilter(cutoff_frequency_hz=10000, gain_db=1.5),
    ])(dry, MIX_SR)
    send = Pedalboard([HighpassFilter(250), LowpassFilter(7000)])(dry, MIX_SR)
    rev = Pedalboard([Reverb(room_size=0.35, damping=0.5, wet_level=1.0, dry_level=0.0, width=1.0)])(
        np.stack([send, send]), MIX_SR) * 0.12
    return (np.stack([dry, dry]) + rev).astype(np.float32)


def mix_over(vocal: np.ndarray, vocal_sr: int, instrumental_path: str, level_db: float = DEFAULT_LEVEL_DB) -> Dict:
    """音作りした歌を元インストに足す。インストは加工せず、ピークを超えるときだけ全体を一律に下げる。"""
    import librosa
    inst, _ = librosa.load(instrumental_path, sr=MIX_SR, mono=False)
    inst = np.atleast_2d(inst).astype(np.float32)
    if inst.shape[0] == 1:
        inst = np.repeat(inst, 2, axis=0)
    v = vocal if vocal_sr == MIX_SR else librosa.resample(vocal, orig_sr=vocal_sr, target_sr=MIX_SR)
    n = inst.shape[1]
    v = np.pad(v, (0, max(0, n - len(v))))[:n].astype(np.float32)
    if not v.any():
        raise ResingError("歌声が無音でした。")
    voc, info = place_voice(vocal_chain(v), inst, MIX_SR, level_db)
    mix, g, _ = limit_true_peak(inst + voc, MIX_SR, -1.0)
    return {"mix": mix, "vocal": voc * np.float32(g), "overall_gain_db": round(float(20 * np.log10(g)), 2), **info}


# ── 実行 (バックグラウンド) ─────────────────────────────────────────────
JOBS: Dict[str, Dict] = {}
_LOCK = threading.Lock()          # CPU を使い切る処理なので、同時には 1 本だけ


def _sung(output_dir: Path, voice_name: str) -> Optional[Dict]:
    """前に歌った声 (音作りの前) と、そのときの結果。歌の大きさだけを変えるときに使う。
    そのあとテイクや音源を替えたり、歌い方が新しくなったりしていれば None (歌い直しが要る)。"""
    import soundfile as sf
    out = output_dir / "resing"
    try:
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        if outdated(result, output_dir) or result.get("voice") != voice_name:
            return None
        vocal, sr = sf.read(str(out / "dry.wav"), dtype="float32")
        return {"result": result, "vocal": vocal, "sr": sr}
    except (OSError, ValueError, sf.LibsndfileError):
        return None


def run(task_id: str, output_dir: Path, voice, *, voice_name: str, range_low: int, range_high: int,
        expressiveness: float, level_db: float = DEFAULT_LEVEL_DB, remix: bool = False) -> None:
    """歌い直しを最後まで行い、結果を JOBS[task_id] と output_dir/resing/result.json に残す。
    remix = True は歌の大きさだけを変える。前に歌った声がそのまま使えれば、歌わずに重ね直す (数秒)。"""
    import soundfile as sf
    job = JOBS[task_id]

    def tell(fraction: float, stage: str) -> None:
        job.update(progress=int(round(fraction * 100)), stage=stage)

    started = time.time()
    try:
        with _LOCK:
            job.update(status="running")
            meta = json.loads((output_dir / "overlay.json").read_text(encoding="utf-8"))
            if not Path(meta["instrumental_path"]).exists():
                raise ResingError("元のインスト音源が見つかりません。")
            if not meta.get("duration"):                  # 2026-11-15 より前の記録には無い
                import librosa
                meta["duration"] = librosa.get_duration(path=meta["instrumental_path"])
            out = output_dir / "resing"
            out.mkdir(parents=True, exist_ok=True)
            sung = _sung(output_dir, voice_name) if remix else None
            if sung:
                vocal, vocal_sr = sung["vocal"], sung["sr"]
                info, warnings = sung["result"]["info"], sung["result"]["warnings"]
            else:
                score = build_score(meta, voice, range_low=range_low, range_high=range_high,
                                    progress=lambda f, s: tell(f * 0.3, s))
                phrases = phrases_of(score)
                vocal, vocal_sr = voice.render_song(
                    phrases, score["duration"], expressiveness=expressiveness,
                    on_phrase=lambda i, n: tell(0.3 + 0.6 * i / max(1, n), f"歌声を合成中 {i + 1}/{n} フレーズ")
                ), voice.sample_rate
                (out / "score.json").write_text(json.dumps(score, ensure_ascii=False, indent=1), encoding="utf-8")
                sf.write(str(out / "dry.wav"), vocal, vocal_sr, subtype="FLOAT")
                info = {"phrases": len(phrases), "notes": sum(len(p) for p in phrases),
                        "key": score["key"], "keys": score["keys"], "sections": score["report"]}
                warnings = score["warnings"]
            tell(0.92, "元インストに歌を重ねています")
            mixed = mix_over(vocal, vocal_sr, meta["instrumental_path"], level_db)
            sf.write(str(out / "vocal.wav"), mixed["vocal"].T, MIX_SR, subtype="PCM_24")
            sf.write(str(out / "mix.wav"), mixed["mix"].T, MIX_SR, subtype="PCM_24")
            mp3_ok = False
            try:
                from pydub import AudioSegment
                AudioSegment.from_file(str(out / "mix.wav")).export(str(out / "mix.mp3"), format="mp3", bitrate="320k")
                mp3_ok = True
            except Exception as exc:  # noqa: BLE001 - WAV で再生できるので致命的でない
                logger.warning(f"MP3 transcode of the re-sung mix failed: {exc}")
            stamp = int(time.time())
            base = f"/outputs/vocal_overlay/{task_id}/resing"
            result = {
                "mix_url": f"{base}/{'mix.mp3' if mp3_ok else 'mix.wav'}?v={stamp}",
                "mix_wav_url": f"{base}/mix.wav?v={stamp}",
                "vocal_url": f"{base}/vocal.wav?v={stamp}",
                "score_url": f"{base}/score.json?v={stamp}",
                "voice": voice_name,
                "credit": f"歌: {voice_name}",
                "engine": ENGINE_VERSION,
                "source_takes": taken(meta),
                "vocal_level_db": level_db,
                "info": {**info,
                         "vocal_gain_db": mixed["vocal_gain_db"], "overall_gain_db": mixed["overall_gain_db"],
                         "word_band_db": mixed["word_band_db"],
                         "processing_time": round(time.time() - started, 1)},
                "warnings": warnings,
            }
            (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
            job.update(status="completed", progress=100, stage="完了", result=result)
    except ResingError as exc:
        job.update(status="error", error=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception(f"[{task_id}] re-sing failed: {exc}")
        job.update(status="error", error=str(exc))


def start(task_id: str, output_dir: Path, voice, **options) -> Dict:
    """歌い直しを別スレッドで始める。すでに走っていればそのまま返す。"""
    job = JOBS.get(task_id)
    if job and job.get("status") in ("queued", "running"):
        return job
    JOBS[task_id] = job = {"status": "queued", "progress": 0, "stage": "待機中"}
    threading.Thread(target=run, args=(task_id, output_dir, voice), kwargs=options, daemon=True).start()
    return job


def taken(meta: Dict) -> List[List[int]]:
    """いま採用されているテイク ([区間, テイク番号] の一覧。区間に分けない歌付与では区間 0)。"""
    return sorted([int(t.get("section") or 0), int(t["take"])] for t in meta["takes"] if t.get("selected"))


def outdated(result: Dict, output_dir: Path) -> Optional[str]:
    """歌い直しが今の状態より古い理由。"takes" = 後でテイクを差し替えた / "engine" = 作り方が新しくなった / None。"""
    try:
        meta = json.loads((output_dir / "overlay.json").read_text(encoding="utf-8"))
        if "source_takes" in result and result["source_takes"] != taken(meta):
            return "takes"
    except (OSError, ValueError, KeyError):
        return None
    return None if result.get("engine") == ENGINE_VERSION else "engine"


def status(task_id: str, output_dir: Path) -> Dict:
    """進行中・完了した歌い直しの状態。サーバーを再起動した後は、保存した結果を返す。"""
    job = JOBS.get(task_id)
    if job is None:
        try:
            saved = json.loads((output_dir / "resing" / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"status": "none"}
        job = {"status": "completed", "progress": 100, "stage": "完了", "result": saved}
    if job.get("status") != "completed":
        return job
    return dict(job, outdated=outdated(job["result"], output_dir))
