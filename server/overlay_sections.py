"""歌付与 (ACE-Step lego) を曲の区間ごとに行うための計画・組み立て・声の比較。

曲全体を 1 回で生成すると歌詞の一部しか歌わない。2026-11-15 に 3 分のインスト・歌詞 24 行で測ると:
    曲全体を 4 テイク                 最良テイクで 24 行中 11 行
    5 区間 × 4 テイク (区間ごとに最良)   24 行中 15 行 (伸びなかった 1 区間を除くと 20 行中 15 行)
区間ごとに作ると種で声が変わる (話者埋め込みの類似度 平均 0.83、最小 0.67) が、ある区間の歌声ステムを
ACE-Step の reference_audio に渡すと 平均 0.97、最小 0.95 まで揃い、歌詞の一致は変わらなかった。

区間の時刻は、曲の構成 (song_map) を読んで決める。小節のはっきりしない曲では、歌詞のセクションの長さ (モーラ数) に
比例して曲の長さを割り振る。どちらでも、ずれる所はタグに開始時刻を書ける:  [Verse 1 @0:15]  [Chorus @1:02.5]
行の無いタグ ([Intro] [Interlude] など) は歌わない区間として時間だけ確保する。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from beats import track
from lyrics_ja import SECTION_TAG, process_line, section_label
from song_map import LyricBlock, SongMap, place

logger = logging.getLogger("SunoArchitect.OverlaySections")

MAX_SECTION_SECONDS = 40.0     # これより長いセクションは行で二分する (40 秒で歌詞 8 行中 7 行を確認済み)
MIN_SECTION_SECONDS = 12.0     # これより短いセクションは隣とまとめる
LINE_PAUSE_MORAE = 4           # 行間の息継ぎぶんの重み
EMPTY_SECTION_WEIGHT = 24      # 行の無いセクション (前奏・間奏) の重み。歌詞 2 行ぶん
UNTAGGED_GROUP_LINES = 4       # タグの無い歌詞を何行ずつ区切るか
GUIDE_RATE_MIN, GUIDE_RATE_MAX = 0.6, 1.7   # 歌詞量あたりの長さが中央値のこの範囲を外れた区間は下歌を信用しない
GUIDE_LEAD_SECONDS = 1.5       # 下歌の歌い出しより、これだけ前から区間を始める
GUIDE_FIRST_LEAD_SECONDS = 8.0 # 最初の区間は前奏を少し聴かせる
EDGE_LOUD_DBFS = -35.0         # ステムの端がこれより大きければ、歌の途中で切れているとみて長めにフェードする
LONG_FADE_SECONDS = 0.15
BEAT_SNAP_SECONDS = 1.0        # 境界をこの範囲で最寄りの拍へ寄せる
MIN_CONFIDENCE = 0.15          # 小節の頭がこれより曖昧な曲 (3 拍子など) は、曲の構成に合わせず歌詞の量で割り振る
EDGE_FADE_SECONDS = 0.03
_TIME_IN_TAG = re.compile(r"\s*@?\s*(\d{1,2}):(\d{2}(?:\.\d+)?)\s*(?=[\]］)）】])")


@dataclass
class SectionPlan:
    index: int
    start: float
    end: float
    lyrics: str            # この区間の歌詞 (元の表記。タグの時刻の指定は除いてある)
    n_lines: int
    label: str
    timed: bool = False    # 開始時刻が歌詞のタグで指定された

    @property
    def duration(self) -> float:
        return self.end - self.start

    def to_dict(self) -> Dict[str, Any]:
        return {"section": self.index + 1, "start": round(self.start, 2), "end": round(self.end, 2),
                "label": self.label, "lyrics": self.lyrics, "n_lines": self.n_lines, "timed": self.timed}


def strip_time_tags(lyrics: str) -> str:
    """タグの時刻指定 (@m:ss) を取り除いた歌詞。モデルと採点にはこちらを渡す。"""
    out = []
    for raw in lyrics.replace("\r\n", "\n").split("\n"):
        out.append(_TIME_IN_TAG.sub("", raw) if SECTION_TAG.match(raw) else raw)
    return "\n".join(out)


def _line_weight(line: str) -> float:
    try:
        morae = process_line(line).morae
    except Exception:  # noqa: BLE001 - 読めない行は文字数で代用
        morae = 0
    compact = re.sub(r"\s+", "", line)
    return max(float(morae), len(compact) / 2.0) + LINE_PAUSE_MORAE


def _blocks(lyrics: str) -> List[Dict[str, Any]]:
    blocks: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    for row, raw in enumerate(lyrics.replace("\r\n", "\n").split("\n")):
        if not raw.strip():
            continue
        tag = SECTION_TAG.match(raw)
        if tag:
            time: Optional[float] = None
            found = _TIME_IN_TAG.search(raw)
            if found:
                time = int(found.group(1)) * 60 + float(found.group(2))
            clean = _TIME_IN_TAG.sub("", raw).strip()
            current = {"tag": clean, "label": section_label(SECTION_TAG.match(clean)["name"]), "lines": [], "time": time, "row": row}
            blocks.append(current)
            continue
        if current is None:
            current = {"tag": "", "label": "", "lines": [], "time": None}
            blocks.append(current)
        current["lines"].append(raw.strip())
    # タグの無い長い歌詞は数行ずつに区切る。
    if len(blocks) == 1 and not blocks[0]["tag"] and len(blocks[0]["lines"]) > UNTAGGED_GROUP_LINES + 2:
        lines = blocks[0]["lines"]
        blocks = [{"tag": "", "label": "", "lines": lines[i:i + UNTAGGED_GROUP_LINES], "time": None}
                  for i in range(0, len(lines), UNTAGGED_GROUP_LINES)]
        if len(blocks) > 1 and len(blocks[-1]["lines"]) < 2:
            blocks[-2]["lines"] += blocks.pop()["lines"]
    for b in blocks:
        b["weight"] = sum(_line_weight(ln) for ln in b["lines"]) if b["lines"] else float(EMPTY_SECTION_WEIGHT)
    return blocks


def lyric_blocks(blocks: Sequence[Dict[str, Any]]) -> List[LyricBlock]:
    """歌うセクションを、song_map.place で置く形にする。歌わないセクション ([Interlude] など) は、次のセクションの印として残す。"""
    out: List[LyricBlock] = []
    for before, b in zip([None, *blocks], blocks):
        if b["lines"]:
            morae = [max(1, round(_line_weight(ln) - LINE_PAUSE_MORAE)) for ln in b["lines"]]
            out.append(LyricBlock(b["label"], b["lines"], morae, after_rest=bool(before) and not before["lines"]))
    return out


def _apply_guide(blocks: List[Dict[str, Any]], line_times: Dict[int, Tuple[float, float]]) -> None:
    """下歌テイクで各行が歌われた時刻から、時刻指定の無いブロックの開始時刻を決める。

    ブロックの最初に見つかった行の歌い出しから、その前の行のぶんと歌い出し前の余白を引く。
    1 行も見つからなかったブロックは決めずに残し、前後から比例配分させる。
    """
    index = 0
    for b in blocks:
        b["first_line"] = index
        index += len(b["lines"])
    sung = [(line_times[b["first_line"] + k], _line_weight(ln))
            for b in blocks for k, ln in enumerate(b["lines"]) if b["first_line"] + k in line_times]
    if not sung:
        return
    seconds_per_weight = sum(t[1] - t[0] for t, _w in sung) / max(1e-6, sum(w for _t, w in sung))
    previous_end = 0.0
    first_vocal = True
    for b in blocks:
        found = [(k, line_times[b["first_line"] + k]) for k in range(len(b["lines"])) if b["first_line"] + k in line_times]
        if found and b["time"] is None:
            k, (start, _end) = found[0]
            before = sum(_line_weight(ln) for ln in b["lines"][:k]) * seconds_per_weight
            lead = GUIDE_FIRST_LEAD_SECONDS if first_vocal else GUIDE_LEAD_SECONDS
            estimate = start - before - lead
            if not first_vocal and estimate < previous_end + 0.2:
                estimate = min(start, (previous_end + start) / 2.0) if start > previous_end else previous_end
            b["time"] = max(0.0, estimate)
            b["guided"] = True
        if found:
            previous_end = max(previous_end, found[-1][1][1])
        if b["lines"]:
            first_vocal = False


def _drop_wrong_times(blocks: List[Dict[str, Any]], duration: float) -> None:
    """並びに合わない時刻指定は無視する。"""
    last = -1.0
    for b in blocks:
        t = b["time"]
        if t is not None and (t <= last or t >= duration):
            logger.warning(f"Ignoring section time {t}s of '{b['tag']}' (out of order or beyond the song)")
            b["time"], b["ignored"] = None, True
        elif t is not None:
            last = t


def _assign_times(blocks: List[Dict[str, Any]], duration: float) -> None:
    """各ブロックに start/end を付ける。時刻指定のあるブロックを固定点に、間を重みで比例配分する。"""
    _drop_wrong_times(blocks, duration)
    if blocks and blocks[0]["time"] is None:
        blocks[0]["time_fixed"] = 0.0
    anchors = [(i, b["time"] if b["time"] is not None else b.get("time_fixed"))
               for i, b in enumerate(blocks) if b["time"] is not None or "time_fixed" in b]
    if anchors and anchors[0][0] != 0:
        anchors.insert(0, (0, 0.0))
    anchors.append((len(blocks), duration))
    for (i0, t0), (i1, t1) in zip(anchors, anchors[1:]):
        run = blocks[i0:i1]
        total = sum(b["weight"] for b in run) or 1.0
        t = float(t0)
        for b in run:
            b["start"] = t
            t += (float(t1) - float(t0)) * b["weight"] / total
            b["end"] = t
    for b in blocks:
        b["timed"] = b["time"] is not None and not b.get("guided")


def _split_long(blocks: List[Dict[str, Any]], max_len: float) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    queue = list(blocks)
    while queue:
        b = queue.pop(0)
        if b["end"] - b["start"] <= max_len or len(b["lines"]) < 2:
            out.append(b)
            continue
        weights = [_line_weight(ln) for ln in b["lines"]]
        half, acc, cut = sum(weights) / 2.0, 0.0, 1
        for i, w in enumerate(weights[:-1]):
            acc += w
            cut = i + 1
            if acc >= half:
                break
        on_bar = b.get("line_starts")                   # 曲の構成に合わせて置いたときは、行の頭の小節で分ける
        mid = on_bar[cut] if on_bar else b["start"] + (b["end"] - b["start"]) * sum(weights[:cut]) / sum(weights)
        first = dict(b, lines=b["lines"][:cut], end=mid, line_starts=on_bar and on_bar[:cut])
        second = dict(b, lines=b["lines"][cut:], start=mid, timed=False, line_starts=on_bar and on_bar[cut:])
        queue[:0] = [first, second]
    return out


def _merge_short(blocks: List[Dict[str, Any]], min_len: float, max_len: float, max_gap: float = float("inf")) -> List[Dict[str, Any]]:
    """min_len より短い区間を隣とまとめる。間が max_gap より長く空いている (間奏のある) 隣とはまとめない。"""
    def joined(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
        text_a = a.get("text") or _block_text(a)
        text_b = b.get("text") or _block_text(b)
        label = a["label"] if a["label"] == b["label"] or not b["label"] else f"{a['label']} + {b['label']}".strip(" +")
        return dict(a, lines=a["lines"] + b["lines"], end=b["end"], text=f"{text_a}\n{text_b}", label=label)

    out = list(blocks)
    changed = True
    while changed:
        changed = False
        for i, b in enumerate(out):
            if not b["lines"] or b["end"] - b["start"] >= min_len:
                continue
            nxt = out[i + 1] if i + 1 < len(out) and out[i + 1]["lines"] else None
            prv = out[i - 1] if i > 0 and out[i - 1]["lines"] else None
            if nxt is not None and nxt["start"] - b["end"] > max_gap:
                nxt = None
            if prv is not None and b["start"] - prv["end"] > max_gap:
                prv = None
            if nxt is not None and nxt["end"] - b["start"] <= max_len:
                out[i:i + 2] = [joined(b, nxt)]
            elif prv is not None and b["end"] - prv["start"] <= max_len:
                out[i - 1:i + 1] = [joined(prv, b)]
            else:
                continue
            changed = True
            break
    return out


def _block_text(b: Dict[str, Any]) -> str:
    return "\n".join(([b["tag"]] if b["tag"] else []) + b["lines"])


def set_times(parts: Sequence[LyricBlock], blocks: List[Dict[str, Any]], song: SongMap) -> None:
    """タグの時刻を、歌うセクション (parts = lyric_blocks(blocks)) の小節の指定にする。時刻はだいたいでよく、いちばん近い小節になる。

    時刻のあるセクション (歌わないものも) の前は、そこまでに歌い終え、次は、そこから後で歌い出す。範囲を先に決めておかないと、
    入らない置き方のほうが点が良いときに、入る置き方を捨ててしまう (place の、行の長さをそろえない置き方。2026-12-28)。
    歌わないセクションの時刻は、前のセクションの終わりを決めたもの (exact)。
    """
    _drop_wrong_times(blocks, song.duration)
    waiting, part, since = iter(parts), None, 0
    for b in blocks:
        bar = None if b["time"] is None else int(round(song.bar_at(b["time"])))
        if bar is not None:
            since = bar
            if part:
                part.within, part.exact = (part.within[0], min(bar, part.within[1])), part.exact or bar < part.within[1] and not b["lines"]
        if b["lines"]:
            part = next(waiting)
            part.at, part.within = bar, (since, part.within[1])


def _placed(lyrics: str, song: SongMap, repeat_chorus: bool) -> List[Dict[str, Any]]:
    """歌うセクションを、曲の構成 (song_map) に合わせて置いたもの。start と end は、歌う最初と最後の小節線。うまく置けないときは空。

    タグに時刻のあるセクションはそこから歌い、残りはその間に置く。
    """
    blocks = _blocks(lyrics)
    sung = [b for b in blocks if b["lines"]]
    if not sung or song.confidence < MIN_CONFIDENCE:
        return []
    parts = lyric_blocks(blocks)
    set_times(parts, blocks, song)
    found = place(song, parts, repeat_chorus)
    if found is None:
        return []
    for p, b in zip(found[0], sung):
        b["times"], b["timed"] = p.times, b["time"] is not None
        b["lines"] = b["lines"] * p.times
        b["line_starts"] = [song.time(p.bar + k * p.bars_per_line) for k in range(len(b["lines"]))]
        b["start"], b["end"] = song.time(p.bar), song.time(p.bar + p.bars)
    return sung


def preview(lyrics: str, song: Optional[SongMap], duration: float, repeat_chorus: bool = True) -> Dict[str, Any]:
    """始める前に見せる、歌うセクションの位置。row は、そのタグが歌詞の何行目か (0 始まり。タグが無ければ None)。
    ignored は、タグの時刻が前後の順番に合わず、使わなかったもの。

    placement = "lyrics" は、曲の構成に合わせて置けず、歌詞の量で割り振ったもの (歌付与では、下歌を作って置き直す)。
    """
    placed = _placed(lyrics, song, repeat_chorus) if song else []
    placement = "map" if placed else "lyrics"
    if not placed:
        blocks = _blocks(lyrics)
        _assign_times(blocks, duration)
        placed = [b for b in blocks if b["lines"]]
    return {"placement": placement, "sections": [
        {"label": b["label"] or f"区間 {k}", "row": b.get("row"), "start": round(b["start"], 2), "end": round(b["end"], 2),
         "first_line": b["lines"][0], "n_lines": len(b["lines"]) // b.get("times", 1), "times": b.get("times", 1),
         "timed": bool(b.get("timed")), "ignored": bool(b.get("ignored"))} for k, b in enumerate(placed, 1)]}


def plan_on_map(lyrics: str, song: SongMap, repeat_chorus: bool = True, max_len: float = MAX_SECTION_SECONDS,
                min_len: float = MIN_SECTION_SECONDS) -> List[SectionPlan]:
    """曲の構成 (song_map) に合わせて置いた区間の一覧。うまく置けないときは空。

    歌わない間奏は、どの区間にも入れない。区間の前後には、歌い出しと語尾のために最大 1 小節の余白を取る。
    """
    sung = _placed(lyrics, song, repeat_chorus)
    if not sung:
        return []
    for a, b in zip([None] + sung, sung + [None]):
        gap = (b["start"] if b else song.duration) - (a["end"] if a else 0.0)
        margin = max(0.0, min(240.0 / song.tempo, gap / 2 if a and b else gap))
        if a:
            a["end"] += margin
        if b:
            b["start"] -= margin
    cut = _merge_short(_split_long(sung, max_len), min_len, max_len, max_gap=240.0 / song.tempo)
    for before, b, after in zip([None] + cut, cut, cut[1:] + [None]):     # 短い区間は、歌の無い前後へ広げる
        b["end"] = min(max(b["end"], b["start"] + min_len), after["start"] if after else song.duration)
        b["start"] = max(min(b["start"], b["end"] - min_len), before["end"] if before else 0.0)
    return _to_plans(cut)


def _to_plans(blocks: Sequence[Dict[str, Any]]) -> List[SectionPlan]:
    plans: List[SectionPlan] = []
    for b in blocks:
        if not b["lines"] or b["end"] - b["start"] < 2.0:
            continue
        plans.append(SectionPlan(index=len(plans), start=float(b["start"]), end=float(b["end"]),
                                 lyrics=b.get("text") or _block_text(b), n_lines=len(b["lines"]),
                                 label=b["label"] or f"区間 {len(plans) + 1}", timed=bool(b.get("timed"))))
    return plans


def plan_sections(lyrics: str, duration: float, beat_times: Optional[Sequence[float]] = None,
                  max_len: float = MAX_SECTION_SECONDS, min_len: float = MIN_SECTION_SECONDS,
                  line_times: Optional[Dict[int, Tuple[float, float]]] = None) -> List[SectionPlan]:
    """歌詞のある区間の一覧 (時刻順)。歌詞が無いか曲の長さが分からなければ空。

    line_times: 下歌テイクで歌詞の各行 (タグを除いた 0 始まりの通し番号) が歌われた (開始, 終了) 秒。
    渡すと、歌詞の量からの比例配分ではなく、実際に歌われた位置に区間を置く (タグの時刻指定が優先)。
    """
    if not duration or duration <= 0:
        return []
    blocks = _blocks(lyrics)
    if not any(b["lines"] for b in blocks):
        return []
    if line_times:
        _apply_guide(blocks, line_times)
        # 下歌が行を飛ばすと、その区間だけ極端に短く (隣が長く) なる。歌詞の量に対する長さが他と
        # 大きく違う区間は、その前後の位置を捨てて比例配分に戻す。
        for _ in range(4):
            _assign_times(blocks, float(duration))
            vocal = [b for b in blocks if b["lines"]]
            rates = [(b["end"] - b["start"]) / b["weight"] for b in vocal]
            median = float(np.median(rates))
            odd = [b for b, r in zip(vocal, rates) if r < median * GUIDE_RATE_MIN or r > median * GUIDE_RATE_MAX]
            dropped = False
            for b in odd:
                i = blocks.index(b)
                for target in (b, blocks[i + 1] if i + 1 < len(blocks) else None):
                    if target is not None and target.get("guided") and target["time"] is not None:
                        target["time"] = None
                        target["guided"] = False
                        dropped = True
            if not dropped:
                break
    _assign_times(blocks, float(duration))
    blocks = _merge_short(_split_long(blocks, max_len), min_len, max_len)

    beats = np.asarray(beat_times if beat_times is not None else [], dtype=float)
    for i in range(1, len(blocks)):
        if blocks[i].get("timed") or not beats.size:
            continue
        t = blocks[i]["start"]
        nearest = float(beats[int(np.argmin(np.abs(beats - t)))])
        if abs(nearest - t) <= BEAT_SNAP_SECONDS and blocks[i - 1]["start"] < nearest < blocks[i]["end"]:
            blocks[i]["start"] = nearest
            blocks[i - 1]["end"] = nearest
    return _to_plans(blocks)


def beat_times_of(audio_path: Path) -> List[float]:
    import librosa

    try:
        y, sr = librosa.load(str(audio_path), sr=22050, mono=True)
        pulse = track(y, sr)
        return [float(t) for t in pulse.beats] if pulse else []
    except Exception as exc:  # noqa: BLE001 - 拍が取れなければ境界を寄せないだけ
        logger.warning(f"Beat tracking failed for {audio_path.name}: {exc}")
        return []


def cut_section_audio(instrumental_path: Path, plans: Sequence[SectionPlan], out_dir: Path) -> List[Path]:
    """各区間のインストを WAV で切り出す (モデルに聴かせる用。ミックスには元のファイルを使う)。"""
    import librosa
    import soundfile as sf

    y, sr = librosa.load(str(instrumental_path), sr=None, mono=False)
    if y.ndim == 1:
        y = y[np.newaxis, :]
    paths: List[Path] = []
    for plan in plans:
        target = out_dir / f"section_{plan.index + 1}" / "instrumental.wav"
        target.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(target), y[:, int(plan.start * sr):int(plan.end * sr)].T, sr)
        paths.append(target)
    return paths


def cut_window(instrumental_path: Path, start: float, end: float, target: Path) -> Path:
    """インストの start〜end 秒を WAV で切り出す。"""
    import librosa
    import soundfile as sf

    y, sr = librosa.load(str(instrumental_path), sr=None, mono=False, offset=max(0.0, start),
                         duration=max(0.0, end - start))
    if y.ndim == 1:
        y = y[np.newaxis, :]
    target.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(target), y.T, sr)
    return target


def assemble_stem(pieces: Sequence[Tuple[SectionPlan, Path]], total_seconds: float, out_path: Path) -> Path:
    """区間ごとの歌声ステムを曲の時間軸に並べた 1 本のステムを書く。"""
    import librosa
    import soundfile as sf

    sr: Optional[int] = None
    canvas: Optional[np.ndarray] = None
    for plan, path in pieces:
        audio, piece_sr = sf.read(str(path), always_2d=True, dtype="float32")
        audio = audio.T
        if sr is None:
            sr = piece_sr
            canvas = np.zeros((2, int(round(total_seconds * sr)) + 1), dtype=np.float32)
        elif piece_sr != sr:
            audio = librosa.resample(audio, orig_sr=piece_sr, target_sr=sr)
        if audio.shape[0] == 1:
            audio = np.repeat(audio, 2, axis=0)
        audio = audio[:2, :int(round(plan.duration * sr))].copy()
        probe = max(1, int(0.08 * sr))
        for at_end in (False, True):
            edge = audio[:, -probe:] if at_end else audio[:, :probe]
            loud = 10.0 * np.log10(float(np.mean(np.square(edge, dtype=np.float64))) + 1e-12) > EDGE_LOUD_DBFS
            fade = min(int((LONG_FADE_SECONDS if loud else EDGE_FADE_SECONDS) * sr), audio.shape[1] // 2)
            if fade > 0:
                ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
                if at_end:
                    audio[:, -fade:] *= ramp[::-1]
                else:
                    audio[:, :fade] *= ramp
        start = int(round(plan.start * sr))
        end = min(start + audio.shape[1], canvas.shape[1])
        canvas[:, start:end] += audio[:, :end - start]
    if canvas is None or sr is None:
        raise ValueError("No section stems to assemble")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), canvas.T, sr)
    return out_path


# ── 声の比較 ──────────────────────────────────────────────────────────────
_encoder = None


def voice_embedding(vocal_path: Path) -> Optional[np.ndarray]:
    """歌声ステムの話者埋め込み (Resemblyzer, CPU)。使えなければ None。"""
    global _encoder
    try:
        import librosa
        from resemblyzer import VoiceEncoder, preprocess_wav

        if _encoder is None:
            _encoder = VoiceEncoder(device="cpu", verbose=False)
        y, _ = librosa.load(str(vocal_path), sr=16000, mono=True)
        wav = preprocess_wav(y, source_sr=16000)
        if len(wav) < 16000:
            return None
        return _encoder.embed_utterance(wav)
    except Exception as exc:  # noqa: BLE001 - 声の比較は選別の補助。無くても進める
        logger.warning(f"Voice embedding failed for {vocal_path.name}: {exc}")
        return None


def voice_similarity(a: Optional[np.ndarray], b: Optional[np.ndarray]) -> Optional[float]:
    if a is None or b is None:
        return None
    return float(np.dot(a, b))
