"""生成テイク (ACE-Step lego の採用テイク) の歌声ステムから旋律を採り、利用者の歌詞のモーラを割り当てる。

    歌声ステム → pYIN で基本周波数 → 音符に区切る (音高の変化 + 子音の立ち上がり)
               → 調の音階へ丸める・拍の 16 分グリッドへ寄せる・声域へ移調
    Whisper の単語時刻 (テイク採点時のキャッシュ) → 歌詞のモーラの目安時刻
    → 動的計画法でモーラと音符を対応づける (1 モーラ = 1〜3 音符のメリスマ、1 音符を 2〜3 モーラに分割、
      余った音符は休符)

CPU だけで動く。出力: work/melody.json (区間ごとの音符列) と統計。
使い方: python melody_from_take.py
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from typing import List, Optional, Tuple

import librosa
import numpy as np
from scipy.ndimage import median_filter

from v2lib import WORK, kana_of, load_run, save_json, section_sources, voice

SR = 22050
HOP = 256
FRAME = HOP / SR
PITCH_SPLIT = 0.8        # 半音。これ以上の変化が続いたら別の音符
PITCH_HOLD = 5           # その変化が続くフレーム数 (約 58ms)
MIN_NOTE = 0.07          # 秒。これより短い音符は隣に吸収
ONSET_SPLIT_MIN = 0.16   # 秒。これより長い音符だけを子音の立ち上がりで分ける
PHRASE_GAP = 0.25        # 秒。これ以上空いたら別のフレーズ
RANGE = (57, 76)         # 移調で収めたい声域 (コシラズの楽な範囲 60-74 に少し余裕)


@dataclass
class Note:
    start: float
    end: float
    midi: float           # 丸める前の中央値
    pitch: int = 0        # 音階に丸め・移調した後
    onset_err: float = 0.0  # 16 分グリッドへ寄せる前のずれ (秒)


# ── 調と拍 ─────────────────────────────────────────────────────────────
MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def estimate_key(y: np.ndarray) -> Tuple[int, str]:
    chroma = librosa.feature.chroma_cqt(y=y, sr=SR).mean(1)
    best = max([(np.corrcoef(np.roll(MAJ, k), chroma)[0, 1], k, "major") for k in range(12)]
               + [(np.corrcoef(np.roll(MIN, k), chroma)[0, 1], k, "minor") for k in range(12)])
    return best[1], best[2]


def scale_pcs(tonic: int, mode: str) -> List[int]:
    steps = [0, 2, 4, 5, 7, 9, 11] if mode == "major" else [0, 2, 3, 5, 7, 8, 10]
    return sorted((tonic + s) % 12 for s in steps)


def to_scale(midi: float, pcs: List[int]) -> int:
    cands = [int(np.floor(midi)) + d for d in range(-2, 3)]
    cands = [c for c in cands if c % 12 in pcs]
    return min(cands, key=lambda c: abs(c - midi))


def sixteenth_grid(beats: np.ndarray, duration: float) -> np.ndarray:
    gap = float(np.median(np.diff(beats)))
    head = int(np.ceil(beats[0] / gap)) + 2
    tail = int(np.ceil((duration - beats[-1]) / gap)) + 2      # 拍検出は曲末より手前で止まる
    ext = np.concatenate([[beats[0] - gap * k for k in range(head, 0, -1)], beats,
                          [beats[-1] + gap * k for k in range(1, tail + 1)]])
    grid = [a + (b - a) * q / 4 for a, b in zip(ext, ext[1:]) for q in range(4)]
    return np.array([g for g in grid if -0.5 <= g <= duration + 0.5])


def snap(t: float, grid: np.ndarray) -> float:
    return float(grid[np.argmin(np.abs(grid - t))])


# ── 音符への区切り ─────────────────────────────────────────────────────
def segment_notes(stem: np.ndarray) -> Tuple[List[Note], dict]:
    f0, vflag, vprob = librosa.pyin(stem, fmin=80, fmax=900, sr=SR, hop_length=HOP)
    rms = librosa.feature.rms(y=stem, hop_length=HOP)[0][: len(f0)]
    loud = 20 * np.log10(rms + 1e-9) > 20 * np.log10(rms.max() + 1e-9) - 35
    voiced = vflag & (vprob > 0.4) & loud
    midi = np.where(voiced, librosa.hz_to_midi(np.nan_to_num(f0, nan=1.0)), np.nan)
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
        # 有声区間 i..j を音高の変化で切る
        start = i
        k = i
        while k < j:
            seg = sm[start:k + 1]
            ref = np.nanmedian(seg)
            if k - start >= PITCH_HOLD and np.all(np.abs(sm[k:k + PITCH_HOLD] - ref) > PITCH_SPLIT) \
                    and not np.isnan(sm[k:k + PITCH_HOLD]).any():
                notes.append(Note(start * FRAME, k * FRAME, float(np.nanmedian(sm[start:k]))))
                start = k
            k += 1
        notes.append(Note(start * FRAME, j * FRAME, float(np.nanmedian(sm[start:j]))))
        i = j
    # 同じ高さで続く音節を子音の立ち上がりで分ける
    out: List[Note] = []
    onset_t = onsets * FRAME
    for note in notes:
        cuts = [t for t in onset_t if note.start + 0.08 < t < note.end - 0.08] \
            if note.end - note.start >= ONSET_SPLIT_MIN else []
        edges = [note.start] + cuts + [note.end]
        for a, b in zip(edges, edges[1:]):
            fa, fb = int(a / FRAME), max(int(b / FRAME), int(a / FRAME) + 1)
            core = sm[fa + (fb - fa) // 5: fb - (fb - fa) // 5 or fb]
            m = float(np.nanmedian(core)) if np.isfinite(core).any() else note.midi
            out.append(Note(a, b, m))
    # 短すぎる音符を前の音符へ吸収
    merged: List[Note] = []
    for note in out:
        if merged and note.end - note.start < MIN_NOTE and note.start - merged[-1].end < 0.03:
            merged[-1].end = note.end
        elif note.end - note.start >= MIN_NOTE * 0.6:
            merged.append(note)
    stats = {"voiced_fraction": float(voiced.mean()), "raw_notes": len(notes), "notes": len(merged)}
    return merged, stats


# ── 歌詞の目安時刻 ─────────────────────────────────────────────────────
def mora_anchors(morae_kana: List[str], words: List[dict]) -> List[Optional[float]]:
    """歌詞のモーラごとに、テイクの中でその音が歌われた目安時刻 (見つからなければ None)。"""
    import difflib
    tgt_chars, tgt_owner = [], []
    for idx, kana in enumerate(morae_kana):
        for ch in kana_of(kana) or kana:
            tgt_chars.append(ch)
            tgt_owner.append(idx)
    heard_chars, heard_time = [], []
    for w in words:
        k = kana_of(w.get("kana") or w["text"])
        if not k:
            continue
        step = (w["end"] - w["start"]) / len(k)
        for c, ch in enumerate(k):
            heard_chars.append(ch)
            heard_time.append(w["start"] + c * step)
    anchors: List[Optional[float]] = [None] * len(morae_kana)
    sm = difflib.SequenceMatcher(None, "".join(tgt_chars), "".join(heard_chars), autojunk=False)
    for a, b, size in sm.get_matching_blocks():
        if size < 2:          # 1 文字だけの一致は偶然が多い
            continue
        for d in range(size):
            owner = tgt_owner[a + d]
            if anchors[owner] is None:
                anchors[owner] = heard_time[b + d]
    return anchors


# ── モーラと音符の対応 (動的計画法) ─────────────────────────────────────
def align(anchors: List[Optional[float]], line_start: List[bool], notes: List[Note]):
    m, n = len(anchors), len(notes)
    INF = 1e18
    cost = np.full((m + 1, n + 1), INF)
    back = {}
    cost[0][0] = 0.0

    def ac(i: int, t: float) -> float:
        a = anchors[i]
        return 0.0 if a is None else min(abs(a - t) / 0.15, 8.0)

    def gap_before(j: int) -> float:
        return 9.0 if j == 0 else notes[j].start - notes[j - 1].end

    for i in range(m + 1):
        for j in range(n + 1):
            c = cost[i][j]
            if c >= INF:
                continue
            # 音符を休符にする。行の途中で休むと語の途中で息継ぎになるので高くつける
            skip = 0.8 if (i == 0 or i == m or line_start[i]) else 2.5
            if j < n and c + skip < cost[i][j + 1]:
                cost[i][j + 1], back[(i, j + 1)] = c + skip, ("skip", i, j)
            if i == m or j == n:
                continue
            ls = 0.6 if (line_start[i] and i > 0 and gap_before(j) < 0.1) else 0.0
            for k in range(1, 4):                                    # 1 モーラ = k 音符
                if j + k > n:
                    break
                if k > 1 and notes[j + k - 1].start - notes[j + k - 2].end > 0.06:
                    break
                nc = c + ac(i, notes[j].start) + 0.35 * (k - 1) + ls
                if nc < cost[i + 1][j + k]:
                    cost[i + 1][j + k], back[(i + 1, j + k)] = nc, ("take", i, j, k)
            dur = notes[j].end - notes[j].start
            for r in (2, 3):                                         # 1 音符を r モーラに分割
                if i + r > m or dur < r * 0.09 or any(line_start[i + q] for q in range(1, r)):
                    continue
                nc = c + sum(ac(i + q, notes[j].start + dur * q / r) for q in range(r)) + 0.6 * (r - 1) + ls
                if nc < cost[i + r][j + 1]:
                    cost[i + r][j + 1], back[(i + r, j + 1)] = nc, ("split", i, j, r)
    # 終点: 全モーラを使い切った最小コスト (残りの音符は休符)
    best_j = int(np.argmin([cost[m][j] + 0.8 * (n - j) for j in range(n + 1)]))
    steps, state = [], (m, best_j)
    while state != (0, 0):
        op = back[state]
        steps.append(op)
        if op[0] == "skip":
            state = (op[1], op[2])
        elif op[0] == "take":
            state = (op[1], op[2])
        else:
            state = (op[1], op[2])
    steps.reverse()
    return steps, float(cost[m][best_j])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(WORK / "melody.json"))
    args = ap.parse_args()

    from svs_lyrics import parse_lyrics, split_lines

    run = load_run()
    duration = float(run["duration"])
    y, _ = librosa.load(run["instrumental_path"], sr=SR, mono=True)
    tonic, mode = estimate_key(y)
    pcs = scale_pcs(tonic, mode)
    _, beats = librosa.beat.beat_track(y=y, sr=SR, units="time")
    grid = sixteenth_grid(beats, duration)
    v = voice()

    sources = section_sources(run)
    # 曲全体の移調量: 全テイクの有声音の中央値が声域の中央に最も近いオクターブ
    med = []
    for src in sources:
        st_, _ = librosa.load(str(src.stem), sr=SR, mono=True, duration=20)
        f0, vf, _ = librosa.pyin(st_, fmin=80, fmax=900, sr=SR, hop_length=HOP)
        med.extend(librosa.hz_to_midi(f0[vf]).tolist())
    centre = (RANGE[0] + RANGE[1]) / 2
    song_shift = min((-12, 0, 12), key=lambda sh: abs(float(np.median(med)) + sh - centre))
    print("song median midi", round(float(np.median(med)), 1), "shift", song_shift)

    sections, report = [], []
    for src in sources:
        stem, _ = librosa.load(str(src.stem), sr=SR, mono=True)
        notes, st = segment_notes(stem)
        for nt in notes:                                  # 区間の頭 → 曲の絶対時刻
            nt.start += src.start
            nt.end += src.start
        lines = parse_lyrics(src.lyrics, v.phonemes_for)
        morae = [mo for line in lines for mo in line]
        line_start = [k == 0 for line in lines for k in range(len(line))]
        line_of = [src.index * 100 + li for li, line in enumerate(lines) for _ in line]
        words = json.loads(src.words.read_text(encoding="utf-8"))["words"] if src.words else []
        for w in words:
            w["start"] += src.start
            w["end"] += src.start
        anchors = mora_anchors([mo.kana for mo in morae], words)
        steps, total = align(anchors, line_start, notes)

        # 拍への寄せ・音階・移調
        for nt in notes:
            s = snap(nt.start, grid)
            nt.onset_err = nt.start - s
        # 移調は曲全体で 1 つ (区間ごとに変えるとテイクの違いで 1 オクターブ飛ぶ)。
        # 声域より大きく外れた音だけオクターブを折り返す。
        shift = song_shift
        for nt in notes:
            p = to_scale(nt.midi + shift, pcs)
            while p < RANGE[0] - 2:
                p += 12
            while p > RANGE[1] + 2:
                p -= 12
            nt.pitch = p

        sung = []   # (start, end, pitch, kana, phonemes)
        for op in steps:
            if op[0] == "take":
                _, i, j, k = op
                mo = morae[i]
                for q in range(k):
                    nt = notes[j + q]
                    kana, ph = (mo.kana, mo.phonemes) if q == 0 else ("ー", [mo.phonemes[-1]])
                    sung.append([nt.start, nt.end, nt.pitch, kana, ph, i])
            elif op[0] == "split":
                _, i, j, r = op
                nt = notes[j]
                d = (nt.end - nt.start) / r
                for q in range(r):
                    mo = morae[i + q]
                    sung.append([nt.start + d * q, nt.start + d * (q + 1), nt.pitch, mo.kana, mo.phonemes, i + q])
        # 拍へ寄せる (頭だけ。終わりは次の音符の頭か元の終わり)
        for s in sung:
            s[0] = snap(s[0], grid)
        sung.sort(key=lambda s: s[0])
        clean = []
        for s in sung:
            if clean and s[0] <= clean[-1][0] + 0.06:          # 寄せた結果ぶつかった音符は前へ戻す
                s[0] = clean[-1][0] + 0.07
            clean.append(s)
        for a, b in zip(clean, clean[1:]):
            a[1] = min(max(a[1], a[0] + MIN_NOTE), b[0])
        clean[-1][1] = max(clean[-1][1], clean[-1][0] + MIN_NOTE)

        n_take = sum(1 for o in steps if o[0] == "take")
        n_split = sum(o[3] for o in steps if o[0] == "split")
        n_mel = sum(o[3] - 1 for o in steps if o[0] == "take")
        n_skip = sum(1 for o in steps if o[0] == "skip")
        anchored = sum(a is not None for a in anchors)
        errs = np.abs([nt.onset_err for nt in notes])
        rep = {"section": src.index, "label": src.label, "morae": len(morae), "notes": len(notes),
               "anchored": anchored, "take": n_take, "split_morae": n_split, "melisma_notes": n_mel,
               "skipped_notes": n_skip, "dp_cost": round(total, 1), "shift": shift,
               "onset_err_ms_median": round(float(np.median(errs)) * 1000, 1),
               "pitch_range": [int(min(s[2] for s in clean)), int(max(s[2] for s in clean))], **st}
        report.append(rep)
        print(json.dumps(rep, ensure_ascii=False))
        sections.append({"section": src.index, "label": src.label, "start": src.start, "end": src.end,
                         "notes": [{"start": round(s[0], 4), "end": round(s[1], 4), "pitch": s[2],
                                    "kana": s[3], "phonemes": s[4], "mora": s[5],
                                    "line": line_of[s[5]]} for s in clean]})

    # 同じ歌詞の繰り返し (2 回目のサビなど) は、採りやすかった方の旋律を時刻をずらして使う。
    # テイクが途中で歌わなくなった区間を救う (2026-12-10: サビ 2 の採用テイクは前半 7 秒を歌っていなかった)。
    lyr = {src.index: "".join(split_lines(src.lyrics)) for src in sources}
    by_idx = {sec["section"]: sec for sec in sections}
    rep_by = {r["section"]: r for r in report}
    per_mora = {k: rep_by[k]["dp_cost"] / max(1, rep_by[k]["morae"]) for k in rep_by}
    for k, sec in by_idx.items():
        twins = [j for j in by_idx if j != k and lyr[j] == lyr[k]
                 and abs((by_idx[j]["end"] - by_idx[j]["start"]) - (sec["end"] - sec["start"])) < 2.0]
        if not twins:
            continue
        best = min(twins, key=lambda j: per_mora[j])

        def span(sec_):
            return sec_["notes"][-1]["end"] - sec_["notes"][0]["start"]
        # 採りにくかった (コストが 1.5 倍超) か、歌っている時間が片割れの 75% 未満 (歌詞を詰め込んだ) なら借りる
        cramped = span(sec) < 0.75 * span(by_idx[best])
        if per_mora[best] * 1.5 >= per_mora[k] and not cramped:
            continue
        delta = sec["start"] - by_idx[best]["start"]
        moved = []
        for nt in by_idx[best]["notes"]:
            st = snap(nt["start"] + delta, grid)
            moved.append(dict(nt, start=round(st, 4), end=round(st + nt["end"] - nt["start"], 4),
                              line=k * 100 + nt["line"] % 100))   # 行番号は借り先の区間のものにする
        for a, b in zip(moved, moved[1:]):
            a["end"] = min(a["end"], b["start"])
        sec["notes"] = moved
        rep_by[k]["borrowed_from"] = best
        print(f"section {k}: melody borrowed from section {best} (cramped={cramped}) "
              f"(cost/mora {per_mora[k]:.2f} -> {per_mora[best]:.2f})")

    save_json(args.out if isinstance(args.out, type(WORK)) else WORK / "melody.json",
              {"key": [tonic, mode], "tempo_beat_gap": float(np.median(np.diff(beats))),
               "duration": duration, "sections": sections, "report": report})
    print("key", tonic, mode, "->", WORK / "melody.json")


if __name__ == "__main__":
    main()
