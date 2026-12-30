"""練習曲 (tunes.py) に伴奏を付けて、音にする。返すのは 24 kHz のモノラルと、拍の時刻。

どの楽器がどの大きさで鳴るか、どこがまぎらわしいかを毎回変える。歌付与で実際に起きた採譜のまちがいを、わざと入れてある:
  duck   キックのたびに、ほかの音が引っ込む (サイドチェイン)。のばした音が、弾き直したように聞こえる
  tick   旋律の下で、同じ高さの短い音を刻みつづける伴奏
  stack  旋律のシンセが、和音ごと同じリズムで鳴る。答えは、いちばん上の音
  arp    分散和音。旋律と同じ高さまで上がってくる
  layer  旋律を、1 オクターブ上か下でも重ねる
  figure 旋律の音を使った細かい刻み (固定の音と交互・分散和音・同じ音の連打)。**答えは、その奥の歌える線だけ**。
         はじめは入れていなくて、学習した AI が、本物の曲の刻みを 1 音ずつ旋律として書くようになった (2026-12-29)
  stab   旋律の下で、和音を短く刻む伴奏。いちばん上の音が、旋律の近くまで来る (曲 15 の A メロで、これを旋律として読んでいた)
  weave  旋律の楽器そのものが、旋律の音と固定の音を細かく交互に弾く。**答えは、のばした旋律の線だけ** (曲 16 で、固定の音まで旋律として書いた)
  loop   旋律と関係なく同じ形をくり返す伴奏。旋律より大きいこともある (曲 9 で、静かな旋律の代わりに、これを書いた)"""
from __future__ import annotations

import numpy as np

import synth
from sf2 import SR, Font
from tunes import NOTES, tones

LEADS = {"dance": (80, 81, 82, 83, 85, 86, 87, 0, 4, 5, 54, 62, 63, 50, 10, 11), "game": (40, 40, 48, 48, 49, 56, 56, 60, 61, 68, 71, 73, 73, 74, 75, 79, 46, 52, 64, 69, 72, 110, 45, 10, 11, 107),
         "rock": (29, 29, 30, 30, 81, 80, 62, 40, 56, 61, 18), "ballad": (0, 0, 0, 1, 4, 24, 25, 40, 48, 64, 66, 68, 71, 73, 75, 79, 10, 11, 22, 26, 53, 108), "piano": (0, 0, 0, 1, 2, 4, 5, 6)}
PADS = {"dance": (88, 89, 90, 91, 92, 94, 95, 50, 51), "game": (48, 49, 44, 52, 60, 61, 89), "rock": (29, 30, 48, 50, 18), "ballad": (48, 49, 89, 50, 52, 16), "piano": (0,)}
PLUCKS = {"dance": (80, 81, 4, 5, 10, 11, 45, 99, 88), "game": (45, 46, 46, 0, 11, 12, 8, 9, 107, 48), "rock": (27, 28, 30, 4, 81), "ballad": (0, 0, 24, 25, 26, 4, 46), "piano": (0,)}
BASSES = {"dance": (38, 39, 36), "game": (42, 43, 48, 32, 58), "rock": (33, 34, 36), "ballad": (32, 33, 35, 43), "piano": (0,)}
SPEEDS = {"dance": (85, 178), "game": (62, 190), "rock": (108, 200), "ballad": (58, 118), "piano": (58, 168)}
FULL = {"intro": .35, "verse": .6, "pre-chorus": .75, "chorus": 1, "interlude": .75, "bridge": .5, "outro": .45}
FONT = None                                                        # Font。make.py が 1 度だけ読む


