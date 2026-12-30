"""練習曲の旋律と和音を作る。拍の目盛り (16 分音符 = 1) の上に書くので、答えが正確に分かる。

  invent(rng)            節の形・くり返し・和音進行から、新しい曲を組み立てる
  mashup(rng, shelf)     手元の採譜を 4〜8 小節ずつに切り、同じ調にそろえて、つなぎ替える
  曲 = {"key": "F#:minor", "bars": 小節の数, "tune": [(始まり, 長さ, 高さ)], "chords": [(拍の頭, 名前)], "sections": [(始まり, 名前, 主旋律があるか)]}"""
from __future__ import annotations

import json
from pathlib import Path

KEEP_OUT = {"4531faafdf87d2ef", "59db4f64cb8eb7cb", "60eaf5ff274440ce", "97e1f2e2cb081739", "e2f9655674657156",      # 採譜を手で直した 5 曲 (直した版と比べる)
            "bd589b62bd95e4bc", "6565360a20bf5872", "3d503f2c8553a1f2", "d09b3f3e84ce72e4"}                          # 直さずに認められた 4 曲 (悪くならないかを見る)
NOTES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
SCALES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}
TONES = {"maj": (0, 4, 7), "min": (0, 3, 7), "dim": (0, 3, 6), "aug": (0, 4, 8), "maj7": (0, 4, 7, 11), "min7": (0, 3, 7, 10), "7": (0, 4, 7, 10), "hdim7": (0, 3, 6, 10), "dim7": (0, 3, 6, 9),
         "minmaj7": (0, 3, 7, 11), "sus2": (0, 2, 7), "sus4": (0, 5, 7), "sus4(b7)": (0, 5, 7, 10), "maj6": (0, 4, 7, 9), "min6": (0, 3, 7, 9)}
OVER = {"2": 2, "3": 4, "b3": 3, "5": 7, "7": 11, "b7": 10}
MOVES = {"minor": ("1m 6 3 7", "1m 4m 7 3", "1m 7 6 7", "1m 6 7 1m", "1m 5m 6 4m", "6 7 1m 1m", "1m 3 7 4m", "4m 6 1m 7", "1m 1m 6 7", "1m 4m 1m 5", "6 5 1m 1m", "1m 7 4m 6", "4m 7 3 6", "1m 2d 5 1m"),
         "major": ("1 5 6m 4", "6m 4 1 5", "1 4 5 1", "4 5 3m 6m", "1 6m 4 5", "4 1 5 6m", "1 3m 4 5", "1 4 1 5", "2m 5 1 6m", "4 5 6m 1", "1 5 4 4", "6m 5 4 5")}
ROOTS = {"major": {"1": 0, "2": 2, "3": 4, "4": 5, "5": 7, "6": 9}, "minor": {"1": 0, "2": 2, "3": 3, "4": 5, "5": 7, "6": 8, "7": 10}}
FORMS = ("intro verse chorus interlude verse chorus outro", "intro verse pre-chorus chorus interlude chorus outro", "intro chorus verse chorus bridge chorus", "verse chorus verse chorus interlude chorus outro",
         "intro verse verse chorus bridge chorus outro", "chorus interlude verse chorus outro", "intro verse pre-chorus chorus interlude verse pre-chorus chorus bridge chorus outro",
         "intro verse chorus interlude verse chorus interlude bridge chorus chorus outro", "intro chorus interlude verse pre-chorus chorus interlude chorus outro", "verse verse chorus interlude verse chorus bridge chorus chorus")


def tones(name: str) -> tuple[int, tuple, int]:
    """和音の名前 → (根音 0〜11, 根音からの半音, いちばん低い音 0〜11)。和音が無い所は (-1, (), -1)"""
    if name in ("N", "X", ""):
        return -1, (), -1
    root, _, quality = name.partition(":")
    quality, _, low = quality.partition("/")
    at = NOTES.index(root)
    return at, TONES[quality], (at + OVER.get(low, 0)) % 12


def moved(name: str, by: int) -> str:
    root, colon, rest = name.partition(":")
    return name if root not in NOTES else NOTES[(NOTES.index(root) + by) % 12] + colon + rest


