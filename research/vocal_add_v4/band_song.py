"""元の伴奏の旋律・和音・構成・テンポを楽譜 (ABC) にして、ACE Music v1 Flash に、新しい編成で演奏させる。GPU、4 分の曲を 3 本で 6 分ほど。

    server/venv     band_song.py <曲> --score lead_flow --band rock --write      楽譜と歌詞を書く (CPU、5〜30 秒)
    acemusic/.venv  band_song.py <曲> --score lead_flow --band rock [--more]     書いた楽譜を演奏させる

  --band  編成の名前 (BANDS)。後ろに 2〜9 を付けると、同じ編成の別の演奏 (rock2)
  --more  良い演奏が 1 本も無かったときの、作り足し (band_pick.py が使う)

作らせるのは、歌と伴奏が一緒になった曲。歌の声はあとで抜いて、伴奏だけを使う (band_pick.py)。歌ごと作らせると、伴奏が歌に場所を譲り、サビで盛り上がる。
  - 元から残るのは、旋律・和音・テンポ・調・曲の構成 (前奏・間奏・サビの位置と長さ)
  - 歌の場面では、主旋律は歌だけが受け持つ (V: Vocal)。楽器は同じ旋律を弾かないので、歌とぶつからない
  - 前奏・間奏・後奏では、元の主旋律を楽器 (V: Ins) に弾かせる
同じ楽譜でも 1 本ごとの差が大きいので、いつも 3 本作って、band_pick.py が選ぶ。
出力: ../vocal_add_v3/work/fs_<曲>/band_<楽譜>_<編成>/{sheet.json (楽譜と歌詞), takes.json (できた演奏の一覧)} と、band_<楽譜>_<編成>_<種>/{score.abc, layout.json, music.wav}
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "vocal_add_v3"
V3 = OLD / "work"
UP = 12                                          # Flash の歌の声部は、実際に歌われる高さより 1 オクターブ上に書く (楽器の声部は鳴る高さのまま)
AT_ONCE = 3                                      # 1 度に作る演奏の数
LONG = 8                                         # これより短い間奏は、つなぎ (小節)
BAR = 4                                          # 1 小節の拍の数
DIFFER = 0.05                                    # 小節の頭が、採譜と地図で、これより多くの小節で違ったら、どちらが正しいかを確かめる
OWN, KEEP = "_own", -6                           # 編成の名前の後ろに _own を付けると、元の演奏も、新しい伴奏よりこれだけ小さく重ねる (dB)

POWER = "a powerful, passionate young female lead vocalist singing in Japanese, clear, bright and upfront, tense and controlled in the verses, belting the choruses with wide vibrato"
DEEP = ("an accomplished professional female vocalist in her thirties singing in Japanese with a rich, warm, silky and expressive tone, deep emotion, superb breath control, "
        "long legato phrases and slow natural vibrato")


class Band(NamedTuple):
    name: str                                    # 画面に出す名前と、向いている曲
    about: str
    caption: str                                 # モデルへの注文。演奏者や曲の名前は書かない
    brief: str                                   # 短い間奏の注文。ソロを頼むと、次の歌い出しに食い込む
    tags: Dict[str, List[str]]                   # 区間の見出しに添える注文。同じ種類の区間は、出てくる順に使う


HEROIC = {"intro": ["Full Band and Orchestra, Lead Guitar Theme, Driving Drums"], "verse": ["Tense Female Lead, Palm-Muted Guitars, Driving Drums", "Strong Female Lead, Full Band, String Ostinato"],
          "pre": ["Female Lead Rising, Staccato Strings, Snare Build"], "chorus": ["Powerful Belted Female Vocal, Full Band and Orchestra, Stacked Harmonies"],
          "bridge": ["Soft Female Vocal, Piano and Strings, Half-Time"], "interlude": ["Lead Guitar Theme, Full Band", "Guitar Solo, Orchestra Hits"], "outro": ["Female Lead Fading, Strings and Piano"]}
BANDS: Dict[str, Band] = {
    "rock": Band("シンフォニックロック", "激しいドラムとギターに、オーケストラ。戦いの曲や、速くて勇ましい曲に",
                 "An epic symphonic rock anthem like a fantasy anime opening: fast driving drums with double kick, galloping bass, heavy distorted rhythm guitars, a soaring lead guitar, "
                 f"full orchestra with staccato strings and brass stabs. Lead vocal: {POWER}. Stacked female harmonies lift the choruses. "
                 "Heroic, urgent, dramatic, building to a huge final chorus. Polished, punchy, wide modern studio mix.", "Full Band Riff, Driving Drums", HEROIC),
    "drive": Band("疾走フュージョン", "歯切れのよいドラム、走るベース、シンセのブラスとピアノ。明るくて速い曲に",
                  "A fast, exhilarating J-rock anthem with jazz-fusion colours, like the opening theme of a motor-race broadcast: tight punchy live drums with crisp sixteenth-note hi-hats, "
                  "a running slapped electric bass, crunchy rhythm guitars, bright synth brass hits, sparkling virtuosic piano and a soaring lead guitar. "
                  f"Lead vocal: {POWER}. Stacked female harmonies lift the choruses. "
                  "Speedy, bright, confident, triumphant, building to a huge final chorus. Polished, punchy, wide modern studio mix with crisp cymbals.", "Full Band Riff, Fast Drums",
                  {"intro": ["Full Band, Synth Brass Hits, Lead Guitar Theme, Fast Drums"], "verse": ["Energetic Female Lead, Running Bass, Tight Drums, Muted Guitars", "Strong Female Lead, Full Band, Piano Runs"],
                   "pre": ["Female Lead Rising, Synth Brass Stabs, Snare Build"], "chorus": ["Powerful Belted Female Vocal, Full Band, Bright Synth Brass, Stacked Harmonies"],
                   "bridge": ["Soft Female Vocal, Electric Piano and Bass, Half-Time"], "interlude": ["Lead Guitar Theme, Full Band, Synth Brass", "Virtuosic Piano Solo, Full Band"],
                   "outro": ["Strong Female Lead, Full Band, Final Synth Brass Hits"]}),
    "band": Band("バンドとストリングス", "ピアノ・ギター・ドラムに弦。じっくり聴かせる J-pop に",
                 "An emotional, soaring fantasy J-pop rock ballad like an anime ending: sparkling piano, bright acoustic and crunchy electric guitars, sweeping strings, melodic bass and a big live drum kit "
                 f"with open hi-hats and crash cymbals. Lead vocal: {DEEP}. Stacked harmonies in the choruses. "
                 "Bittersweet, noble, uplifting, building to a huge final chorus. Bright, punchy, polished, wide modern studio mix.", "Guitar Theme, Light Drums",
                 {"intro": ["Piano Arpeggios, Strings, Lead Guitar Theme"], "verse": ["Intimate Female Lead, Piano, Acoustic Guitar, Light Drums", "Warm Female Lead, Full Band, Strings"],
                  "pre": ["Female Lead Rising, Strings Swell, Snare Build"], "chorus": ["Soaring Emotional Female Vocal, Crunchy Guitars, Full Drums with Crash Cymbals, Strings, Stacked Harmonies"],
                  "bridge": ["Soft Female Vocal, Piano and Strings"], "interlude": ["Lead Guitar Theme, Full Band, Strings", "Guitar Solo, Full Band"], "outro": ["Tender Female Lead, Piano and Strings, Slowly Fading"]}),
    "orch": Band("オーケストラ", "弦と金管と合唱が主役。壮大な曲に",
                 "A cinematic orchestral battle song: racing string ostinatos, bold brass, timpani and taiko, choir swells, with a tight rock rhythm section of drums, bass and electric guitar. "
                 f"Lead vocal: {POWER}. Stacked harmonies in the choruses. Heroic, desperate, majestic. Wide, dynamic, polished film-score mix.", "Orchestra Hits, Driving Drums", HEROIC),
    "mystic": Band("幻想的", "ハープや民族楽器、柔らかいシンセ。静かで神秘的な曲に（音はすこし暗め）",
                   "A mystical, sweeping J-pop ballad with ethnic and orchestral colours: harp-like plucked arpeggios, marimba and sitar ostinato, warm strings, airy synth pads, fretless bass, "
                   f"hand percussion growing into full drums. Lead vocal: {DEEP}. Gentle stacked harmonies in the choruses. "
                   "Dreamy, nostalgic, noble, slowly rising to an emotional climax. Bright, detailed, sparkling, wide modern studio mix with crisp cymbals and airy highs.", "Plucked Theme, Light Percussion",
                   {"intro": ["Harp-Like Arpeggios, Airy Pads, Theme on Plucked Strings"], "verse": ["Soft Intimate Female Lead, Plucked Arpeggios, Pads", "Warm Female Lead, Hand Percussion, Strings"],
                    "pre": ["Female Lead Rising, Strings Swell"], "chorus": ["Soaring Emotional Female Vocal, Full Drums, Strings, Stacked Harmonies"],
                    "bridge": ["Hushed Female Vocal, Harp and Pads"], "interlude": ["Theme on Strings and Flute, Full Rhythm Section", "Theme on Sitar and Harp"], "outro": ["Tender Female Lead, Harp and Strings, Slowly Fading"]}),
}
TITLE = {"verse": "Verse", "pre": "Pre-Chorus", "chorus": "Chorus", "bridge": "Bridge", "interlude": "Interlude", "intro": "Intro", "outro": "Outro"}
LABEL = {"pre": "pre-chorus"}


def split_band(band: str) -> Optional[Tuple[str, int]]:
    """rock2 → ("rock", 2)。番号が無ければ 1。後ろの _own は、演奏の選び方には関わらない。そういう編成が無ければ None。"""
    found = re.fullmatch(rf"([a-z]+)([2-9])?({OWN})?", band)
    return (found[1], int(found[2] or 1)) if found and found[1] in BANDS else None


def title_of(band: str) -> str:
    """画面やファイルに出す名前。"""
    style, turn = split_band(band)
    return BANDS[style].name + (f"（別の演奏 {turn}）" if turn > 1 else "") + (" + 元の演奏" if band.endswith(OWN) else "")


def home(score: str, band: str) -> str:
    """選んだ伴奏を置くフォルダの名前。score は、歌の楽譜の名前 (lead_flow)。歌詞の置き方 (楽譜) ごとに、別の演奏になる。"""
    return f"band_{score.removeprefix('lead_')}_{band.removesuffix(OWN)}"


def seeds_of(band: str, more: bool = False) -> List[int]:
    turn = split_band(band)[1]
    first = AT_ONCE * (turn - 1) + (101 if more else 1)
    return list(range(first, first + AT_ONCE))


def takes_of(score: str, band: str, more: bool = False) -> List[str]:
    return [f"{home(score, split_band(band)[0])}_{seed}" for seed in seeds_of(band, more)]


def ready_paths() -> None:
    for folder in (HERE.parents[1] / "server", HERE, OLD):
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def triad(name: str) -> str:
    """採譜の和音 (F#:min7/b3 など) を、Flash の楽譜の書き方 (F#m) にする。"""
    if name in ("N", "X", ""):
        return ""
    root, _, kind = name.partition(":")
    return root.partition("/")[0] + ("m" if kind.startswith(("min", "dim", "hdim")) else "")


SHARP_KEYS = {"C", "G", "D", "A", "E", "B", "F#", "C#", "Am", "Em", "Bm", "F#m", "C#m", "G#m", "D#m", "A#m"}
SPELL = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}