class Track:
    """1 つの楽器。notes = [(秒, 高さ, 長さ秒, 強さ, 前の高さか None)]"""

    def __init__(self, sound, rng, drum: bool = False):
        self.sound, self.rng, self.drum, self.notes, self.kept = sound, rng, drum, [], {}

    def add(self, at: float, key: int, held: float, strength: int = 100, slide=None) -> None:
        self.notes.append((at, key, held, strength, slide))

    def _one(self, key: int, held: float, strength: int, slide):
        if not isinstance(self.sound, dict):
            return FONT.note(self.sound, key, round(held, 2), min(127, max(30, round(strength / 12) * 12)), self.drum)
        name = (key, round(held, 2), slide)
        made = self.kept.setdefault(name, [])
        if len(made) < 2:
            made.append(synth.play(self.sound, key, held, self.rng, slide))
            return made[-1] * (strength / 100)
        return made[int(self.rng.integers(2))] * (strength / 100)

    def render(self, count: int) -> np.ndarray:
        out = np.zeros(count, np.float32)
        for at, key, held, strength, slide in self.notes:
            a = int(at * SR)
            if 0 <= a < count:
                y = self._one(key, max(0.03, held), strength, slide)[:count - a]
                out[a:a + len(y)] += y
        return out


def level(y: np.ndarray) -> float:
    """鳴っている所の大きさ (二乗平均の平方根)"""
    n = len(y) // 2400
    block = np.sqrt((y[:n * 2400].reshape(n, 2400) ** 2).mean(1))
    top = block[block > block.max() * 0.05] if n and block.max() > 0 else np.array([0.0])
    return float(np.sqrt((top ** 2).mean()))


def voicing(name: str, low: int, high: int, most: int) -> list:
    root, inside, _ = tones(name)
    return [p for p in range(low, high + 1) if root >= 0 and (p - root) % 12 in inside][:most]


def pick(rng, style: str, kind: str, programs: dict):
    """その曲調で使う音色を 1 つ選ぶ。自作のシンセ (dict) か、サウンドフォントの楽器の番号"""
    own = {"dance": 0.8, "game": 0.08, "rock": 0.12, "ballad": 0.05, "piano": 0.0}[style]
    return synth.patch(rng, kind) if rng.random() < own else int(rng.choice(programs[style]))


def pump(rng, kicks: list, bpm: float, count: int) -> tuple[np.ndarray, float]:
    """キックのたびに引っ込んで戻る音量の動き。(動き, 深さ dB)"""
    duck, depth, back, bend = np.ones(count, np.float32), float(rng.uniform(4, 22)), float(rng.uniform(0.35, 0.95)) * 60 / bpm, float(rng.uniform(0.6, 2.5))
    dip = 10 ** (-depth / 20 * np.clip(1 - np.maximum(np.arange(int(back * SR)) / SR - rng.uniform(0, 0.04), 0) / back, 0, 1) ** bend)
    for at in kicks:
        k = int(at * SR)
        if 0 <= k < count:
            duck[k:k + len(dip)] = np.minimum(duck[k:k + len(dip)], dip[:count - k])
    return duck, depth


def figure(rng, tune: list, chord_at, spans: list) -> tuple[str, list]:
    """旋律のまわりで細かく刻む飾り。返すのは (種類, [(始まり, 長さ, 高さ)])"""
    kind, rate, up = str(rng.choice(("pedal", "broken", "gate", "wave"), p=(.35, .3, .15, .2))), int(rng.choice((1, 1, 2))), int(rng.choice((0, 12, -12), p=(.45, .4, .15)))
    turn, fixed, out, k, now = int(rng.integers(2)), None, [], 0, None
    ahead = iter(tune)
    coming = next(ahead, None)
    for a, b in spans:
        for u in range(a, b, rate):
            while coming and coming[0] <= u:
                now, coming = coming, next(ahead, None)
            if now is None or u - now[0] - now[1] > 8:
                continue
            root, inside, _ = tones(chord_at(u))
            below = [q for q in range(now[2] - 1, now[2] - 17, -1) if root >= 0 and (q - root) % 12 in inside][:3] or [now[2] - 5]
            if fixed is None or abs(fixed - now[2]) > 14:          # 固定の音は、しばらく動かない
                fixed = below[0] if rng.random() < 0.6 else now[2] + 5
            step = (k + turn) % {"pedal": 2, "broken": 4, "gate": 1, "wave": 6}[kind]
            p = {"pedal": (now[2], fixed), "broken": (now[2], *(below * 3)[:3]), "gate": (now[2],), "wave": (now[2], *(below * 3)[:3], *(below * 3)[1::-1])}[kind][step]
            out.append((u, rate, p + up))
            k += 1
    return kind, out