def rhythm(rng, bars: int, calm: bool = False) -> list:
    """bars 小節ぶんの (始まり, 長さ)。混み具合と、裏拍の多さを毎回変える。calm = 歌になる割り方だけ (速い分散和音のような割り方を使わない)"""
    kind = rng.choice(("mixed", "long", "eighths", "dotted", "fast"), p=(.55, .3, .05, .1, 0) if calm else (.42, .23, .15, .11, .09))
    if kind == "dotted":
        shape = [int(v) for v in rng.permutation([3, 3, 2])] * (2 * bars) if rng.random() < 0.6 else [3, 3, 3, 3, 4] * bars
        starts, at = [], 0
        for v in shape:
            starts.append(at)
            at += v
    else:
        dense = {"mixed": rng.uniform(0.5, 1), "long": 0.18, "eighths": 1.0, "fast": 1.0}[kind]
        weight = {"long": (1, 0, .1, 0), "eighths": (1, 0, .95, .03), "fast": (1, .6, .9, .6)}.get(kind, (0.95, rng.uniform(0.02, 0.25), rng.uniform(0.35, 0.8), rng.uniform(0.02, 0.3)))
        starts = [u for u in range(16 * bars) if rng.random() < weight[u % 4] * (1 if u % 16 == 0 else dense)]
    starts = [u for u in starts if u < 16 * bars] or [0]
    legato = rng.random()
    out = []
    for a, b in zip(starts, starts[1:] + [16 * bars]):
        long = b - a
        if long > 2 and rng.random() > 0.35 + 0.65 * legato:
            long = max(1, long - int(rng.integers(1, max(2, long // 2 + 1))))
        out.append((a, min(long, 32)))
    return out


def walk(rng) -> list:
    """曲の区間の並び。1〜2 つの並びをつないで、100〜280 秒くらいの曲にする (本物の曲と同じくらいの長さの答えを書く練習が要る)"""
    one = str(rng.choice(FORMS)).split()
    if len(one) < 9 and rng.random() < 0.6:
        one = one[:-1] + [p for p in str(rng.choice(FORMS)).split() if p != "intro"]
    return one


def invent(rng, calm: bool = False) -> dict:
    mode, tonic = str(rng.choice(("minor", "major"), p=(.62, .38))), int(rng.integers(12))
    scale = [tonic + s for s in SCALES[mode]]
    middle = float(rng.uniform(61, 82))
    ideas, tune, chords, sections, at = {}, [], [], [], 0
    for label in walk(rng):
        if label not in ideas or rng.random() < 0.15:
            ideas[label] = _idea(rng, scale, mode, tonic, middle + {"chorus": 2, "bridge": 1}.get(label, 0) + rng.uniform(-3, 3), calm=calm)
        notes, names, long = ideas[label]
        quiet = label in ("intro", "interlude", "outro") and rng.random() < 0.45
        for _ in range(1 if label in ("intro", "outro", "pre-chorus") or rng.random() < 0.4 else 2):
            sections.append((at, label, not quiet))
            chords += [(at + u, name) for u, name in names]
            if not quiet:
                tune += [(at + u, d, p) for u, d, p in notes]
            at += long
    return tidy({"key": f"{NOTES[tonic]}:{mode}", "bars": at // 16, "tune": tune, "chords": chords, "sections": sections})


def _idea(rng, scale: list, mode: str, tonic: int, middle: float, given: list | None = None, long: int = 0, calm: bool = False) -> tuple:
    """8 小節 (か 4 小節) の節と和音。1〜2 小節の形を、和音に合わせてずらしながらくり返し、最後をのばす。"""
    bars, unit = long or int(rng.choice((4, 8), p=(.35, .65))), int(rng.choice((1, 2)))
    unit = 1 if bars % 2 else unit
    moves = str(rng.choice(MOVES[mode])).split()
    rich, names = rng.random() < 0.25, []
    for bar in range(bars):
        for half, move in enumerate((moves[bar % 4],) if rng.random() < 0.85 else (moves[bar % 4], moves[(bar + 1) % 4])):
            quality = "min" if move.endswith("m") else "dim" if move.endswith("d") else "maj"
            if rich and quality != "dim":
                quality = {"min": "min7", "maj": "7" if move == "5" else "maj7"}[quality]
            names.append((16 * bar + 8 * half, f"{NOTES[(tonic + ROOTS[mode][move[0]]) % 12]}:{quality}"))
    names = given or names
    under = lambda u: [name for at, name in names if at <= u][-1]  # noqa: E731
    shapes = [rhythm(rng, unit, calm or given is not None) for _ in range(2)]
    order = (0, 0, 1, 0) if rng.random() < 0.5 else (0, 1, 0, 1)
    steps = [[int(rng.choice((0, 1, -1, 2, -2, 3, -3, 4, -4), p=(.2, .22, .24, .1, .1, .04, .04, .03, .03))) for _ in shape] for shape in shapes]
    ladder = [p for p in range(40, 100) if (p - scale[0]) % 12 in {(s - scale[0]) % 12 for s in scale}]
    here, notes = min(range(len(ladder)), key=lambda k: abs(ladder[k] - middle)), []
    for part in range(bars // unit):
        which = order[part % 4]
        for (u, long), step in zip(shapes[which], steps[which]):
            at = 16 * unit * part + u
            here = min(max(here + step, 0), len(ladder) - 1)
            if ladder[here] > middle + 9 or ladder[here] < middle - 9:
                here -= 3 if ladder[here] > middle else -3
            if u % 8 == 0 or long >= 4:                            # 強い拍とのばす音は、和音の音に寄せる
                root, inside, _ = tones(under(at))
                here = min(range(len(ladder)), key=lambda k: (abs(k - here) if (ladder[k] - root) % 12 in inside else 99))
            notes.append((at, long, ladder[here]))
    last = 16 * bars - int(rng.choice((8, 12, 16)))
    notes = [n for n in notes if n[0] < last]
    root, inside, _ = tones(under(last))
    here = min(range(len(ladder)), key=lambda k: (abs(k - here) if (ladder[k] - root) % 12 in inside else 99))
    return notes + [(last, int(rng.choice((4, 6, 8))), ladder[here])], names, 16 * bars


def over(rng, key: str, chords: list, bars: int) -> list:
    """決まった和音 [(拍の目盛り, 名前)] に合う旋律を、8 小節ずつ作る。"""
    mode, tonic = key.split(":")[1], NOTES.index(key.split(":")[0])
    scale, middle, tune = [tonic + s for s in SCALES[mode]], float(rng.uniform(66, 78)), []
    for bar in range(0, bars, 8):
        long, a = min(8, bars - bar), 16 * bar
        names = [(max(0, u - a), n) for u, n in chords if a <= u < a + 16 * long]
        if not names or names[0][0]:
            names.insert(0, (0, next((n for u, n in reversed(chords) if u <= a), "N")))
        tune += [(a + u, d, p) for u, d, p in _idea(rng, scale, mode, tonic, middle, names, long)[0]]
    return tune


def vary(rng, notes: list, calm: bool = False) -> list:
    """音の割り方を変える: 続く音を 1 つの長い音にまとめる / 長い音を同じ高さの連打に割る (どちらも、答えはそのとおりに書く)"""
    kind = rng.random()
    if kind < 0.25:                                                # まとめる
        out, group = [], int(rng.choice((4, 8, 16)))
        for u, d, p in notes:
            if out and out[-1][0] // group == u // group and out[-1][0] + out[-1][1] >= u - 1:
                out[-1] = (out[-1][0], u + d - out[-1][0], out[-1][2])
            else:
                out.append((u, d, p))
        return out
    if kind < 0.45:                                                # 連打に割る
        cut, out = int(rng.choice((2, 4) if calm else (1, 2, 2, 4))), []
        for u, d, p in notes:
            out += [(u + k, min(cut, d - k), p) for k in range(0, d, cut)] if d >= 2 * cut else [(u, d, p)]
        return out
    return notes


def tidy(song: dict) -> dict:
    """1 度に鳴る旋律は 1 音だけにし、曲の外へ出る音を落とす。"""
    end, out = 16 * song["bars"], []
    for u, d, p in sorted(song["tune"]):
        if out and out[-1][0] == u:
            continue
        if out and out[-1][0] + out[-1][1] > u:
            out[-1] = (out[-1][0], u - out[-1][0], out[-1][2])
        if u < end and 40 <= p <= 100:
            out.append((u, min(d, end - u), p))
    return {**song, "tune": out}


def read_shelf(folder: Path) -> dict | None:
    """棚の採譜 1 曲 → 拍の目盛りの上の {"key", "bars": [小節の頭の目盛り], "tune", "chords"}。4 拍子の所だけ使う。"""
    found = folder / "sheetsage" / "events.json"
    if not found.exists():
        return None
    events = json.loads(found.read_text(encoding="utf-8"))
    events = events["events"] if isinstance(events, dict) else events
    at = lambda e: int(e.get("global_subbeat", e["subbeat"]))  # noqa: E731
    heads = [at(e) for e in events if (e["values"].get("rhythm") or {}).get("eighth_position") == 0]
    bars = [a for a, b in zip(heads, heads[1:]) if b - a == 16]
    keys = [e["values"]["key"] for e in events if "key" in e["values"]]
    tune = [(at(e), int(n["duration_steps"]), int(n["pitch"])) for e in events for n in e["values"].get("melody") or []]
    chords = [(at(e), e["values"]["chord"]) for e in events if "chord" in e["values"]]
    return {"key": keys[0], "bars": bars, "tune": tune, "chords": chords} if keys and len(bars) > 12 and tune else None


def mashup(rng, shelf: list, calm: bool = False) -> dict:
    """手元の採譜から、同じ調 (長調か短調か) の曲だけを選び、4〜8 小節ずつを、同じ主音にそろえてつなぐ。"""
    base = shelf[int(rng.integers(len(shelf)))]
    mode, tonic = base["key"].split(":")[1], int(rng.integers(12))
    family = [s for s in shelf if s["key"].split(":")[1] == mode]
    ideas, tune, chords, sections, at = {}, [], [], [], 0
    for label in walk(rng):
        if label not in ideas:
            for _ in range(20):
                song = family[int(rng.integers(len(family)))]
                long, k = int(rng.choice((4, 8))), int(rng.integers(max(1, len(song["bars"]) - 8)))
                span = song["bars"][k:k + long]
                if len(span) < long or span[-1] - span[0] != 16 * (long - 1):
                    continue
                a, b, by = span[0], span[0] + 16 * long, (tonic - NOTES.index(song["key"].split(":")[0]) + 5) % 12 - 5
                notes = [(u - a, min(d, b - u), p + by) for u, d, p in song["tune"] if a <= u < b]
                if 2 * long <= len(notes) <= (8 if calm else 99) * long:      # calm = 1 小節に 8 音までの、歌える所だけ
                    names = [(max(u, a) - a, moved(name, by)) for u, name in song["chords"] if a <= u < b]
                    if not names or names[0][0] > 0:
                        before = [name for u, name in song["chords"] if u <= a]
                        names.insert(0, (0, moved(before[-1], by) if before else "N"))
                    ideas[label] = (vary(rng, notes, calm), names, 16 * long)
                    break
            else:
                ideas[label] = _idea(rng, [tonic + s for s in SCALES[mode]], mode, tonic, 72, calm=calm)
        notes, names, long = ideas[label]
        quiet = label in ("intro", "interlude", "outro") and rng.random() < 0.35
        for _ in range(1 if label in ("intro", "outro") or rng.random() < 0.4 else 2):
            sections.append((at, label, not quiet))
            chords += [(at + u, name) for u, name in names]
            tune += [] if quiet else [(at + u, d, p) for u, d, p in notes]
            at += long
    return tidy({"key": f"{NOTES[tonic]}:{mode}", "bars": at // 16, "tune": tune, "chords": chords, "sections": sections})