def spelled(chord: str, sharp: bool) -> str:
    """和音の根音を、調に合わせてシャープかフラットにそろえる。"""
    minor = chord.endswith("m")
    root = chord[:-1] if minor else chord
    table = SPELL if sharp else {v: k for k, v in SPELL.items()}
    return table.get(root, root) + ("m" if minor else "")


def key_of(sheet: Path, plan: dict) -> tuple:
    """曲でいちばん長く続く調 (採譜)。読めていなければ plan の調。"""
    spans = Counter()
    for row in (sheet / "key.lab").read_text(encoding="utf-8").splitlines():
        a, b, name = row.split("\t")
        spans[name] += float(b) - float(a)
    if not spans:
        return plan["key"], plan["key_name"]
    root, _, mode = spans.most_common(1)[0][0].partition(":")
    minor = mode.startswith("min")
    return root + ("m" if minor else ""), f"{root.replace('b', '♭')} {'minor' if minor else 'major'}"


def evened(beats: np.ndarray) -> np.ndarray:
    """読み取った拍の細かい揺れ (±10 ms、曲の頭や終わりでは 60 ms 外れることもある) をならす。テンポが一定の曲なら 1 本の直線、揺れる曲なら前後 8 秒の直線。"""
    from band_join import smooth
    n = np.arange(len(beats), dtype=float)
    keep = np.ones(len(n))
    for _ in range(20):
        line = np.polyval(np.polyfit(n, beats, 1, w=np.sqrt(keep)), n)
        keep = 1 / (1 + ((beats - line) / 0.02) ** 2)
    if np.mean(np.abs(beats - line) < 0.02) > 0.8:
        return line
    even = n * float(np.median(np.diff(beats)))
    return smooth(even, beats, even, reach=8.0)