def weave(rng, tune: list, chord_at) -> tuple[str, list]:
    """旋律の音のあいだに、固定の音や和音の音を、同じ楽器で挟む。返すのは (種類, [(始まり, 長さ, 高さ, 強さの割合)])"""
    kind, rate, soft, out, lows = str(rng.choice(("pedal", "octave", "broken"), p=(.55, .15, .3))), int(rng.choice((1, 1, 2))), float(rng.uniform(0.5, 1.0)), [], {}
    for u, _, p in tune:
        lows[u // 64] = min(p, lows.get(u // 64, 127))
    fixed = {}
    for g, low in lows.items():                                    # 固定の音は 4 小節ごとに、旋律より下から選ぶ
        root, inside, _ = tones(chord_at(64 * g))
        fixed[g] = next((q for q in range(low - 1 - int(rng.integers(3)), low - 14, -1) if root >= 0 and (q - root) % 12 in inside), low - 5)
    for k, (u, d, p) in enumerate(tune):
        coming = tune[k + 1][0] if k + 1 < len(tune) else u + d
        root, inside, _ = tones(chord_at(u))
        below = [q for q in range(p - 1, p - 17, -1) if root >= 0 and (q - root) % 12 in inside][:2] or [p - 5]
        for n, v in enumerate(range(u, coming if coming - u - d <= 8 else u + d, rate)):
            other = {"pedal": fixed[u // 64], "octave": p - 12, "broken": below[n // 2 % len(below)]}[kind]
            if n % 2 == 0 and v < u + d:
                out.append((v, min(rate, u + d - v), p, 1.0))
            elif n % 2:
                out.append((v, rate, other, soft))
    return kind, out


def ostinato(rng, tune: list, chord_at, key: str, spans: list) -> list:
    """旋律と関係なく、同じ形を何度もくり返す伴奏 [(始まり, 長さ, 高さ)]"""
    rate, count, tonic = int(rng.choice((1, 2, 2, 2))), int(rng.choice((4, 4, 6, 8, 8, 16))), NOTES.index(key.split(":")[0])
    scale = {"major": ((0, 2, 4, 7, 9), (0, 4, 7), (0, 2, 7)), "minor": ((0, 3, 5, 7, 10), (0, 3, 7), (0, 5, 7))}[key.split(":")[1]][int(rng.choice(3, p=(.6, .25, .15)))]
    middle = int(np.median([p for *_, p in tune])) + int(rng.choice((-14, -12, -7, -3, 0, 5, 12), p=(.17, .2, .17, .12, .12, .1, .12))) if tune else 66
    ladder = [p for p in range(middle - 9, middle + 9) if (p - tonic) % 12 in scale]
    shape = [int(rng.integers(len(ladder)))]
    while len(shape) < count:
        shape.append(int(rng.choice([k for k in range(len(ladder)) if k != shape[-1] and abs(k - shape[-1]) < 5])))
    holes, follow, out = rng.random(count) < 0.12, rng.random() < 0.45, []
    for a, b in spans:
        for u in range(a - a % rate, b, rate):
            k = u // rate % count
            if not holes[k]:
                p, (root, inside, _) = ladder[shape[k]], tones(chord_at(u)) if follow else (-1, (), 0)
                out.append((u, rate, min((q for q in range(p - 3, p + 4) if (q - root) % 12 in inside), key=lambda q: abs(q - p), default=p) if root >= 0 else p))
    return out


STABS = ((0, 2, 4, 6, 7, 9, 11, 13, 14), (0, 3, 6, 8, 11, 14), (0, 3, 6, 9, 12, 14), (0, 3, 6, 10, 12), (2, 6, 10, 14), (0, 2, 5, 7, 8, 10, 13, 15), (0, 4, 7, 11, 14))


def stabs(rng, tune: list, chord_at, spans: list) -> list:
    """旋律の下で、和音を短く刻む伴奏 [(始まり, 長さ, 高さ)]"""
    steps, voices, out = STABS[int(rng.integers(len(STABS)))], int(rng.choice((2, 3, 4))), []
    top = int(np.median([p for *_, p in tune])) + int(rng.integers(-8, 5)) if tune else 72
    for a, b in spans:
        for u in (16 * bar + s for bar in range(a // 16, b // 16 + 1) for s in steps):
            root, inside, _ = tones(chord_at(u)) if a <= u < b else (-1, (), 0)
            if root >= 0:
                long = next((s - u % 16 for s in steps if s > u % 16), 16 + steps[0] - u % 16)
                out += [(u, min(long, 3), q) for q in range(top + 2, top - 24, -1) if (q - root) % 12 in inside][:voices]
    return out


class Lead:
    """主旋律を弾く楽器。サビとそれ以外で音色を替える・和音ごと弾く・1 オクターブ離して重ねる・音をすべらせる・こだまを付ける、を毎回変える。"""

    def __init__(self, rng, style: str, tune: list, when, loud_part, chord_at, late, flags: dict, calm: bool = False):
        self.rng, self.style, self.flags = rng, style, flags
        faces = [pick(rng, style, str(rng.choice(("lead", "pluck", "pad"), p=(.62, .22, .16))), LEADS) for _ in range(2)]      # pad = 立ち上がりの遅い、のばす音で弾く旋律
        faces = faces if style != "piano" and rng.random() < 0.6 else [faces[0]] * 2
        self.main, self.under, self.twin = [Track(f, rng) for f in faces], [Track(f, rng) for f in faces], Track(pick(rng, style, "lead", LEADS), rng)
        stack = rng.random() < {"dance": 0.42, "rock": 0.12, "game": 0.15, "ballad": 0.12, "piano": 0.4}[style]
        layer, glide, crisp = rng.random() < 0.3, style == "dance" and rng.random() < 0.25, float(rng.uniform(0.55, 1.0))
        self.apart = int(rng.choice((12, -12, 0), p=(.45, .3, .25)))
        woven = calm and rng.random() < {"dance": .3, "game": .25, "piano": .3}.get(style, .12)
        sides = ((True, True), (True, True), (True, False), (False, True))[int(rng.integers(4))]
        if woven:
            stack = glide = False
            flags["weave"], cloth = weave(rng, tune, chord_at)
            for u, d, p, soft in cloth:
                if sides[side := 0 if loud_part(u) else 1]:
                    self.main[side].add(when(u) + late(), p, (when(u + d) - when(u)) * crisp, int((104 if u % 4 == 0 else 92) * soft) + int(rng.integers(-6, 7)))
        for k, (u, d, p) in enumerate(tune):
            side = 0 if loud_part(u) else 1
            at, held = when(u) + late(), (when(u + d) - when(u)) * (crisp if d < 8 else max(crisp, 0.85))
            before = tune[k - 1][2] if glide and k and tune[k - 1][0] + tune[k - 1][1] >= u and tune[k - 1][2] != p else None
            strong = 104 if u % 4 == 0 else 92
            if not (woven and sides[side]):
                self.main[side].add(at, p, held, strong + int(rng.integers(-8, 9)), before)
            if stack and (side == 0 or style == "piano") and (style != "piano" or u % 4 == 0):
                root, inside, _ = tones(chord_at(u))
                for q in [q for q in range(p - 3, p - 17, -1) if root >= 0 and (q - root) % 12 in inside][:3]:
                    self.under[side].add(at, q, held, strong - 14, None if before is None else before + q - p)
            if layer and side == 0:
                self.twin.add(at, p + self.apart, held, strong)
        if glide:
            flags["glide"] = True

    def render(self, count: int, bpm: float) -> np.ndarray:
        rng, out = self.rng, np.zeros(count, np.float32)
        volume = lambda a, b: 10 ** (float(rng.uniform(a, b)) / 20)  # noqa: E731
        for t, u in zip(self.main, self.under):
            if t.notes:
                y = t.render(count)
                out += y / (level(y) + 1e-9)
                if u.notes:
                    extra = u.render(count)
                    out += extra / (level(extra) + 1e-9) * volume(-7, -1)
                    self.flags["stack"] = True
        if self.twin.notes:
            y = self.twin.render(count)
            out += y / (level(y) + 1e-9) * volume(-13, -5)
            self.flags["layer"] = self.apart
        if rng.random() < {"dance": 0.4, "piano": 0.0}.get(self.style, 0.15):      # 旋律だけに、拍に合わせたこだまを付ける。こだまは、弾いた音ではない
            gap, back, loud = int(float(rng.choice((2, 3, 3, 4, 6))) * 15 / bpm * SR), float(rng.uniform(0.2, 0.55)), 1.0
            dry, amount = out.copy(), volume(-13, -5)
            for k in range(1, 5):
                if gap * k < count:
                    out[gap * k:] += dry[:count - gap * k] * amount * loud
                    loud *= back
            self.flags["echo"] = True
        return sweep(out, rng) if self.style == "dance" and rng.random() < 0.3 else out      # 音色を、時間とともに明るくしたり暗くしたりする


def render(song: dict, rng, style: str = "") -> tuple[np.ndarray, dict]:
    style = style or str(rng.choice(("dance", "game", "rock", "ballad", "piano"), p=(.42, .22, .12, .16, .08)))
    low, high = SPEEDS[style]
    bpm = float(rng.uniform(118, 132) if style == "dance" and rng.random() < 0.55 else rng.uniform(low, high))
    bpm = round(bpm) if style in ("dance", "rock") else bpm
    bars = min(song["bars"], int(284 / (240 / bpm)))
    steady = style in ("dance", "rock") or rng.random() < 0.4
    curve = np.zeros(16 * bars + 1) if steady else rng.uniform(0.004, 0.025) * np.sin(np.linspace(0, rng.uniform(2, 9) * np.pi, 16 * bars + 1) + rng.uniform(0, 6))
    clock = float(rng.uniform(0.02, 1.2)) + np.concatenate([[0], np.cumsum(15 / bpm * (1 + curve[:-1]))])
    when = lambda u: float(np.interp(u, np.arange(len(clock)), clock))  # noqa: E731
    count, end = int((clock[-1] + 2.0) * SR), 16 * bars
    loose = 0.0 if style == "dance" else float(rng.uniform(0, 0.012))
    late = lambda: float(np.clip(rng.normal(0, loose), -0.02, 0.02)) if loose else 0.0  # noqa: E731
    sound = lambda kind, programs: pick(rng, style, kind, programs)  # noqa: E731
    chords = [c for c in song["chords"] if c[0] < end]
    spans = [(u, (chords[k + 1][0] if k + 1 < len(chords) else end), name) for k, (u, name) in enumerate(chords)]
    sections = [(a, (song["sections"][k + 1][0] if k + 1 < len(song["sections"]) else end), label, has) for k, (a, label, has) in enumerate(song["sections"]) if a < end]
    tune = [(u, min(d, end - u), p) for u, d, p in song["tune"] if u < end]
    where = lambda u: next(k for k in range(len(sections) - 1, -1, -1) if sections[k][0] <= u)  # noqa: E731
    chord_at = lambda u: next((name for a, b, name in reversed(spans) if a <= u), "N")  # noqa: E731
    flags = {}

    calm = song.get("calm", False)                                 # 歌える旋律の曲では、飾りや分散和音を、旋律と同じくらい大きくしてよい
    lead = Lead(rng, style, tune, when, lambda u: sections[where(u)][2] == "chorus", chord_at, late, flags, calm)

    # ---- 伴奏
    pad, comp, arp, tick, bass, slow = (Track(sound(k, g), rng) for k, g in (("pad", PADS), ("pluck", PLUCKS), ("pluck", PLUCKS), ("pluck", PLUCKS), ("bass", BASSES), ("pad", PADS)))
    drums, kicks = Track(0, rng, True), []
    use = {n: rng.random() < p for n, p in (("pad", .75), ("comp", .55), ("arp", .4), ("tick", .28), ("slow", .22))}
    if style == "piano":
        use = {"pad": rng.random() < 0.3, "comp": rng.random() < 0.6, "arp": rng.random() < 0.6, "tick": rng.random() < 0.15, "slow": False}
        if not (use["comp"] or use["arp"]):
            use["arp"] = True
    beat = str(rng.choice({"dance": ("four", "four", "four", "break"), "rock": ("rock", "rock", "fast"), "game": ("none", "march", "rock", "fast"), "ballad": ("soft", "soft", "none", "rock"), "piano": ("none",)}[style]))
    pattern = {n: [u for u in range(16) if rng.random() < w[u % 4]] or [0] for n, w in (("comp", (.75, .1, .6, .15)), ("bass", {"dance": (.5, .25, .8, .25), "rock": (.95, .1, .9, .1)}.get(style, (.8, .05, .35, .05))))}
    frill = Track(sound("pluck", PLUCKS), rng)
    if calm and "weave" not in flags and rng.random() < {"dance": .4, "game": .35}.get(style, .2):
        flags["figure"], extra = figure(rng, tune, chord_at, [(a, b) for a, b, label, has in sections if has and rng.random() < 0.75])
        for u, d, p in extra:
            frill.add(when(u) + late(), p, (when(u + d) - when(u)) * 0.85, 92 if u % 4 == 0 else 82)
    chop = Track(sound("pluck", PLUCKS), rng)
    if calm and rng.random() < {"dance": .4}.get(style, .2):
        flags["stab"] = True
        for u, d, p in stabs(rng, tune, chord_at, [(a, b) for a, b, label, has in sections if has and rng.random() < 0.75]):
            chop.add(when(u) + late(), p, (when(u + d) - when(u)) * 0.75, 90)
    loop = Track(sound("pluck", PLUCKS), rng)
    if calm and rng.random() < {"dance": .35, "game": .3}.get(style, .2):
        flags["loop"] = True
        for u, d, p in ostinato(rng, tune, chord_at, song["key"], [(a, b) for a, b, label, has in sections if has and rng.random() < 0.8]):
            loop.add(when(u) + late(), p, (when(u + d) - when(u)) * 0.9, 90 if u % 4 == 0 else 80)
    rate, shape = int(rng.choice((1, 2, 2))), rng.permutation(4)
    span_low = int(rng.integers(50, 66))
    for a, b, label, has in sections:
        full = FULL.get(label, 0.6) * float(rng.uniform(0.8, 1.15))
        on = {n: use[n] and rng.random() < 0.45 + 0.6 * full and (has or n not in ("arp", "tick")) for n in use}
        if style == "piano" and has and not (on["comp"] or on["arp"]):
            on["arp" if use["arp"] else "comp"] = True
        strike = [(a + rel, *next(((x, y, n) for x, y, n in reversed(spans) if x <= a + rel), (a, b, "N"))) for rel in range(b - a)]
        for u, x, y, name in strike:
            if tones(name)[0] < 0:
                continue
            step, new, beat_long = (u - a) % 16, u == max(x, a), when(u + 1) - when(u)
            if on["pad"] and (new or step == 0):
                for q in voicing(name, 50, 76, 4):
                    pad.add(when(u) + late(), q, when(min(y, b, u + 16)) - when(u) - 0.02, 80)
            if on["comp"] and step in pattern["comp"]:
                for q in voicing(name, span_low, span_low + 16, 3):
                    comp.add(when(u) + late(), q, beat_long * float(rng.choice((0.8, 1.6))), 86)
            if on["arp"] and (u - a) % rate == 0:
                ladder = voicing(name, span_low, span_low + 24, 6)
                arp.add(when(u) + late(), ladder[int(shape[((u - a) // rate) % 4]) % len(ladder)] if rng.random() < 0.95 else ladder[-1], beat_long * rate * 0.9, 84)
            if on["tick"] and (u - a) % rate == 0:
                tick.add(when(u) + late(), voicing(name, span_low + 4, span_low + 15, 2)[-1 if rng.random() < 0.1 else 0], beat_long * rate * 0.7, 84)
            if on["slow"] and (new and u % 8 == 0):
                slow.add(when(u) + late(), int(rng.choice(voicing(name, 55, 74, 5))), when(min(y, b)) - when(u) - 0.02, 84)
            low = 28 + (tones(name)[2] - 28) % 12
            if style == "piano":
                if step % 8 == 0:
                    bass.add(when(u) + late(), low + 12, beat_long * 7, 84)
            elif full > 0.42 and (step in pattern["bass"] if full > 0.55 else new or step == 0):
                bass.add(when(u) + late(), low + (12 if rng.random() < 0.08 else 0), beat_long * (1.7 if full > 0.55 else 8), 96)
        if beat != "none" and full > 0.5:
            for u in range(a, b):
                step, at = (u - a) % 16, when(u) + late()
                hit = {"four": (step % 4 == 0, step in (4, 12), step % 4 == 2), "break": (step in (0, 6, 10), step in (4, 12), step % 2 == 0), "rock": (step in (0, 8, 10), step in (4, 12), step % 2 == 0),
                       "fast": (step % 4 == 0, step % 4 == 2, step % 2 == 0), "march": (step in (0, 8), step in (4, 12, 14), False), "soft": (step in (0, 10), step in (4, 12), step % 2 == 0)}[beat]
                for ok, key, strong in zip(hit, (36, 38, 42), (110, 100, 70)):
                    if ok:
                        drums.add(at, key, 0.2, strong + int(rng.integers(-10, 11)))
                if hit[0]:
                    kicks.append(at)
        elif style == "dance" and rng.random() < 0.3:              # 太鼓の無い所でも、拍ごとに引っ込む曲がある
            kicks += [when(u) for u in range(a, b, 4)]

    # ---- 音にして、混ぜる
    duck, depth = np.ones(count, np.float32), 0.0
    if kicks and rng.random() < {"dance": 0.8, "rock": 0.06, "ballad": 0.06}.get(style, 0.02):
        duck, depth = pump(rng, kicks, bpm, count)
        flags["duck"] = round(depth, 1)
    together = rng.random() < 0.8                                  # 主旋律も引っ込むか
    volume = lambda a, b: 10 ** (float(rng.uniform(a, b)) / 20)  # noqa: E731
    out, lead_sum = np.zeros(count, np.float32), lead.render(count, bpm)
    out += lead_sum * (duck if together else 1) * (volume(-8, 0) if calm and rng.random() < 0.5 else 1)      # 旋律がいちばん大きいとはかぎらない
    flags["duck_lead"] = bool(depth and together)
    for name, t, (a, b) in (("pad", pad, (-15, -3)), ("comp", comp, (-13, -2)), ("arp", arp, (-14, 1) if calm else (-17, -5)), ("tick", tick, (-15, -4)), ("frill", frill, (-13, 2)), ("chop", chop, (-12, 2)), ("loop", loop, (-12, 4)), ("bass", bass, (-10, -1)), ("slow", slow, (-15, -7))):
        if t.notes:
            y = t.render(count)
            loud = volume(a, b)
            out += y / (level(y) + 1e-9) * loud * (1 if name == "frill" and rng.random() < 0.4 else duck)
            if name in ("arp", "tick"):
                flags[name] = round(20 * float(np.log10(loud)), 1)
    if drums.notes:
        if style == "dance" or rng.random() < 0.2:
            hits = {36: [synth.kick(rng)] * 2, 38: [synth.clap(rng) for _ in range(2)], 42: [synth.hat(rng) for _ in range(2)]}
            y = np.zeros(count, np.float32)
            for at, key, _, strong, _ in drums.notes:
                one, k = hits[key][int(rng.integers(2))], int(at * SR)
                if 0 <= k < count:
                    y[k:k + len(one)] += one[:count - k] * strong / 100
        else:
            drums.sound = int(rng.choice((0, 8, 16, 24, 25, 32)))
            y = drums.render(count)
        out += y / (level(y) + 1e-9) * volume(-9, 1)
    return finish(out, rng, style), {"style": style, "bpm": bpm, "bars": bars, "clock": clock.tolist(), "flags": flags, "tune": tune, "chords": chords, "sections": [(a, label) for a, _, label, _ in sections], "key": song["key"]}


def sweep(y: np.ndarray, rng) -> np.ndarray:
    """低い音だけの音と、元の音のあいだを、ゆっくり行き来する (フィルターを開け閉めする動き)"""
    from scipy.signal import firwin, oaconvolve
    dark = oaconvolve(y, firwin(255, float(rng.uniform(700, 2200)), fs=SR).astype(np.float32), mode="same")
    turn = 0.5 + 0.5 * np.sin(np.linspace(0, float(rng.uniform(1, 8)) * 2 * np.pi, len(y), dtype=np.float32) + float(rng.uniform(0, 6)))
    return y * turn + dark * (1 - turn)


def finish(y: np.ndarray, rng, style: str) -> np.ndarray:
    """残響・音の明るさの偏り・つぶし方を毎回変えて、仕上げる。"""
    from pedalboard import Compressor, Delay, HighShelfFilter, LowShelfFilter, Pedalboard, Reverb
    y = y / (level(y) + 1e-9) * 0.12
    chain = [LowShelfFilter(cutoff_frequency_hz=float(rng.uniform(120, 400)), gain_db=float(rng.uniform(-7, 5))), HighShelfFilter(cutoff_frequency_hz=float(rng.uniform(1800, 6000)), gain_db=float(rng.uniform(-10, 6)))]
    if rng.random() < 0.25:
        chain.append(Delay(delay_seconds=float(rng.uniform(0.12, 0.5)), feedback=float(rng.uniform(0.1, 0.45)), mix=float(rng.uniform(0.05, 0.22))))
    if rng.random() < 0.75:
        chain.append(Reverb(room_size=float(rng.uniform(0.1, 0.9 if style in ("game", "ballad") else 0.65)), damping=float(rng.uniform(0.2, 0.9)), wet_level=float(rng.uniform(0.03, 0.3)), dry_level=0.8, width=0.0))
    if rng.random() < 0.6:
        chain.append(Compressor(threshold_db=float(rng.uniform(-28, -14)), ratio=float(rng.uniform(2, 6)), attack_ms=float(rng.uniform(1, 20)), release_ms=float(rng.uniform(40, 250))))
    y = Pedalboard(chain)(y, SR)
    drive = float(rng.uniform(0.5, 3))
    y = np.tanh(y * drive) / np.tanh(drive)
    y = y + rng.standard_normal(len(y)).astype(np.float32) * 10 ** (float(rng.uniform(-80, -52)) / 20)
    return (y / (np.abs(y).max() + 1e-9) * float(rng.uniform(0.4, 0.98))).astype(np.float32)
