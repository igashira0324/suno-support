"""楽譜を OpenUtau (VOCALOID にあたる OSS) のピアノロールで開いて 1 音ずつ直し、直した楽譜で歌い直せるようにする。CPU だけ、数秒。

    server/venv utau_link.py <曲> open  [--rule flow]      いまの楽譜と伴奏を書き出して、OpenUtau で開く (前に直したファイルがあれば、それを開く)
    server/venv utau_link.py <曲> state [--rule flow]      OpenUtau で直した音の数と、歌えない所
    server/venv utau_link.py <曲> use   [--rule flow]      直した楽譜を使うと決める。make_song.py <曲> で、楽譜から先だけが作り直される
    server/venv utau_link.py <曲> reset [--rule flow]      はじめの楽譜に戻す (直したファイルは、日付をつけて残す)
    server/venv utau_link.py <曲> apply [--rule flow]      (make_song.py が使う) 書いたばかりの score.json を、直した楽譜に置き替える

直せるのは、音の高さ・長さ・始まりと、1 文字を何音に分けて歌うか (のばす音は「+」)。言葉は、漢字の歌詞と合わなくなるので変えられない (アプリの「歌詞を直して作る」で直す)。
OpenUtau で鳴るのは下書きの声 (コシラズ) で、しくみの歌い直し・選んだ歌声・コーラスは、歌い直したあとに付く。コーラスの譜面も、直した主旋律から書き直される。

置き場所
  outputs/song_vocal/<曲名>_<番号>_openutau/<曲名>_<番号>_<rule>.ustx、伴奏.wav      利用者が開くもの
  work/<曲>/_utau/<rule>.json                                                         書き出したときの、はじめの楽譜 (直した所を知るため)
  work/<曲>/_utau/<rule>_edit.json                                                    使うと決めた、直した楽譜。make_song.py の「楽譜を書く」工程が見る
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from bisect import bisect_right
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = HERE.parent / "vocal_add_v3" / "work"
OPENUTAU = ROOT / "diffsinger" / "OpenUtau" / "OpenUtau.exe"
SINGER = "koshirazu_v1.0"                                                                  # OpenUtau の Singers フォルダの名前
LEAD, BACKING = "主役の歌", "伴奏.wav"
QUARTER = 480                                                                              # OpenUtau の、4 分音符のティック
HELD = "+"                                                                                 # OpenUtau で、前の文字をのばす音
HELD_TOO = ("+", "+~", "+*", "ー", "-", "—")                                             # 打ち間違えても、のばす音とみなす
SAME = 0.03                                                                                # 拍のずれがこれより小さい曲 (秒) は、1 つのテンポで書く
LOW, HIGH, SHORT = 45, 86, 0.05                                                            # 歌える高さ (A2〜D6) と、いちばん短い音 (秒)
GRID = QUARTER // 4                                                                        # 16 分音符。OpenUtau は、引っぱった音をこの目盛り (広げて見ているときは、その半分・4 分の 1) に吸い付ける


class Row(NamedTuple):
    """ピアノロールの 1 音。時刻はティック。"""
    at: int
    length: int
    tone: int
    lyric: str


class Broken(Exception):
    """直した楽譜では歌えない。文章は、そのまま画面に出す。"""


def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{seconds % 60:04.1f}"


# ── 時刻 ─────────────────────────────────────────────────────────────────

class Beat:
    """曲の秒 ⇔ OpenUtau のティック。tempos = [(ティック, BPM), …]、at = 曲の 0 秒 (伴奏の頭) を置いたティック。"""

    def __init__(self, tempos: List[Tuple[int, float]], at: int):
        self.tempos, self.at = sorted(tempos), at
        self.ticks, self.unit = [t for t, _ in self.tempos], [60 / bpm / QUARTER for _, bpm in self.tempos]
        self.times = [0.0]
        for a, b, u in zip(self.ticks, self.ticks[1:], self.unit):
            self.times.append(self.times[-1] + (b - a) * u)
        self.zero = 0.0
        self.zero = self.second(at)

    def second(self, tick: float) -> float:
        k = max(0, bisect_right(self.ticks, tick) - 1)
        return self.times[k] + (tick - self.ticks[k]) * self.unit[k] - self.zero

    def tick(self, second: float) -> int:
        t = second + self.zero
        k = max(0, bisect_right(self.times, t) - 1)
        return round(self.ticks[k] + (t - self.times[k]) / self.unit[k])


def beat_of(plan: dict) -> Beat:
    """小節線が曲の小節に、拍が曲の拍に合うように、テンポと伴奏の位置を決める。"""
    from follow_lead import Grid
    grid = Grid(plan)
    bar = 16 * grid.unit
    before = max(0, int(-(-grid.when(0) // bar)))                                         # 最初の区間より前の小節の数。曲の 0 秒より前から始める
    last = int(max(grid.at)) // 16 + 1
    when = lambda u: float(np.interp(u, grid.at, grid.seconds)) if u <= grid.at[-1] else grid.when(u)  # noqa: E731    歌わない間奏は、前後の区間のあいだを等分する
    lines = [grid.when(0) + k * bar for k in range(-before, 0)] + [when(16 * k) for k in range(last + 1)]
    if max(abs(t - (lines[0] + k * bar)) for k, t in enumerate(lines)) <= SAME:
        tempos = [(0, float(plan["tempo"]))]
    else:                                                                                  # 途中でテンポの変わる曲は、小節ごとに書く
        tempos = []
        for k, (a, b) in enumerate(zip(lines, lines[1:])):
            bpm = round(240 / (b - a), 4)
            if not tempos or abs(bpm - tempos[-1][1]) > 0.01:
                tempos.append((k * 4 * QUARTER, bpm))
    whole = Beat(tempos, 0)
    return Beat(tempos, whole.tick(-lines[0]))


def on_grid(beat: Beat, sections: List[dict]) -> Beat:
    """なるべく多くの音の頭が、OpenUtau の目盛りにちょうど乗るように、伴奏ごと少しだけ (32 分音符 1 つ分まで) ずらす。
    OpenUtau は、引っぱった音の頭を、手前の目盛りに吸い付ける。乗っていないと、高さだけを直したつもりの音が、0.05 秒ほど早くなって前の音と重なる (2026-12-29、マウスで引っぱって分かった)。"""
    just = Counter(r.at % GRID for r in rows_from(sections, beat))
    if not just:
        return beat
    much = max(range(GRID), key=lambda x: (sum(just[(x + k) % GRID] for k in range(3)), just[x]))      # 目盛りの 0〜2 ティックあとまでなら、吸い付いても動かないのと同じ
    return Beat(beat.tempos, beat.at + (-much if much <= GRID // 2 and beat.at >= much else GRID - much))


# ── 書き出し ─────────────────────────────────────────────────────────────

def notes_of(sections: List[dict]) -> List[dict]:
    return [n for s in sections for n in s["notes"]]


def rows_from(sections: List[dict], beat: Beat) -> List[Row]:
    out = []
    for n in notes_of(sections):
        a, b = beat.tick(n["start"]), beat.tick(n["end"])
        out.append(Row(a, max(1, b - a), n["pitch"], HELD if n["kana"] == "ー" else n["kana"]))
    return out


def project_of(title: str, sections: List[dict], beat: Beat, seconds: float) -> dict:
    """OpenUtau のプロジェクト (.ustx 0.7)。区間ごとに 1 つのパートにして、曲のどこかが分かるようにする。"""
    track = lambda name, volume, **more: {**more, "track_name": name, "track_color": "Blue", "mute": False, "solo": False, "volume": volume, "pan": 0, "track_expressions": [], "voice_color_names": [""]}  # noqa: E731
    parts, end = [], 0
    for sec in sections:
        rows = rows_from([sec], beat)
        if not rows:
            continue
        begin = next(x for x in (rows[0].at // (4 * QUARTER) * 4 * QUARTER, rows[0].at // GRID * GRID, end) if x >= end)      # 小節の頭から。前の区間の終わりと重なるなら、最初の音の手前の目盛りから
        end = rows[-1].at + rows[-1].length
        parts.append({"duration": end - begin + 4 * QUARTER, "name": sec["label"], "comment": "", "track_no": 0, "position": begin, "notes": [
            {"position": r.at - begin, "duration": r.length, "tone": r.tone, "lyric": r.lyric,
             "pitch": {"data": [{"x": -40, "y": 0, "shape": "io"}, {"x": 40, "y": 0, "shape": "io"}], "snap_first": True},
             "vibrato": {"length": 0, "period": 175, "depth": 25, "in": 10, "out": 10, "shift": 0, "drift": 0, "vol_link": 0}, "phoneme_expressions": [], "phoneme_overrides": []} for r in rows], "curves": []})
    for a, b in zip(parts, parts[1:]):
        a["duration"] = min(a["duration"], b["position"] - a["position"])
    return {"name": title, "comment": "アプリ「インストに歌を付ける」の楽譜。直したら Ctrl+S で保存して、アプリの画面に戻ってください。言葉は、ここでは変えないでください", "output_dir": "Vocal", "cache_dir": "UCache",
            "ustx_version": "0.7", "resolution": QUARTER, "bpm": beat.tempos[0][1], "beat_per_bar": 4, "beat_unit": 4, "key": 0,
            "time_signatures": [{"bar_position": 0, "beat_per_bar": 4, "beat_unit": 4}], "tempos": [{"position": t, "bpm": bpm} for t, bpm in beat.tempos],
            "tracks": [track(LEAD, 0, singer=SINGER, phonemizer="OpenUtau.Core.DiffSinger.DiffSingerPhonemizer", renderer_settings={"renderer": "DIFFSINGER"}),
                       track("伴奏", -6, phonemizer="OpenUtau.Core.DefaultPhonemizer", renderer_settings={})],
            "voice_parts": parts,
            "wave_parts": [{"name": BACKING, "comment": "", "track_no": 1, "position": beat.at, "relative_path": BACKING, "file_duration_ms": round(seconds * 1000, 3), "skip_ms": 0, "trim_ms": 0}]}


# ── 読み戻し ─────────────────────────────────────────────────────────────

def load(path: Path) -> dict:
    import yaml
    try:
        got = yaml.load(path.read_text(encoding="utf-8-sig"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except (yaml.YAMLError, UnicodeDecodeError) as problem:
        raise Broken(f"OpenUtau のファイルを読めません: {path.name}") from problem
    if not isinstance(got, dict) or not got.get("voice_parts"):
        raise Broken(f"OpenUtau のファイルに、歌の音がありません: {path.name}")
    return got


def said(lyric: str) -> str:
    """ピアノロールの文字を、楽譜の文字に。カタカナはひらがなに、「か[k a]」のような発音の指定は外す。"""
    text = re.sub(r"\[.*?\]", "", str(lyric)).strip()
    if text in HELD_TOO:
        return HELD
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def read_project(project: dict, base: dict) -> List[Row]:
    """主役の音。伴奏の位置やテンポが動いていたら、曲とずれるので Broken。"""
    try:
        return rows_of(project, base)
    except (KeyError, TypeError, ValueError, AttributeError) as problem:                   # OpenUtau が新しくなって、書き方が変わったときなど
        raise Broken("OpenUtau のファイルの書き方が、思っていたものと違うので読めません") from problem


def rows_of(project: dict, base: dict) -> List[Row]:
    tempos = [(int(t["position"]), float(t["bpm"])) for t in project.get("tempos") or []]
    if len(tempos) != len(base["tempos"]) or any(x != y or abs(p - q) > 0.01 for (x, p), (y, q) in zip(tempos, base["tempos"])):
        raise Broken("テンポが変わっています。歌と伴奏がずれるので、元のテンポに戻して保存してください")
    wave = next((w for w in project.get("wave_parts") or [] if str(w.get("relative_path", "")).replace("\\", "/").endswith(BACKING)), None)      # 消してあっても、かまわない
    if wave and (int(wave["position"]) != base["at"] or float(wave.get("skip_ms") or 0) > 1):
        raise Broken("伴奏の位置が動いています。歌と伴奏がずれるので、元の位置に戻して保存してください")
    tracks = [t.get("track_name") for t in project.get("tracks", [])]
    lead = tracks.index(LEAD) if LEAD in tracks else 0
    return unsnapped(sorted(Row(int(p["position"]) + int(n["position"]), int(n["duration"]), int(n["tone"]), said(n["lyric"]))
                            for p in project["voice_parts"] if p.get("track_no", 0) == lead for n in p.get("notes") or []), [Row(*r) for r in base["rows"]])


def unsnapped(rows: List[Row], base: List[Row]) -> List[Row]:
    """上下に引っぱっただけの音の頭が、手前の目盛りに吸い付いていたら、元の時刻に戻す (on_grid で目盛りに乗せられなかった音のため)。
    長さが元のままで、吸い付いた先にちょうどあるものだけ。高さが変わっていなければ、わざと 32 分音符 1 つ早めたのかもしれないので、それより小さい動きだけを戻す。"""
    known, still_there = set(base), set(rows)
    moved = [b for b in base if b not in still_there]
    snapped = lambda b, r: (b.length, b.lyric) == (r.length, r.lyric) and any(r.at == b.at // unit * unit for unit in [GRID, GRID // 2, GRID // 4, GRID // 8][b.tone == r.tone:])  # noqa: E731
    return sorted(r if r in known else r._replace(at=next((b.at for b in moved if snapped(b, r)), r.at)) for r in rows)


def changed(rows: List[Row], base: List[Row]) -> int:
    """直した音の数。"""
    a, b = Counter(rows), Counter(base)
    return max(sum((a - b).values()), sum((b - a).values()))


def edited(rows: List[Row], base: dict) -> List[dict]:
    """直した音を、はじめの楽譜の区間・行・言葉に当てはめる。歌えない所があれば Broken。"""
    first, known, beat = notes_of(base["sections"]), [Row(*r) for r in base["rows"]], Beat([tuple(t) for t in base["tempos"]], base["at"])
    edge = {t: s for r, n in zip(known, first) for t, s in ((r.at, n["start"]), (r.at + r.length, n["end"]))}      # 触っていない所は、はじめの秒のまま (ティックに丸めない)
    second = lambda tick: edge.get(tick, round(beat.second(tick), 4))  # noqa: E731
    where = {id(n): s["section"] for s in base["sections"] for n in s["notes"]}
    before = [k for k, n in enumerate(first) if n["kana"] != "ー"]                          # 文字のある音 (のばす音は、その後ろに続く)
    groups: List[List[Row]] = []
    trouble: List[str] = []
    for r in rows:
        if r.lyric != HELD:
            groups.append([r])
        elif groups:
            groups[-1].append(r)
        else:
            trouble.append(f"{clock(beat.second(r.at))} の、のばす音の前に、文字がありません")
    want, got, plain = [first[k]["kana"] for k in before], [g[0].lyric for g in groups], lambda kana: ["お" if x == "を" else x for x in kana]      # 「を」は、はじめから「お」と歌っている
    for what, a, b, c, d in SequenceMatcher(None, plain(want), plain(got), autojunk=False).get_opcodes():
        if what == "equal":
            continue
        at = beat.second(groups[min(c, len(groups) - 1)][0].at) if groups else 0.0
        old, new = "".join(want[a:b]), "".join(got[c:d])
        trouble.append(f"{clock(first[before[a]]['start'] if a < len(before) else at)} の「{old}」が" + (f"「{new}」に変わっています" if new else "なくなっています") if old else f"{clock(at)} に「{new}」が増えています")
    if trouble:
        raise Broken("\n".join(trouble[:6]) + ("\n何もない所をクリックすると、音が増えます。その音を右クリックして「音符を削除」を選び、保存し直してください" if any("増えています" in x for x in trouble) else "")
                     + "\n言葉は OpenUtau では変えられません。元に戻して保存するか、アプリの「歌詞を直して作る」で直してください (のばす音は「+」です)")

    out: Dict[int, List[dict]] = {s["section"]: [] for s in base["sections"]}
    line: List[dict] = []
    for g, k in zip(groups, before):
        old, last = first[k], k
        while last + 1 < len(first) and first[last + 1]["kana"] == "ー":
            last += 1
        for j, r in enumerate(g):
            same = first[k + j] if k + j <= last and known[k + j] == r else None
            note = {"start": same["start"] if same else second(r.at), "end": same["end"] if same else second(r.at + r.length), "pitch": r.tone, "kana": old["kana"] if j == 0 else "ー",
                    "phonemes": old["phonemes"] if j == 0 else [old["phonemes"][-1]], "mora": old["mora"], "line": old["line"], "word_end": bool(first[last]["word_end"]) and j == len(g) - 1}
            line.append(note)
            out[where[id(old)]].append(note)
    for a, b in zip(line, line[1:]):
        if b["kana"] == "っ" and 0 < b["start"] - a["end"] < 0.06:                         # 促音は、前の音の終わりを詰めたもの。すき間を残さない
            a["end"] = b["start"]
        if b["kana"] == "っ":
            b["pitch"] = a["pitch"]
        if a["end"] > b["start"]:
            a["end"] = b["start"]
        if a["end"] - a["start"] < (0.02 if a["kana"] == "っ" else SHORT):
            trouble.append(f"{clock(a['start'])} の「{a['kana']}」が、次の「{b['kana']}」と重なっているか、短すぎます")
    for n in line:
        if not LOW <= n["pitch"] <= HIGH:
            trouble.append(f"{clock(n['start'])} の「{n['kana']}」が、{'高' if n['pitch'] > HIGH else '低'}すぎて歌えません")
        if n["start"] < 0:
            trouble.append(f"「{n['kana']}」が、曲の始まりより前にあります")
    if trouble:
        raise Broken("\n".join(trouble[:6]))
    return [{**s, "notes": out[s["section"]]} for s in base["sections"]]


def told(sections: List[dict], base: dict) -> List[dict]:
    """どの音をどう直したかを、言葉で。[{at 秒, clock, kana, did}]。思わぬ所を動かしていないかを、画面で確かめてもらうため。sections = edited() の答え"""
    def words(sections: List[dict]) -> List[List[dict]]:
        out: List[List[dict]] = []
        for n in notes_of(sections):
            if n["kana"] == "ー" and out:
                out[-1].append(n)
            else:
                out.append([n])
        return out
    out = []
    for was, now in zip(words(base["sections"]), words(sections)):
        did = []
        if len(was) == len(now):
            steps = [b["pitch"] - a["pitch"] for a, b in zip(was, now)]
            if any(steps) and now[0]["kana"] != "っ":                                      # 促音の高さは、前の音に合わせているだけ
                did.append("高さ " + "・".join(f"{x:+d}" if x else "0" for x in steps).replace("-", "−") + " 半音")
        else:
            did.append(f"{len(now)} つの音に" + ("分けた" if len(now) > len(was) else "まとめた") + "。高さ " + "→".join(name_of(n["pitch"]) for n in now))
        begins, ends = now[0]["start"] - was[0]["start"], now[-1]["end"] - was[-1]["end"]
        longer = ends - begins
        if abs(begins) >= 0.01:
            did.append(f"始まりを {abs(begins):.2f} 秒{'遅く' if begins > 0 else '早く'}")
        if abs(longer) >= 0.01:
            did.append(f"{abs(longer):.2f} 秒{'長く' if longer > 0 else '短く'}")
        if did:
            out.append({"at": round(now[0]["start"], 2), "clock": clock(now[0]["start"]), "kana": "".join(n["kana"] for n in was), "did": "、".join(did)})
    return out


def name_of(pitch: int) -> str:
    """OpenUtau の鍵盤と同じ、音の名前 (69 → A4)"""
    return "C C# D D# E F F# G G# A A# B".split()[pitch % 12] + str(pitch // 12 - 1)


# ── 置き場所と、いまの様子 ───────────────────────────────────────────────

def alike(a: List[dict], b: List[dict]) -> bool:
    """同じ楽譜か。ティックに丸めた分の違いは見ない。"""
    x, y = notes_of(a), notes_of(b)
    return len(x) == len(y) and all((m["kana"], m["pitch"]) == (n["kana"], n["pitch"]) and max(abs(m["start"] - n["start"]), abs(m["end"] - n["end"])) < 0.003 for m, n in zip(x, y))


def score_file(task: str, rule: str) -> Path:
    return V3 / f"fs_{task}" / f"lead_{rule}" / "score.json"


def base_file(task: str, rule: str) -> Path:
    return HERE / "work" / task / "_utau" / f"{rule}.json"


def edit_file(task: str, rule: str) -> Path:
    return HERE / "work" / task / "_utau" / f"{rule}_edit.json"


def project_file(task: str, rule: str) -> Path:
    import make_song
    stem = make_song.files_of(task, make_song.DEFAULT_VERSION, True)["mix"].stem.rsplit("_v", 1)[0]
    return make_song.OUTPUTS / f"{stem}_openutau" / f"{stem}_{rule}.ustx"


def read(path: Path) -> Optional[dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def write(path: Path, what: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    new.write_text(json.dumps(what, ensure_ascii=False, indent=1), encoding="utf-8")
    new.replace(path)


def source_of(task: str) -> str:
    """伴奏と歌詞の指紋。変わっていたら、前に書き出した楽譜も、直した楽譜も、もう合わない。"""
    import make_song
    return make_song.seals(task)[1]


def still(path: Path, source: str) -> Optional[dict]:
    """書き出したとき (使うと決めたとき) の記録。無いか、そのあとで歌詞が変わっていれば None。"""
    found = read(path)
    return found if found and found.get("source") == source else None


def seal_of(task: str, rule: str, source: str) -> str:
    """使うと決めた、直した楽譜の指紋。無ければ空 (はじめの楽譜のまま)。make_song.py が、楽譜から先を作り直すかどうかを決めるのに使う。source = 伴奏と歌詞の指紋"""
    edit = still(edit_file(task, rule), source)
    return "utau " + hashlib.sha1(json.dumps([[n["start"], n["end"], n["pitch"], n["kana"]] for n in notes_of(edit["sections"])]).encode()).hexdigest()[:16] if edit else ""


def state(task: str, rule: str) -> Optional[dict]:
    """OpenUtau のファイルの様子。まだ開いていなければ None。changed = はじめの楽譜から直した音の数、edits = どの音をどう直したか、used = その楽譜を使うと決めてある、problem = 歌えない所。"""
    source = source_of(task)
    path, base, edit = project_file(task, rule), still(base_file(task, rule), source), still(edit_file(task, rule), source)
    if not path.exists() or not base:                                                      # はじめの楽譜に戻したあと、まだ歌い直していないことがある
        return {"path": "", "changed": 0, "edits": [], "used": False, "problem": ""} if not edit and "edited" in (read(score_file(task, rule)) or {}) else None
    found = {"path": str(path), "changed": 0, "edits": [], "used": False, "problem": ""}
    try:
        rows = read_project(load(path), base)
        found["changed"] = changed(rows, [Row(*r) for r in base["rows"]])
        sections = edited(rows, base) if found["changed"] else base["sections"]
    except Broken as problem:
        return {**found, "changed": max(1, found["changed"]), "problem": str(problem)}
    return {**found, "edits": told(sections, base), "used": alike(edit["sections"], sections) if edit else not found["changed"]}


# ── すること ─────────────────────────────────────────────────────────────

def export(task: str, rule: str) -> Path:
    """いまの楽譜と伴奏を書き出す。OpenUtau で直したファイルがあれば、そのまま残す。"""
    import soundfile as sf
    import yaml
    import make_song
    source = source_of(task)
    path, score, base, edit = project_file(task, rule), read(score_file(task, rule)), still(base_file(task, rule), source), still(edit_file(task, rule), source)
    plan = read(V3 / f"cs_{task}" / "plan.json")
    if not score or not plan or (edit and not base):
        raise Broken("この曲の楽譜が、まだできていません")
    first = base if edit else {"sections": score["sections"], "match": score.get("match") or measured(task, score["sections"], [(x["label"], x["start"]) for x in score["sections"]])}      # 直した楽譜を使っているあいだは、score.json も直したもの
    if path.exists() and base and base["sections"] == first["sections"] and (path.parent / BACKING).exists():
        return path                                                                        # 前に書き出したもの (直してあれば、直したもの)
    if path.exists() and touched(path, read(base_file(task, rule))):
        keep(path)                                                                         # はじめの楽譜が変わったので、合わなくなった。消さずに残す
    beat, sound = on_grid(beat_of(plan), first["sections"]), path.parent / BACKING
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", plan["instrumental"], "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(sound)], check=True, creationflags=0x08000000 if os.name == "nt" else 0)
    write(base_file(task, rule), {"source": source, "match": first["match"], "tempos": beat.tempos, "at": beat.at, "rows": rows_from(first["sections"], beat), "sections": first["sections"]})
    title = make_song.read(make_song.source_file(task)).get("title") or task
    path.write_text(yaml.safe_dump(project_of(title, (edit or first)["sections"], beat, sf.info(sound).duration), allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8-sig")
    return path


def touched(path: Path, base: Optional[dict]) -> bool:
    """利用者が直したファイルか。分からなければ、直したものとみる (消さないため)。"""
    try:
        return not base or changed(read_project(load(path), base), [Row(*r) for r in base["rows"]]) > 0
    except Broken:
        return True


def keep(path: Path) -> Path:
    """直したファイルを、日付をつけて残す。"""
    old = path.with_name(f"{path.stem}_{time.strftime('%m%d-%H%M%S')}.ustx")
    path.replace(old)
    return old


def measured(task: str, sections: List[dict], starts: List[Tuple[str, float]]) -> dict:
    """主旋律との一致 (follow_lead.py が score.json に書くものと同じ)。starts = 区間の (名前, 始まり)"""
    from follow_lead import Grid, lead_of, matched, song_of
    ends = [start - 0.1 for _, start in starts[1:]] + [float("inf")]
    parts = [(label, start, [n for n in notes_of(sections) if (k == 0 or n["start"] >= start - 0.1) and n["start"] < end]) for k, ((label, start), end) in enumerate(zip(starts, ends))]
    return matched(parts, lead_of(task), Grid(read(V3 / f"cs_{task}" / "plan.json")), song_of(task)["late"])


def use(task: str, rule: str) -> dict:
    """直した楽譜を使うと決める。歌えない所があれば Broken。"""
    source = source_of(task)
    path, base = project_file(task, rule), still(base_file(task, rule), source)
    rows = read_project(load(path), base) if path.exists() and base else []
    count = changed(rows, [Row(*r) for r in base["rows"]]) if rows else 0
    if not count:
        edit_file(task, rule).unlink(missing_ok=True)
        return {"changed": 0}
    sections = edited(rows, base)
    match = measured(task, sections, [(label, start) for label, start, _ in base["match"]["parts"]])      # 旋律との一致も、直した音で測り直す
    write(edit_file(task, rule), {"source": source, "changed": count, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "match": match, "sections": sections})
    return {"changed": count, "match": match["all"], "before": base["match"]["all"]}


def reset(task: str, rule: str) -> Optional[Path]:
    """はじめの楽譜に戻す。直したファイルは残す (その置き場所を返す)。"""
    path = project_file(task, rule)
    old = path.exists() and touched(path, read(base_file(task, rule)))
    edit_file(task, rule).unlink(missing_ok=True)
    base_file(task, rule).unlink(missing_ok=True)
    return keep(path) if old else path.unlink(missing_ok=True)


def apply(task: str, rule: str) -> int:
    source = source_of(task)
    edit, base, path = still(edit_file(task, rule), source), still(base_file(task, rule), source), score_file(task, rule)
    if not edit:
        return 0
    score = read(path)
    if not any(x and alike(score["sections"], x["sections"]) for x in (base, edit)):       # 歌詞は同じでも、採譜を直したり、しくみが新しくなったりすると、はじめの楽譜が変わる
        raise Broken("はじめの楽譜が変わったので、OpenUtau で直した楽譜は、もう合いません。「はじめの楽譜に戻す」を押してから、もう一度 OpenUtau で開いて直してください (直したファイルは残ります)")
    write(path, {**score, "match": edit["match"], "sections": edit["sections"], "edited": {"changed": edit["changed"], "at": edit["at"]}})
    return edit["changed"]


def is_open() -> bool:
    done = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {OPENUTAU.name}", "/NH"], capture_output=True, text=True, errors="replace", creationflags=0x08000000 if os.name == "nt" else 0)
    return OPENUTAU.name.lower() in done.stdout.lower()


def show(path: Path) -> None:
    """OpenUtau で開く。サーバーを止めても、開いたままになるように、別のプログラムとして始める。"""
    if not OPENUTAU.exists():
        raise Broken(f"OpenUtau が見つかりません: {OPENUTAU}")
    if is_open():                                                                          # OpenUtau は、2 つ同時には開けない
        raise Broken(f"OpenUtau がもう開いています。そちらを保存して閉じてから、もう一度押すか、OpenUtau の「ファイル」→「開く」で、これを開いてください:\n{path}")
    os.startfile(str(OPENUTAU), "open", f'"{path}"', str(OPENUTAU.parent))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("do", choices=("open", "export", "state", "use", "reset", "apply"))
    ap.add_argument("--rule", default="flow")
    a = ap.parse_args()
    try:
        if a.do in ("open", "export"):
            path = export(a.task, a.rule)
            print(path)
            if a.do == "open":
                show(path)
        elif a.do == "state":
            print(json.dumps(state(a.task, a.rule), ensure_ascii=False, indent=1))
        elif a.do == "use":
            print(json.dumps(use(a.task, a.rule), ensure_ascii=False))
        elif a.do == "reset":
            print(reset(a.task, a.rule) or "はじめの楽譜に戻しました")
        else:
            print(f"OpenUtau で直した楽譜を使います (直した音 {apply(a.task, a.rule)})")
    except Broken as problem:
        raise SystemExit(str(problem)) from None


if __name__ == "__main__":
    main()