def told_bars(lab: Path, song, tempo: float):
    """採譜が読んだ拍と小節の頭 (beat.lab) で作り直した、曲の地図。小節は 4 拍、tempo は歌の速さ (BPM)。小節の長さが歌と合わなければ None。

    曲の途中にはさまる半端な拍 (1 拍だけの小節など) は、前の小節の余りとして飛ばす。新しい伴奏は、ずっと 4 拍子で弾く。
    """
    from dataclasses import replace
    from lead_placement import EARLY
    rows = [row.split() for row in lab.read_text(encoding="utf-8").splitlines() if row.strip()]
    beats, heads = np.array([float(r[0]) for r in rows]) + EARLY, [k for k, r in enumerate(rows) if r[1] == "1"] + [len(rows)]
    if len(heads) < 5:
        return None
    usual = Counter(np.diff(heads)).most_common(1)[0][0]                                   # 1 小節の拍の数。速い曲は、半分の速さの 2 拍子と読むことがある
    size = usual * float(np.median(np.diff(beats))) * tempo / 60 / BAR                     # 採譜の 1 小節が、歌の何小節か
    if round(size) not in (1, 2) or abs(size / round(size) - 1) > 0.1 or BAR * round(size) % usual:
        return None
    fine = BAR * round(size) // int(usual)                                                 # 採譜の 1 拍が、歌の何拍か
    beats = evened(beats)
    beats = np.append(beats, 2 * beats[-1] - beats[-2])
    every = np.interp(np.arange(fine * (len(beats) - 1) + 1) / fine, np.arange(len(beats)), beats)
    halves = np.interp(np.arange(2 * len(song.beats) - 1) / 2, np.arange(len(song.beats)), song.beats)
    off = every - halves[np.abs(every[:, None] - halves[None]).argmin(1)]                  # 打鍵の時刻は、地図の拍のほうが正確。いつもの差を引いて合わせる
    off = off[np.abs(off) < 0.06]
    lines = [fine * k + BAR * part for k, end in zip(heads, heads[1:]) if end - k >= usual for part in range(round(size))]
    return replace(song, tempo=tempo, beats=every - (np.median(off) if len(off) > len(every) / 3 else 0.0), heads=np.array([*lines, lines[-1] + BAR]), swung=song.swung and fine == 1)


