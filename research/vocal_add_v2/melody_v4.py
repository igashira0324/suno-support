"""v4 の楽譜づくり (2026-12-14)。melody_from_take.py (v3) の部品を使い、割り当てと後処理を直す。

v3 を別モデルで確かめて分かった弱点への対応:
  1. 語の途中に長い伸ばし・休みが入る (「あしあ……とは」「な……んどでも」)
     → 歌詞を文節に分け、文節の途中の長い伸ばし・休み・音符の読み飛ばしに罰をつけて割り当て直す
  2. 行と行の間に息継ぎが無い (「のばしてな」) → 行頭の罰を強め、行末の音符を縮めて 0.2 秒あける
  3. 短い音符に 1 オクターブ近い飛び (pYIN の誤り) → 前後の高さへ戻す
  4. 0.15 秒未満の飾りの音符 (声の揺れ) → 前の音符にまとめる
  5. 長い音符が伴奏の和音から外れている → 和音の確信が高く、その音名が伴奏で弱いときだけ、近い和音の音へ
出力: work/melody_v4.json (melody.json と同じ形)
"""
from __future__ import annotations

import argparse
import json
from typing import List, Optional

import librosa
import numpy as np

from melody_from_take import (HOP, MIN_NOTE, RANGE, SR, Note, estimate_key, mora_anchors, scale_pcs,
                              segment_notes, sixteenth_grid, snap, to_scale)
from v2lib import WORK, load_run, save_json, section_sources, voice

LONG_IOI = 0.7      # 秒。文節の途中でこれより長く伸ばすと罰
LONG_REST = 0.3     # 秒。文節の途中でこれより長く休むと罰
ANCHOR_CAP = 4.0    # 仮歌の聞き取り時刻からのずれの罰の上限 (v3 は 8)
HOLD_CAP = 20.0     # 文節の途中の伸ばし・休みの罰の上限
FINAL_MIN = 0.35    # 文節の最後の音符の最低の長さ (後ろが休みのとき)
BREATH = 0.2        # 行と行の間にあけたい秒数
CONTENT = ("名詞", "動詞", "形容詞", "副詞", "連体詞", "接続詞", "感動詞", "接頭詞")


def word_ends(line: str, n_morae: int, phonemes_for) -> List[bool]:
    """行のモーラごとに「文節の最後のモーラか」。空白は必ず文節の切れ目。数が合わなければ空白だけを使う。"""
    from lyrics_ja import _token_kana, _tokenizer, process_line
    from svs_lyrics import to_kana, to_morae
    ends = [False] * n_morae
    pos_m = 0
    ok = True
    for chunk in line.split():
        toks = list(_tokenizer().tokenize(chunk))
        counts, starts = [], []
        prev_prefix = False
        for t in toks:
            parts = t.part_of_speech.split(",")
            kana = process_line(t.surface, kana=True).kana if len(toks) == 1 else None
            starts.append(parts[0] in CONTENT and parts[1] not in ("非自立", "接尾") and not prev_prefix)
            prev_prefix = parts[0] == "接頭詞"
        whole = len(to_morae(to_kana(chunk), phonemes_for))
        # トークンごとのモーラ数: 先頭から足していった読みのモーラ数の差で求める
        acc, prev = "", 0
        for t in toks:
            acc += t.surface
            c = len(to_morae(to_kana(acc), phonemes_for))
            counts.append(c - prev)
            prev = c
        if prev != whole or pos_m + whole > n_morae:
            ok = False
            break
        p = pos_m
        for k, (c, st) in enumerate(zip(counts, starts)):
            if k > 0 and st and p > pos_m:
                ends[p - 1] = True
            p += c
        pos_m += whole
        ends[pos_m - 1] = True
    if not ok or pos_m != n_morae:
        from svs_lyrics import to_kana as tk, to_morae as tm
        ends, p = [False] * n_morae, 0
        for chunk in line.split():
            p += len(tm(tk(chunk), phonemes_for))
            if 0 < p <= n_morae:
                ends[p - 1] = True
    ends[-1] = True
    return ends


