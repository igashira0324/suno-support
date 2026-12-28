"""伴奏に合う歌の旋律を作曲モデルに書かせ、歌詞どおりに DiffSinger で歌わせる (曲全体の試作)。

    server/venv    compose_song.py plan  ov_xxxxxxxx           伴奏の地図 → 歌詞の置き場所 → 骨組み       (work/cs_…/plan.json)
    acemusic/.venv compose_song.py write ov_xxxxxxxx [-n 6]    セクションごとに旋律の候補を書かせて選ぶ     (drafts.json)
                   (--gpu なら GPU で書く。CPU では 1 曲 27 分)
    server/venv    compose_song.py sing  ov_xxxxxxxx           選んだ旋律を DiffSinger に歌わせて元インストに重ねる
                                                             (work/fs_<ov_…>/ds_compose/{score.json, voice.wav, vocal.wav, mix.wav})

仮歌 (ACE-Step lego) は使わない。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import time
import warnings
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

warnings.filterwarnings("ignore")
if os.name == "nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "server")]

MAJOR = (0, 2, 4, 5, 7, 9, 11)
NOTE = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}
NOTE.update({"Db": 1, "Eb": 3, "Gb": 6, "Ab": 8, "Bb": 10})
# 作曲モデルが歌に使う音域は、実際に歌う高さより 1 オクターブ上 (72〜86 が中心)。書かせてから 12 下げる
RANGE = {"verse": (69, 84), "pre": (70, 86), "bridge": (70, 86), "chorus": (72, 88), "outro": (69, 86)}
WRITTEN_ABOVE = 12
TEMPERATURE = 0.9               # 0.7 だと前のセクションの出だしをなぞった候補ばかりになる
TAG = {"verse": "verse", "pre": "pre-chorus", "chorus": "chorus", "bridge": "bridge", "outro": "outro"}
CAPTION = "An emotional J-pop song with a clear, expressive female lead vocal, a memorable chorus melody, drums, bass and piano."


def folder(task: str) -> Path:
    path = HERE / "work" / f"cs_{task}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def source(task: str) -> dict:
    """伴奏のファイルと歌詞。run_song.py に --instrumental と --lyrics で渡した曲か、保存してある歌付与。"""
    own = folder(task) / "source.json"
    if own.exists():
        return read(own)
    meta = read(ROOT / "outputs/vocal_overlay" / task / "overlay.json")
    return {"instrumental": meta["instrumental_path"], "lyrics": meta["result"]["lyrics_original"]}


def tones_of(chord: str) -> Tuple[int, set]:
    minor = chord.endswith("m")
    root = NOTE[chord[:-1] if minor else chord]
    return root, {root, (root + (3 if minor else 4)) % 12, (root + 7) % 12}


def finer(p: dict) -> dict:
    """倍の速さの曲として書き直した plan。1 小節を 2 小節に分けるだけで、歌う時刻は変わらない (song_map.finely)。"""
    sections = []
    for s in p["sections"]:
        at = np.arange(2 * len(s["times"]) - 1) / 2
        sections.append({**s, "bar": 2 * s["bar"], "bars": 2 * s["bars"], "per": 2 * s["per"], "chords": [[name, name] for pair in s["chords"] for name in pair],
                         "groups": [{**g, "bar": 2 * g["bar"], "bars": 2 * g["bars"]} for g in s["groups"]],
                         "times": [round(float(t), 4) for t in np.interp(at, np.arange(len(s["times"])), s["times"])]})
    return {**p, "tempo": 2 * p["tempo"], "sections": sections}


# ── 1. 伴奏の地図と歌詞から骨組みを作る ─────────────────────────────────────
def plan(task: str) -> None:
    import song_map as sm
    from lead_melody import LAB
    from lead_placement import CannotPlace, lead_in, place_lyrics
    from map_check import cached_map
    from music_key import region_between, steps_between
    from resing import word_ends
    from routers.svs import svs_service
    from svs_lyrics import LyricsError, parse_lyrics

    voice = svs_service.voice
    voice._load_dictionary()
    given = source(task)
    heard = HERE.parent / "vocal_add_v4" / "work" / task / "_lead" / "sheetsage" / LAB          # 主旋律 (hear.py read)。あれば、それに合う所へ置く
    lead = lead_in(heard) if heard.exists() else None
    song = cached_map(given["instrumental"], HERE / "work" / f"map_{task}.pkl", lead=lead)
    try:
        sung = place_lyrics(given["lyrics"], song, voice.phonemes_for, lead)
    except CannotPlace as problem:
        raise SystemExit(str(problem)) from None
    def halves(line: dict, cut: int) -> List[str]:
        """行の文字を、cut モーラ目で 2 つに分ける (Flash には 1 フレーズを 1 行として見せる)。
        熟語の途中などで切れて読めないときは、かなで返す。"""
        text, kana = line["text"], [m["kana"] for m in line["morae"]]
        for i in range(1, len(text)):
            try:
                left, right = (parse_lyrics(t, voice.phonemes_for) for t in (text[:i], text[i:]))
            except LyricsError:                         # 「壊」だけ、など
                continue
            if left and right and [[m.kana for m in x[0]] for x in (left, right)] == [kana[:cut], kana[cut:]]:
                return [text[:i].strip(), text[i:].strip()]
        return ["".join(kana[:cut]), "".join(kana[cut:])]

    main_key = region_between(song.keys, 0.0, song.duration)
    sections = []
    for _, block, readings, p in sung:
        lines = [{"text": t, "morae": [{"kana": m.kana, "phonemes": list(m.phonemes)} for m in ln], "ends": word_ends(t, len(ln), voice.phonemes_for)}
                 for t, ln in zip(block.lines, readings)]
        first = song.bars[p.bar]
        steps = steps_between(main_key, first.key)
        chords = []
        for bar in song.bars[p.bar:p.bar + p.bars]:
            back = steps_between(main_key, bar.key)
            named = []
            for name in bar.chords:
                root, _ = tones_of(name)
                named.append(sm.chord_name((root - back) % 12, name.endswith("m"), main_key))
            chords.append(named)
        groups, per, lines = [], p.bars_per_line, lines * p.times
        for k, line in enumerate(lines):
            m = len(line["morae"])
            at, long = p.line(k, len(lines))            # 行の長さがそろっていない区間では、主旋律のフレーズの頭 (小節の途中もある)
            cut = None
            if per == 4 and not p.starts:               # 1 行 4 小節は、文節の切れ目で 2 小節ずつの 2 フレーズに分ける
                ends = [i + 1 for i, e in enumerate(line["ends"][:-1]) if e]
                cut = min(ends, key=lambda c: abs(c - m / 2), default=None)
                cut = cut if cut and 2 <= cut <= m - 2 else m // 2
            spans = [(0, cut), (cut, m)] if cut else [(0, m)]
            texts_of = halves(line, cut) if cut else [line["text"]]
            for q, (a, b) in enumerate(spans):
                groups.append({"line": k, "from": a, "to": b, "bar": at + q * 2, "bars": long if p.starts else long // len(spans),
                               "text": texts_of[q]})
        sections.append({"label": block.label, "kind": block.kind, "bar": p.bar, "bars": p.bars,
                         "per": per, "transpose": steps, "chords": chords, "groups": groups, "lines": lines,
                         "times": [round(song.unit(p.bar, u), 4) for u in range(p.bars * 16 + 1)],
                         "start": round(song.time(p.bar), 3), "end": round(song.time(p.bar + p.bars), 3)})
        print(f"{block.label:10s} {block.kind:7s} bars {p.bar}-{p.bar + p.bars - 1}  {sections[-1]['start']}-{sections[-1]['end']}s"
              f"  +{steps}  " + " | ".join(" ".join(dict.fromkeys(c)) for c in chords))
        print("            " + " / ".join(str(g["to"] - g["from"]) for g in groups))
    key = sm.chord_name(main_key.tonic, main_key.mode == "minor", main_key)          # 楽譜の K: に書く形 (Ab、Fm)
    made = {
        "task": task, "instrumental": given["instrumental"], "duration": song.duration, "tempo": song.tempo,
        # key_name は、モデルが自分の計画に書くときの綴り (A♭ major、F minor。acemusic/options.py の score_metas と同じ)
        "key": key, "key_name": f"{key.rstrip('m').replace('b', '♭')} {main_key.mode}", "family": main_key.family,
        "lyrics": "\n\n".join(f"[{s['label']}]\n" + "\n".join(g["text"] for g in s["groups"]) for s in sections), "sections": sections}
    if sm.finely(song, lead) == 2:
        made = finer(made)
        print(f"主旋律がほとんど 16 分なので、倍の速さ ({made['tempo']:.0f} BPM) の曲として歌います")
    write_json(folder(task) / "plan.json", made)


# ── 2. 書かせて選ぶ ───────────────────────────────────────────────────────
def skeleton(section: dict, key: str):
    from flash_lm import Cell, Skeleton
    low, high = RANGE.get(section["kind"], RANGE["verse"])
    parts, counts, breaks, literal = [], {}, {}, ""
    group_of = {}
    for g, group in enumerate(section["groups"]):
        n = group["to"] - group["from"]
        counts[g] = (n, n + 1)
        ends = section["lines"][group["line"]]["ends"][group["from"]:group["to"]]
        breaks[g] = frozenset(k + 1 for k, end in enumerate(ends[:-1]) if end)          # 休んでよいのは文節の切れ目だけ
        for b in range(group["bar"], group["bar"] + group["bars"]):
            group_of[b] = (g, group["bar"] + group["bars"])
    total = len(section["chords"])
    for b, names in enumerate(section["chords"]):
        g, end = group_of[b]
        spans = [(names[0], 16)] if names[0] == names[1] else [(names[0], 8), (names[1], 8)]
        for k, (name, units) in enumerate(spans):
            literal += f'"{name}"'
            left = (end - b - 1) * 16 + sum(u for _, u in spans[k + 1:])
            last = b == end - 1 and k == len(spans) - 1
            if last:                                    # フレーズの終わりに 8 分音符 1 つぶんの息継ぎ
                parts += [literal, Cell(units - 2, group=g, after=0, ends_group=True, key=key)]
                literal = "z2"
            else:
                parts += [literal, Cell(units, group=g, after=left - 2, key=key)]
                literal = ""
        literal += "|"
        if b % 4 == 3 or b == total - 1:
            literal += f"\nV: Ins\nZ{b % 4 + 1 if b % 4 else 1}|\n" + ("V: Vocal\n" if b < total - 1 else "")
    parts.append(literal)
    return Skeleton(parts, counts=counts, low=low, high=high, max_leap=12, min_units=1.5, breaks=breaks, max_short=4)


def assign(notes: List[Tuple[int, int, int]], n_morae: int, ends: List[bool]) -> Tuple[List[Tuple[int, bool]], float]:
    """音符ごとの (モーラ番号, 伸ばしか)。音符が 1 つ多いときは、いちばん自然に伸ばせるモーラに 2 つ割り当てる。"""
    def awkward(owner) -> float:
        cost = 0.0
        for a, b, x, y in zip(notes, notes[1:], owner, owner[1:]):
            rest, ioi = b[0] - a[0] - a[1], b[0] - a[0]
            if y[1]:
                cost += 5.0 * (rest > 0) + 0.5 * max(0, abs(b[2] - a[2]) - 2) + 0.4 * (abs(b[2] - a[2]) == 0)
            elif not ends[x[0]]:
                cost += 0.35 * max(0, rest - 1) + 0.12 * max(0, ioi - 6)
        return cost
    plain = [(i, False) for i in range(n_morae)]
    if len(notes) == n_morae:
        return plain, awkward(plain)
    options = []
    for p in range(n_morae):
        owner = plain[:p + 1] + [(p, True)] + plain[p + 1:]
        options.append((awkward(owner) - 0.3 * ends[p], owner))
    cost, owner = min(options, key=lambda o: o[0])
    return owner, cost


def split_groups(notes, section) -> List[List[Tuple[int, int, int]]]:
    return [[n for n in notes if g["bar"] * 16 <= n[0] < (g["bar"] + g["bars"]) * 16] for g in section["groups"]]


def heads_of(notes, section: dict) -> List[tuple]:
    """各フレーズの出だし 4 音の形 (音程の動きと間隔)。"""
    return [tuple((b[2] - a[2], b[0] - a[0]) for a, b in zip(ns, ns[1:4])) for ns in split_groups(notes, section)]


def rate(notes, section: dict, family: int, tempo: float, used: Sequence[tuple] = ()) -> Tuple[float, Dict[str, float]]:
    """旋律の候補の点 (0 に近いほど良い)。目安の値は、実際の歌の採譜の統計 (同音 0.13、順次進行 0.45、8 度近い跳躍 0.04) と、
    Flash が自由に書いた歌 (2 音の往復 0.10、3 度 0.27)。used = 種類の違うセクションで使ったフレーズの出だし。"""
    pitches = [n[2] for n in notes]
    moves = [b - a for a, b in zip(pitches, pitches[1:])]
    share = lambda test: sum(test(m) for m in moves) / max(1, len(moves))  # noqa: E731
    part: Dict[str, float] = {}
    swing = sum(a == c != b and b == d for a, b, c, d in zip(pitches, pitches[1:], pitches[2:], pitches[3:]))
    part["swing"] = -4.0 * max(0.0, swing / max(1, len(pitches) - 3) - 0.06)      # ソファソファ…という往復
    part["thirds"] = 1.6 * min(0.25, share(lambda m: 3 <= abs(m) <= 4))
    heads = heads_of(notes, section)
    part["heads"] = -0.35 * max(0, max(heads.count(h) for h in heads) - max(2, len(heads) // 2))
    part["used"] = -1.0 * sum(h in used for h in heads) / len(heads)               # サビが A メロと同じ出だしにならないように
    scale = {(family + d) % 12 for d in MAJOR}
    seconds = 60.0 / tempo / 4
    same = share(lambda m: m == 0)
    part["same"] = -3.0 * max(0.0, same - 0.30)
    run = longest = 1
    for m in moves:
        run = run + 1 if m == 0 else 1
        longest = max(longest, run)
    part["run"] = -0.25 * max(0, longest - 4)
    part["variety"] = -0.35 * max(0, 5 - len(set(pitches)))
    part["leaps"] = -4.0 * max(0.0, sum(abs(m) > 7 for m in moves) / max(1, len(moves)) - 0.06)
    steps = share(lambda m: 0 < abs(m) <= 2)
    part["steps"] = 0.8 * min(0.45, steps) - 2.0 * max(0.0, steps - 0.60)
    part["outside"] = -4.0 * sum(p % 12 not in scale for p in pitches) / len(pitches)
    # 強拍 (1・3 拍目) で始まる音と長い音が、その時の和音の音か
    strong = hits = 0.0
    for start, units, pitch in notes:
        chord = section["chords"][min(start // 16, len(section["chords"]) - 1)][(start % 16) // 8]
        weight = (1.0 if start % 8 == 0 else 0.0) + (1.0 if units >= 4 else 0.0)
        strong += weight
        hits += weight * (pitch % 12 in tones_of(chord)[1])
    part["chord"] = -2.5 * (1 - hits / strong) if strong else -1.0
    gaps = [b[0] - a[0] for a, b in zip(notes, notes[1:])]
    part["rapid"] = -2.0 * max(0.0, sum(g * seconds < 0.15 for g in gaps) / max(1, len(gaps)) - 0.08)
    groups = split_groups(notes, section)
    words = 0.0
    for g, ns in zip(section["groups"], groups):
        ends = section["lines"][g["line"]]["ends"][g["from"]:g["to"]]
        words += assign(ns, g["to"] - g["from"], ends[:-1] + [True])[1]
    part["words"] = -0.6 * words / len(groups)
    part["tails"] = 0.5 * sum(ns[-1][1] >= 3 for ns in groups if ns) / len(groups)
    shapes = [tuple(b[2] - a[2] for a, b in zip(ns, ns[1:])) for ns in groups]
    copies = max(shapes.count(s) for s in shapes)
    part["copies"] = -0.4 * max(0, copies - max(2, len(shapes) // 2))
    span = max(pitches) - min(pitches)
    part["span"] = -0.15 * max(0, 7 - span) - 0.15 * max(0, span - 15)
    return sum(part.values()), {k: round(v, 2) for k, v in part.items()}


def compose_all(task: str, n: int, threads: int, seed: int, gpu: bool = False) -> None:
    if gpu:
        os.environ["FLASH_LM_GPU"] = "1"
    import flash_lm as F
    p = read(folder(task) / "plan.json")
    head = ('X:1\nT:\nM:4/4\nL:1/16\nQ:1/4=%d\nV: Vocal clef=treble name="Vocal Melody" snm="Vocal"\n'
            'V: Ins clef=treble name="Ins Melody" snm="Inst."\nK:%s\n' % (round(p["tempo"]), p["key"]))
    lm = F.FlashLM(threads=threads, device="cuda" if gpu else "cpu")
    fields = {"bpm": round(p["tempo"]), "caption": CAPTION, "duration": round(p["duration"]), "keyscale": p["key_name"],
              "language": "ja", "timesignature": "4"}
    written: Dict[str, dict] = {}
    used: Dict[str, List[tuple]] = {}
    before: List[Tuple[dict, str]] = []                 # 書き終えたセクションと、その楽譜
    started = time.time()
    for section in p["sections"]:
        name = "\n".join(ln["text"] for ln in section["lines"]) + f"/{section['per']}"
        if name in written:
            continue
        opening = f"% {TAG.get(section['kind'], 'verse')}\nV: Vocal\n"
        # 同じ種類でも和音の流れが違うセクションは見せない。見せると、その旋律をなぞって今の和音とぶつかる
        context = "".join(text for s, text in before if s["kind"] != section["kind"] or s["chords"] == section["chords"])
        prompt = lm.prompt(CAPTION, p["lyrics"], fields, head + context + opening)
        drafts = F.compose(lm, prompt, skeleton(section, p["key"]), n=n, seed=seed, temperature=TEMPERATURE, verbose=False)
        elsewhere = [h for kind, heads in used.items() if kind != section["kind"] for h in heads]
        rated = []
        for d in drafts:
            if not d.finished:
                continue
            notes = F.read_voice(head + opening + d.text, "Vocal")
            value, detail = rate(notes, section, p["family"], p["tempo"], elsewhere)
            rated.append({"score": round(value + 0.4 * max(-2.0, d.kept) + 0.25 * d.logp, 3), "kept": round(d.kept, 3),
                          "logp": round(d.logp, 3), "detail": detail, "notes": notes, "abc": d.text})
        rated.sort(key=lambda r: -r["score"])
        print(f"[{time.time() - started:6.0f}s] {section['label']}: {len(rated)}/{len(drafts)} drafts, "
              + ", ".join(str(r["score"]) for r in rated), flush=True)
        if not rated:
            print("  書けた候補がありません", flush=True)
            continue
        print("  " + rated[0]["abc"].split("V: Ins")[0].strip().replace("\n", " ") + f"\n  {rated[0]['detail']}", flush=True)
        written[name] = {"label": section["label"], "drafts": rated}
        used.setdefault(section["kind"], []).extend(heads_of(rated[0]["notes"], section))
        before.append((section, opening + rated[0]["abc"]))
        write_json(folder(task) / "drafts.json", {"seed": seed, "head": head, "written": written})
    print(f"done in {time.time() - started:.0f}s")


# ── 3. 歌わせる ───────────────────────────────────────────────────────────
def build_score(p: dict, drafts: dict, choice: Optional[Dict[str, int]] = None) -> dict:
    sections = []
    for k, section in enumerate(p["sections"], 1):
        name = "\n".join(ln["text"] for ln in section["lines"]) + f"/{section['per']}"
        if name not in drafts["written"]:
            continue
        rated = drafts["written"][name]["drafts"]
        notes = rated[min((choice or {}).get(section["label"], 0), len(rated) - 1)]["notes"]
        out = []
        for g, ns in zip(section["groups"], split_groups(notes, section)):
            line = section["lines"][g["line"]]
            ends = line["ends"][g["from"]:g["to"] - 1] + [True]
            for (start, units, pitch), (m, held) in zip(ns, assign(ns, g["to"] - g["from"], ends)[0]):
                mora = line["morae"][g["from"] + m]
                out.append({"start": section["times"][start], "end": section["times"][start + units],
                            "pitch": pitch - WRITTEN_ABOVE + section["transpose"], "kana": "ー" if held else mora["kana"],
                            "phonemes": [mora["phonemes"][-1]] if held else mora["phonemes"],
                            "mora": len(out), "line": k * 100 + g["line"], "word_end": bool(ends[m])})
        sections.append({"section": k, "label": section["label"], "start": section["start"], "end": section["end"],
                         "notes": out})
    return {"duration": p["duration"], "tempo_beat_gap": 60 / p["tempo"], "sections": sections}


def sing(task: str, level_db: float) -> None:
    import soundfile as sf
    import resing
    from routers.svs import svs_service
    p, drafts = read(folder(task) / "plan.json"), read(folder(task) / "drafts.json")
    out = HERE / "work" / f"fs_{task}" / "ds_compose"                                       # Flash が歌った版と並べ、同じ道具で測る
    out.mkdir(parents=True, exist_ok=True)
    score = build_score(p, drafts)
    write_json(out / "score.json", score)
    voice, t0 = svs_service.voice, time.time()
    phrases = resing.phrases_of(score)
    print(sum(len(q) for q in phrases), "notes in", len(phrases), "phrases", flush=True)
    vocal = voice.render_song(phrases, score["duration"], expressiveness=svs_service_expressiveness())
    mixed = resing.mix_over(vocal, voice.sample_rate, p["instrumental"], level_db)
    sf.write(str(out / "voice.wav"), vocal, voice.sample_rate, subtype="PCM_24")             # 音作りの前 (voice_swap.py が使う)
    sf.write(str(out / "vocal.wav"), mixed["vocal"].T, resing.MIX_SR, subtype="PCM_24")
    sf.write(str(out / "mix.wav"), mixed["mix"].T, resing.MIX_SR, subtype="PCM_24")
    print(f"sung in {time.time() - t0:.0f}s  gain {mixed['vocal_gain_db']} dB  words {mixed['word_band_db']} dB")


def svs_service_expressiveness() -> float:
    from diffsinger_engine import DEFAULT_EXPRESSIVENESS
    return DEFAULT_EXPRESSIVENESS


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("plan", "write", "sing"))
    ap.add_argument("task")
    ap.add_argument("-n", type=int, default=6)
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--level", type=float, default=3.0)
    ap.add_argument("--gpu", action="store_true", help="write を GPU で動かす (利用予約を取る)")
    a = ap.parse_args()
    if a.action == "plan":
        plan(a.task)
    elif a.action == "write":
        if a.gpu:
            os.environ["FLASH_LM_GPU"] = "1"
            from flash_song import Lease
            with Lease():
                compose_all(a.task, a.n, a.threads, a.seed, gpu=True)
        else:
            compose_all(a.task, a.n, a.threads, a.seed)
    else:
        sing(a.task, a.level)