@lru_cache(maxsize=1)
def tones(audio: str) -> tuple:
    """(和音のクロマ, 低音のクロマ)。"""
    import librosa
    from song_map import HOP, SR
    y, _ = librosa.load(audio, sr=SR, mono=True)
    return tuple(np.nan_to_num(librosa.feature.chroma_cqt(y=v, sr=SR, hop_length=HOP, **more)) for v, more in ((librosa.effects.harmonic(y), {}), (y, {"fmin": librosa.note_to_hz("C1"), "n_octaves": 3})))


def firm(heads: np.ndarray, audio: str, span: float) -> float:
    """小節の頭らしさ。heads (秒) の前後 span 秒で、和音と低音がどれだけ変わるか。"""
    from song_map import HOP, SR
    unit = lambda v: (v - v.mean()) / (np.linalg.norm(v - v.mean()) + 1e-9)                # noqa: E731
    found = []
    for t in heads:
        a, b, c = (int(max(0, x) * SR / HOP) for x in (t - span, t, t + span))
        found += [sum(1 - float(unit(m[:, a:b].mean(1)) @ unit(m[:, b:c].mean(1))) for m in tones(audio))] if b - a > 2 and c <= tones(audio)[0].shape[1] else []
    return float(np.mean(found))


def bars_of(task: str, plan: dict) -> tuple:
    """(曲のはじめから終わりまでを 1 つの区間とみた計画, 歌う区間の和音 {小節: [前半, 後半]}, 歌う区間の [(はじめの小節, 終わりの小節)])。
    計画は follow_lead.Grid と flash_lead.on_grid に渡す。

    plan.json の小節の時刻は、歌のある区間のものしか無い。前奏や間奏をそこから延長すると、楽器の旋律がずれた拍で書かれる。
    曲の地図 (song_map) は全部の小節を持っていて、歌を作ったあとで拍の読み取りが良くなっていれば、それも効く。小節の番号は plan.json と同じ。

    地図は、小節の頭を、和音と打鍵だけから決める。速い曲では 1 拍ずれ (曲 5・8)、途中で 1 拍余る曲では、そこから先がずれる (曲 9)。
    歌うだけなら、元の旋律をなぞるので差し支えないが、新しい伴奏では、ドラムが旋律の裏で鳴る。採譜の小節と違うときは、和音の変わり目に合うほうを使う。
    """
    from dataclasses import replace
    from lead_melody import LAB
    from lead_placement import lead_in
    from map_check import cached_map
    heard = HERE / "work" / task / "_lead" / "sheetsage" / LAB
    song = cached_map(plan["instrumental"], V3 / f"map_{task}.pkl", lead=lead_in(heard) if heard.exists() else None)
    song = replace(song, beats=evened(song.beats))
    fine = 2 if plan["tempo"] > 1.5 * song.tempo else 1                                    # 倍の速さで歌う曲は、地図の 1 小節が 2 小節 (compose_song.finer)
    count = fine * (len(song.heads) - 1)
    when = (lambda u: song.unit(u // 16, u % 16)) if fine == 1 else (lambda u: song.time(u / 32))
    chords, spans = {}, [(s["bar"], s["bar"] + s["bars"]) for s in plan["sections"]]
    for first, end in spans:
        for b in range(first, min(end, count)):
            pair = song.bars[b // fine].chords
            chords[b] = list(pair) if fine == 1 else [pair[b % 2]] * 2
    lab = heard.with_name("beat.lab")
    told = told_bars(lab, song, plan["tempo"]) if lab.exists() else None
    if told is not None:
        ours, theirs, beat = np.array([when(16 * b) for b in range(count)]), told.beats[told.heads], 60 / plan["tempo"]
        differ = float(np.mean(np.abs(theirs[:-1, None] - ours[None]).min(1) > beat / 4))
        if differ > DIFFER:
            sure = [firm(x, plan["instrumental"], 1.9 * beat) for x in (theirs[:-1], ours)]
            print(f"小節の頭が、採譜と地図で違います ({differ:.0%} の小節)。頭らしさは、採譜 {sure[0]:.2f}、地図 {sure[1]:.2f}。{'採譜' if sure[0] > sure[1] else '地図'}のほうを使います")
            if sure[0] > sure[1]:
                chords, spans, count, when = {}, [], len(told.heads) - 1, lambda u: told.unit(u // 16, u % 16)      # 和音も、採譜の読んだもの (heard_chords) を使う
                for s in plan["sections"]:
                    first, end = (int(np.abs(theirs - s[x]).argmin()) for x in ("start", "end"))
                    first = max(first, spans[-1][1] if spans else 0)
                    spans.append((first, max(end, first + 1)))
    return {"tempo": plan["tempo"], "sections": [{"bar": 0, "times": [round(float(when(u)), 4) for u in range(16 * count + 1)]}]}, chords, spans


def off_grid(score: dict, grid, late: float) -> float:
    """歌の音の頭が、16 分の格子よりどれだけ遅いか (秒)。late = 採譜のときに測った見込み。そこからのずれを、輪にして平均する。"""
    starts = [n["start"] - late for s in score["sections"] for n in s["notes"]]
    turn = np.exp(2j * np.pi * np.array([(t - grid.when(grid.index(t))) / grid.unit for t in starts])).mean()
    return late + float(np.angle(turn) / (2 * np.pi) * grid.unit)


def heard_chords(sheet: Path, grid, zero: int) -> dict:
    """{小節: [前半の和音, 後半の和音]}。16 分ごとに鳴っている和音の多数決。"""
    votes: dict = {}
    for row in (sheet / "chord.lab").read_text(encoding="utf-8").splitlines():
        a, b, name = row.split("\t")
        name = triad(name)
        if name:
            for u in range(grid.index(float(a) + 0.02), grid.index(float(b) + 0.02)):
                votes.setdefault((zero + u) // 8, Counter())[name] += 1
    halves = {k: c.most_common(1)[0][0] for k, c in votes.items()}
    return {b: [halves.get(2 * b) or halves.get(2 * b + 1), halves.get(2 * b + 1) or halves.get(2 * b)] for b in sorted({k // 2 for k in halves})}


def plain_bars(notes: list, bars: list, signature: dict, flats: bool) -> list:
    """楽器の声部。和音の名前は書かない。"""
    from flash_song import pieces, pitch_text
    out = []
    for b in bars:
        text, at, marks = "", b * 16, {}
        while at < b * 16 + 16:
            hit = next((n for n in notes if n[0] <= at < n[1]), None)
            until = min([hit[1] if hit else 10 ** 9, b * 16 + 16] + ([] if hit else [n[0] for n in notes if n[0] > at][:1]))
            parts = pieces(until - at)
            for k, x in enumerate(parts):
                size = str(x) if x > 1 else ""
                text += ("z" + size) if hit is None else pitch_text(hit[2], signature, marks, flats) + size + ("-" if k < len(parts) - 1 or until < hit[1] else "")
            at = until
        out.append("Z" if set(text) <= set("z0123456789") else text)
    return out


def whole(task: str, name: str, style: str) -> dict:
    """曲を通した ABC と歌詞。小節は 1 つも詰めない。name = 歌の楽譜、style = 編成 (BANDS)。"""
    from flash_lead import on_grid
    from flash_lm import key_signature, read_voice
    from flash_song import HEAD, bars_text, moved
    from follow_lead import Grid, spread
    from lead_melody import lead_notes
    plan, score, song = read(V3 / f"cs_{task}" / "plan.json"), read(V3 / f"fs_{task}" / name / "score.json"), read(HERE / "work" / task / "_lead" / "song.json")
    given, plan_bars, spans = bars_of(task, plan)
    sheet, grid, zero = HERE / "work" / task / "_lead" / "sheetsage", Grid(given), 0
    late = off_grid(score, grid, song["late"])
    sung = on_grid(score, given, late)
    lead = [(zero + u, zero + v, p) for u, v, p in spread(lead_notes(sheet / "melody_full.lab"), grid) if v > u]
    key, key_name = key_of(sheet, plan)
    tempo, signature, sharp = round(given["tempo"]), key_signature(key), key in SHARP_KEYS
    chords = {**heard_chords(sheet, grid, zero), **plan_bars} or {0: [key, key]}
    lo = max(0, lead[0][0] // 16)
    hi = (max(lead[-1][1], sung[-1]["end"]) - 1) // 16 + 1                                # 終わりに 1 小節、余韻
    bars = list(range(lo, hi + 1))
    known = sorted(chords)
    fill = lambda b: [spelled(c, sharp) for c in chords.get(b) or chords[min(known, key=lambda x: abs(x - b))]]          # noqa: E731
    voiced = [[lo * 16, lo * 16]]                                                          # 歌っている所。1 小節より短い休みは、つなぐ
    for n in sung:
        if n["at"] - voiced[-1][1] < 16 and len(voiced) > 1:
            voiced[-1][1] = n["end"]
        else:
            voiced.append([n["at"], n["end"]])
    voiced.append([(hi + 1) * 16] * 2)
    played = [(u, min(v, after), p) for (_, before), (after, _) in zip(voiced, voiced[1:]) for u, v, p in lead if before <= u < after]      # ほかの所では、元の主旋律を楽器が弾く。弱起の歌い出しの、すぐ前まで
    notes = [(n["at"] - lo * 16, n["end"] - n["at"], n["pitch"] + UP) for n in sung if lo * 16 <= n["at"] < (hi + 1) * 16]
    texts, ins = bars_text(notes, [fill(b) for b in bars], key, not sharp, signature), plain_bars(played, bars, signature, not sharp)
    # 区間の並び (歌の無い所は intro・interlude・outro)
    marks = []
    for k, (s, (head, end)) in enumerate(zip(plan["sections"], spans)):
        inside = Counter((n["section"], n["at"] // 16) for n in sung)
        start = min([b for i, b in inside if i == k] + [head])                                      # 弱起で前の小節から歌い始めることがある
        if inside[k - 1, start] > inside[k, start]:                                                 # その小節に、前の区間の行の終わりのほうが多く残っていれば、次の小節から
            start += 1
        if head > hi or end <= lo:
            continue
        before = marks[-1][2] if marks else lo
        if start - before >= 2:
            marks.append(("intro" if not marks else "interlude", before, start, None))
        elif marks:
            marks[-1] = (*marks[-1][:2], start, marks[-1][3])
        marks.append((s["kind"], max(start, lo) if marks or start - lo >= 2 else lo, end, k))
    if hi + 1 - marks[-1][2] >= 2 and marks[-1][0] != "outro":
        marks.append(("outro", marks[-1][2], hi + 1, None))
    marks[-1] = (*marks[-1][:2], hi + 1, marks[-1][3])
    body, lyrics, count = "", [], Counter()
    for kind, a, z, k in marks:
        body += f"% {LABEL.get(kind, kind)}\n"
        for at in range(a - lo, z - lo, 4):
            part = range(at, min(at + 4, z - lo))
            voice, other = [texts[i] for i in part], [ins[i] for i in part]
            silent = all(x == "Z" for x in other)
            body += "V: Vocal\n" + "|".join(voice) + "|\nV: Ins\n" + ("Z" + (str(len(part)) if len(part) > 1 else "") if silent else "|".join(other)) + "|\n"
        wish = BANDS[style].tags[kind]
        if kind == "interlude" and z - a < LONG:                                          # 短いつなぎにソロを頼むと、次の歌に食い込む
            wish = [BANDS[style].brief]
        head = TITLE[kind] + (f" {count[kind] + 1}" if kind == "verse" else "")
        if kind == "chorus" and k == max(i for i, s in enumerate(plan["sections"]) if s["kind"] == "chorus") and count[kind]:
            head = "Final Chorus"
        head = f"[{head} - {wish[min(count[kind], len(wish) - 1)]}]"
        count[kind] += 1
        lyrics.append(head + ("\n" + "\n".join(ln["text"] for ln in plan["sections"][k]["lines"]) if k is not None else ""))
    text = HEAD % (tempo, key) + body
    back = read_voice(text, "Vocal", key)
    if back != notes:
        raise SystemExit(f"楽譜の書き出しが合いません: {[x for x in zip(back, notes) if x[0] != x[1]][:3]}")
    return {"task": task, "from": name, "late": round(late, 4), "times": given["sections"][0]["times"][lo * 16:(hi + 1) * 16 + 1], "tempo": tempo, "key": key, "key_name": key_name, "bars": len(bars), "first_bar": lo, "seconds": len(bars) * 240.0 / tempo,
            "score": text, "lyrics": "\n\n".join(lyrics), "shown": bars, "sections": [(k, a - lo, z - lo) for k, a, z, _ in marks],
            "notes": [{**n, "score": n["at"] - lo * 16} for n in sung if lo * 16 <= n["at"] < (hi + 1) * 16]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--score", default="lead_flow", help="歌の楽譜 (follow_lead.py の --name)")
    ap.add_argument("--band", required=True, help="、".join(f"{k} = {b.name}" for k, b in BANDS.items()) + "。後ろに 2〜9 で、別の演奏")
    ap.add_argument("--more", action="store_true")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    if not split_band(a.band):
        raise SystemExit(f"そういう編成はありません: {a.band} ({'・'.join(BANDS)})")
    ready_paths()
    into = V3 / f"fs_{a.task}" / home(a.score, a.band)
    style, names, sheet = split_band(a.band)[0], takes_of(a.score, a.band, a.more), into / "sheet.json"
    if a.write:
        plan = whole(a.task, a.score, style)
        into.mkdir(parents=True, exist_ok=True)
        sheet.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        print(plan["score"], plan["lyrics"], f"{plan['bars']} 小節、{plan['seconds']:.0f} 秒", sep="\n", flush=True)
        return
    import flash_song
    plan = read(sheet)
    flash_song.STYLES[style] = BANDS[style].caption
    flash_song.layout = lambda *_: plan                                                   # 楽譜は、ここで書いたものを使う
    prefix = f"{home(a.score, style)[:-len(style)]}"
    for name in names:                                                                    # 前に作りかけたものが残っていると、できたかどうかを見分けられない
        (V3 / f"fs_{a.task}" / name / "music.wav").unlink(missing_ok=True)
    flash_song.generate(argparse.Namespace(task=a.task, styles=[style], seeds=seeds_of(a.band, a.more), sections=[], each=False, gap=0, lead=0, name=prefix, dry=False))
    made = [name for name in names if (V3 / f"fs_{a.task}" / name / "music.wav").exists()]
    if not made:
        raise SystemExit("新しい伴奏が、1 本もできませんでした。もう一度始めてください")
    known = into / "takes.json"
    before = read(known)["names"] if a.more and known.exists() else []
    known.write_text(json.dumps({"names": [*before, *made]}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