def align(anchors, line_start, wend, notes: List[Note]):
    m, n = len(anchors), len(notes)
    INF = 1e18
    cost = np.full((m + 1, n + 1), INF)
    back = {}
    cost[0][0] = 0.0

    def ac(i, t):
        a = anchors[i]
        return 0.0 if a is None else min(abs(a - t) / 0.15, ANCHOR_CAP)

    def hold(i, j_first, j_next):
        """モーラ i を notes[j_first] から歌い、次の音符が j_next のとき、文節の途中の伸ばし・休みの罰。"""
        if wend[i] or j_next >= n:
            return 0.0
        ioi = notes[j_next].start - notes[j_first].start
        rest = notes[j_next].start - notes[j_next - 1].end
        over = max(ioi - LONG_IOI, 0.0) + max(rest - LONG_REST, 0.0)
        return 0.0 if over <= 0 else min(HOLD_CAP, 3.0 + 6.0 * over)

    for i in range(m + 1):
        for j in range(n + 1):
            c = cost[i][j]
            if c >= INF:
                continue
            if i == 0 or i == m or line_start[i]:
                skip = 0.8
            elif wend[i - 1]:
                skip = 1.5
            else:
                # 文節の途中で音符を飛ばすと、その音符のぶんだけ語の途中が空く
                lost = (notes[j + 1].start - notes[j].start) if j + 1 < n else (notes[j].end - notes[j].start if j < n else 0)
                skip = min(HOLD_CAP, 4.0 + 6.0 * max(0.0, lost - 0.3))
            if j < n and c + skip < cost[i][j + 1]:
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
                    + hold(i + r - 1, j, j + 1) - (notes[j].start + dur * (r - 1) / r - notes[j].start > LONG_IOI) * 0
                if nc < cost[i + r][j + 1]:
                    cost[i + r][j + 1], back[(i + r, j + 1)] = nc, ("split", i, j, r)
    best_j = int(np.argmin([cost[m][j] + 0.8 * (n - j) for j in range(n + 1)]))
    steps, state = [], (m, best_j)
    while state != (0, 0):
        op = back[state]
        steps.append(op)
        state = (op[1], op[2])
    steps.reverse()
    return steps, float(cost[m][best_j])


# ── 伴奏の和音 ─────────────────────────────────────────────────────────
def estimate_chords(y: np.ndarray, beats: np.ndarray):
    """拍ごとの和音 (長・短の三和音 24 種)。返り値: 拍の時刻, 和音の構成音名の集合, 確信度。"""
    yh = librosa.effects.harmonic(y)
    C = librosa.feature.chroma_cqt(y=yh, sr=SR, hop_length=512)
    bf = librosa.time_to_frames(beats, sr=SR, hop_length=512)
    Cb = librosa.util.sync(C, bf, aggregate=np.median)[:, 1:len(beats)]        # 拍 k 〜 k+1
    Cb = Cb / (np.linalg.norm(Cb, axis=0, keepdims=True) + 1e-9)
    temps, tones = [], []
    for root in range(12):
        for third in (4, 3):
            t = np.zeros(12)
            pcs = [root, (root + third) % 12, (root + 7) % 12]
            t[pcs] = 1.0
            temps.append(t / np.linalg.norm(t))
            tones.append(set(pcs))
    S = np.array(temps) @ Cb                                                  # (24, 拍)
    T = S.shape[1]
    stay = 0.12                                                               # 同じ和音が続くことへの加点
    dp = np.zeros_like(S)
    bk = np.zeros(S.shape, dtype=int)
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
    conf = []
    for t, c in enumerate(path):
        others = [S[k, t] for k in range(24) if len(tones[k] & tones[c]) < 2]   # 構成音を 2 つ共有する和音は別扱いにしない
        conf.append(float(S[c, t] - max(others)))
    return beats[: T], [tones[c] for c in path], np.array(conf), C


def refine(clean: list, lines_of: list, wend: list, grid: np.ndarray, pcs: List[int], chords, stats: dict) -> list:
    """clean: [start, end, pitch, kana, phonemes, mora] の並び (時刻順)。"""
    line = lambda s: lines_of[s[5]]
    # 3. 短い音符の大きな飛びを戻す
    for k, s in enumerate(clean):
        prev = clean[k - 1] if k > 0 and line(clean[k - 1]) == line(s) else None
        nxt = clean[k + 1] if k + 1 < len(clean) and line(clean[k + 1]) == line(s) else None
        ioi = (clean[k + 1][0] - s[0]) if k + 1 < len(clean) else s[1] - s[0]
        ref = prev or nxt
        if ref is None:
            continue
        far_prev = prev is None or abs(s[2] - prev[2]) >= 7
        far_next = nxt is None or abs(s[2] - nxt[2]) >= 5
        if far_prev and far_next and (min(ioi, s[1] - s[0]) < 0.3 or abs(s[2] - ref[2]) >= 9):
            s[2] = ref[2]
            stats["pitch_outliers"] += 1
    # 4. 短い飾りの音符 (メリスマ) を前の音符にまとめる
    out = []
    for k, s in enumerate(clean):
        nxt_start = clean[k + 1][0] if k + 1 < len(clean) else s[1]
        if s[3] == "ー" and out and min(nxt_start - s[0], 9) < 0.15 or (s[3] == "ー" and s[1] - s[0] < 0.1):
            if out:
                out[-1][1] = max(out[-1][1], s[1])
                stats["melisma_merged"] += 1
                continue
        out.append(s)
    clean = out
    # 5. 和音から外れた長い音符を寄せる
    bt, tones, conf, C = chords
    ft = 512 / SR
    for k, s in enumerate(clean):
        nxt_start = clean[k + 1][0] if k + 1 < len(clean) and line(clean[k + 1]) == line(s) else s[1]
        dur = max(s[1], min(nxt_start, s[1] + 1.6)) - s[0]
        if dur < 0.4:
            continue
        b0 = int(np.clip(np.searchsorted(bt, s[0] + 0.05) - 1, 0, len(tones) - 1))
        b1 = int(np.clip(np.searchsorted(bt, s[0] + dur - 0.05) - 1, 0, len(tones) - 1))
        # 音符の大半を占める拍の和音
        idx = max(range(b0, b1 + 1), key=lambda b: min(s[0] + dur, bt[b + 1] if b + 1 < len(bt) else 1e9) - max(s[0], bt[b]))
        if conf[idx] < 0.08 or s[2] % 12 in tones[idx]:
            continue
        a, b = int(s[0] / ft), max(int((s[0] + dur) / ft), int(s[0] / ft) + 1)
        c = C[:, a:b].mean(1)
        rank = list(np.argsort(-c)).index(s[2] % 12)
        if rank < 5:                                  # 伴奏でもよく鳴っている音名なら触らない (7th・9th など)
            continue
        cands = [p for p in range(s[2] - 2, s[2] + 3) if p % 12 in tones[idx] and p % 12 in pcs and RANGE[0] - 2 <= p <= RANGE[1] + 2]
        if not cands:
            continue
        s[2] = min(cands, key=lambda p: (abs(p - s[2]), -c[p % 12]))
        stats["chord_snapped"] += 1
    # 2. 行と行の間をあける
    for a, b in zip(clean, clean[1:]):
        a[1] = min(a[1], b[0])
        if line(a) != line(b) and b[0] - a[1] < BREATH:
            new_end = b[0] - BREATH
            if new_end - a[0] >= 0.18:
                a[1] = new_end
                stats["breath_made"] += 1
            else:
                stats["breath_missing"] += 1
    # 6. 文節の最後の音が短いまま休みに入ると聞き取れない (「みゃくう(つ)」)。休みに余裕があれば 0.35 秒まで伸ばす
    for k, a in enumerate(clean):
        nxt = clean[k + 1][0] if k + 1 < len(clean) else a[1] + 9.0
        last_of_mora = k + 1 >= len(clean) or clean[k + 1][5] != a[5] or line(clean[k + 1]) != line(a)
        if wend[a[5]] and last_of_mora and nxt - a[1] >= 0.3 and a[1] - a[0] < FINAL_MIN:
            a[1] = min(a[0] + FINAL_MIN, nxt - BREATH)
            stats["final_lengthened"] += 1
    return clean


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(WORK / "melody_v4.json"))
    ap.add_argument("--no-chords", action="store_true")
    ap.add_argument("--octave-up", default="", help="1 オクターブ上げる区間 (例: 2 または 2,5)")
    args = ap.parse_args()
    from svs_lyrics import parse_lyrics, split_lines

    run = load_run()
    duration = float(run["duration"])
    y, _ = librosa.load(run["instrumental_path"], sr=SR, mono=True)
    tonic, mode = estimate_key(y)
    pcs = scale_pcs(tonic, mode)
    _, beats = librosa.beat.beat_track(y=y, sr=SR, units="time")
    grid = sixteenth_grid(beats, duration)
    chords = estimate_chords(y, beats)
    v = voice()
    sources = section_sources(run)
    med = []
    for src in sources:
        st_, _ = librosa.load(str(src.stem), sr=SR, mono=True, duration=20)
        f0, vf, _ = librosa.pyin(st_, fmin=80, fmax=900, sr=SR, hop_length=HOP)
        med.extend(librosa.hz_to_midi(f0[vf]).tolist())
    centre = (RANGE[0] + RANGE[1]) / 2
    shift = min((-12, 0, 12), key=lambda sh: abs(float(np.median(med)) + sh - centre))

    sections, report = [], []
    for src in sources:
        stem, _ = librosa.load(str(src.stem), sr=SR, mono=True)
        notes, st = segment_notes(stem)
        for nt in notes:
            nt.start += src.start
            nt.end += src.start
        texts = split_lines(src.lyrics)
        lines = parse_lyrics(src.lyrics, v.phonemes_for)
        assert len(texts) == len(lines), (src.index, len(texts), len(lines))
        morae = [mo for line in lines for mo in line]
        line_start = [k == 0 for line in lines for k in range(len(line))]
        line_of = [src.index * 100 + li for li, line in enumerate(lines) for _ in line]
        wend = [e for text, line in zip(texts, lines) for e in word_ends(text, len(line), v.phonemes_for)]
        words = json.loads(src.words.read_text(encoding="utf-8"))["words"] if src.words else []
        for w in words:
            w["start"] += src.start
            w["end"] += src.start
        anchors = mora_anchors([mo.kana for mo in morae], words)
        steps, total = align(anchors, line_start, wend, notes)
        for nt in notes:
            p = to_scale(nt.midi + shift, pcs)
            while p < RANGE[0] - 2:
                p += 12
            while p > RANGE[1] + 2:
                p -= 12
            nt.pitch = p
        sung = []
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
        for s in sung:
            s[0] = snap(s[0], grid)
        sung.sort(key=lambda s: (s[5], s[0]))
        clean = []
        for s in sung:
            if clean and s[0] <= clean[-1][0] + 0.06:          # 同じ升目にぶつかったら次の 16 分へ
                later = grid[grid > clean[-1][0] + 0.06]
                s[0] = float(later[0]) if len(later) else clean[-1][0] + 0.13
            clean.append(s)
        for a, b in zip(clean, clean[1:]):
            a[1] = min(max(a[1], a[0] + MIN_NOTE), b[0])
        clean[-1][1] = max(clean[-1][1], clean[-1][0] + MIN_NOTE)
        stats = {"pitch_outliers": 0, "melisma_merged": 0, "chord_snapped": 0, "breath_made": 0, "breath_missing": 0, "final_lengthened": 0}
        if args.no_chords:
            chords_ = (chords[0], chords[1], np.zeros_like(chords[2]), chords[3])
        clean = refine(clean, line_of, wend, grid, pcs, chords_ if args.no_chords else chords, stats)
        # 文節の途中に残った長い伸ばし・休みを数える
        mid = 0
        for a, b in zip(clean, clean[1:]):
            if line_of[a[5]] == line_of[b[5]] and a[5] != b[5] and not wend[a[5]] \
                    and (b[0] - a[0] > LONG_IOI + 0.3 or b[0] - a[1] > LONG_REST + 0.3):
                mid += 1
        rep = {"section": src.index, "label": src.label, "morae": len(morae), "notes_in_take": len(notes),
               "notes_sung": len(clean), "dp_cost": round(total, 1), "midword_long_holds": mid,
               "skipped_notes": sum(1 for o in steps if o[0] == "skip"), **stats,
               "pitch_range": [int(min(s[2] for s in clean)), int(max(s[2] for s in clean))]}
        report.append(rep)
        print(json.dumps(rep, ensure_ascii=False))
        sections.append({"section": src.index, "label": src.label, "start": src.start, "end": src.end,
                         "notes": [{"start": round(s[0], 4), "end": round(s[1], 4), "pitch": int(s[2]),
                                    "kana": s[3], "phonemes": s[4], "mora": s[5], "line": line_of[s[5]],
                                    "word_end": bool(wend[s[5]])} for s in clean]})

    # 同じ歌詞の繰り返しは、うまく割り当てられた方を借りる (v3 と同じ規則)
    lyr = {src.index: "".join(split_lines(src.lyrics)) for src in sources}
    by_idx = {sec["section"]: sec for sec in sections}
    rep_by = {r["section"]: r for r in report}
    per_mora = {k: (rep_by[k]["dp_cost"] + 4 * rep_by[k]["midword_long_holds"]) / max(1, rep_by[k]["morae"]) for k in rep_by}
    for k, sec in by_idx.items():
        twins = [j for j in by_idx if j != k and lyr[j] == lyr[k]
                 and abs((by_idx[j]["end"] - by_idx[j]["start"]) - (sec["end"] - sec["start"])) < 2.0]
        if not twins:
            continue
        best = min(twins, key=lambda j: per_mora[j])
        span = lambda s_: s_["notes"][-1]["end"] - s_["notes"][0]["start"]
        cramped = span(sec) < 0.75 * span(by_idx[best])
        if per_mora[best] * 1.5 >= per_mora[k] and not cramped:
            continue
        delta = sec["start"] - by_idx[best]["start"]
        moved = []
        for nt in by_idx[best]["notes"]:
            st = snap(nt["start"] + delta, grid)
            moved.append(dict(nt, start=round(st, 4), end=round(st + nt["end"] - nt["start"], 4),
                              line=k * 100 + nt["line"] % 100))
        for a, b in zip(moved, moved[1:]):
            a["end"] = min(a["end"], b["start"])
        sec["notes"] = moved
        rep_by[k]["borrowed_from"] = best
        print(f"section {k}: borrowed from {best} (cramped={cramped}, cost/mora {per_mora[k]:.2f} -> {per_mora[best]:.2f})")

    for k in [int(x) for x in args.octave_up.split(",") if x.strip()]:
        for nt in by_idx[k]["notes"]:
            nt["pitch"] += 12
        rep_by[k]["octave_up"] = True
    save_json(args.out and __import__("pathlib").Path(args.out),
              {"key": [tonic, mode], "tempo_beat_gap": float(np.median(np.diff(beats))),
               "duration": duration, "sections": sections, "report": report})
    print("->", args.out)


if __name__ == "__main__":
    main()
