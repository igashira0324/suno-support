"""これまでに作った歌の台帳。検査の数字と、曲の高さ・速さをまとめて、次の曲で気を付ける所を引き出す。

  python ledger.py                 全部の歌の表、項目ごとの弱い所、声ごとの響き
  python ledger.py --for <曲>      この曲に似た高さ・速さの、これまでの歌の結果と、気を付ける所 (楽譜まで書けていればよい。歌う前に分かる)
  python ledger.py --words [夢を 炎 …]   歌い直した全部のテイクで、聞き違えられやすかった言葉。言葉を書くと、その言葉だけ (歌詞を書くときに引く)

数字は work/<曲>/<版>/check.json と、楽譜 (fs_<曲>/lead_…/score.json) から読むだけで、何も作り直さない。表は work/_ledger.json にも書く (git に入らない)。
"""
import argparse
import json
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence

import numpy as np

HERE = Path(__file__).resolve().parent
WORK, SCORES = HERE / "work", HERE.parent / "vocal_add_v3" / "work"
RULE = {"3": "loose", "4": "loose", "5": "words", "6": "flow"}         # 版の番号と、楽譜の書き方
LOWER = ("words", "noise", "buzz", "flips", "pitch", "mute", "phrase", "flow", "breath", "choir")      # 小さいほど良い項目
SAID = {"melody": "旋律", "words": "言葉の誤り", "noise": "雑音", "buzz": "響き", "flips": "裏返り", "pitch": "外れた音", "mute": "抜けた音", "phrase": "言葉の切れ", "flow": "黙る時間",
        "breath": "続けて歌う長さ", "lead": "サビの主役", "choir": "違う言葉", "loud": "音量", "band": "伴奏の拍"}
SHARE = ("melody", "words", "noise", "pitch", "mute", "flow", "lead", "choir")      # 割合で書く項目
CLOSE = 0.2                                      # 線までの残りがこの割合より少なければ、危ない (落ちたものも含む)
NEAR = 5                                         # 似た歌を、いくつ見るか
OFTEN = 16                                       # 言葉の表に出すのは、これだけ聞き取らせた言葉 (テイク 8 本 × モデル 2 つ)


class Song(NamedTuple):
    """1 つの楽譜の姿。"""
    pitch: float                                 # まん中の高さ (MIDI。長さで重みを付けた中央値)
    syllable: float                              # 1 文字の長さ (秒。中央値)
    dense: float                                 # 歌っているあいだの、1 秒あたりの文字の数


class Row(NamedTuple):
    task: str
    name: str
    voice: str
    song: Optional[Song]
    checks: Dict[str, dict]


def song_of(score: dict) -> Song:
    notes = [n for s in score["sections"] for n in s["notes"]]
    said = [n for n in notes if n["kana"] not in "ーっ"]
    long = np.array([n["end"] - n["start"] for n in notes])
    order = np.argsort([n["pitch"] for n in notes])
    middle = order[np.searchsorted(np.cumsum(long[order]), long.sum() / 2)]
    ends = {n["mora"]: n["end"] for n in notes}
    return Song(float(notes[middle]["pitch"]), float(np.median([ends[n["mora"]] - n["start"] for n in said])), len(said) / float(long.sum()))


def score_path(task: str, name: str) -> Optional[Path]:
    """その版が使った楽譜。song_v6_pro_drive なら lead_flow。"""
    path = SCORES / f"fs_{task}" / f"lead_{RULE.get(name[6:7])}" / "score.json"
    return path if path.exists() else None


def voice_of(sung: str) -> str:
    """声の名前。best_pro_flow_e → pro、best_flow_e → 標準。"""
    parts = [p for p in sung.split("_") if p and p not in ("best", "comp", "voice", "flow", "words", "loose", "e", "again", "mild", "band", "top")]
    return parts[0] if parts and not parts[0].isdigit() else "標準"


def gather(work: Path = WORK) -> List[Row]:
    rows = []
    for path in sorted(work.glob("*/*/check.json"), key=lambda p: p.stat().st_mtime):
        task, name = path.parts[-3:-1]
        if not name.startswith("song_v"):                                     # しくみを決めるまでの、試しの版
            continue
        made = json.loads(path.read_text(encoding="utf-8"))
        score = score_path(task, name)
        rows.append(Row(task, name, voice_of(str(made.get("voice", ""))), song_of(json.loads(score.read_text(encoding="utf-8"))) if score else None,
                        {c["key"]: c for c in made["checks"]}))
    return rows


def spare(check: dict) -> Optional[float]:
    """線までの残り。0 で線ちょうど、負なら落ちた。線が 0 の項目 (1 つも許さない) は、落ちたかどうかだけ。"""
    key, value, line = check["key"], check["value"], check["line"]
    if key == "loud" or not isinstance(line, (int, float)):
        return None if check["ok"] else -1.0
    if not line:
        return 1.0 if value <= 0 else -1.0
    return (line - value) / line if key in LOWER else (value - line) / (1 - line)


def shown(key: str, value: float) -> str:
    return f"{value:.1%}" if key in SHARE else f"{value:.1f}"


def weak(rows: List[Row]) -> List[tuple]:
    """項目ごとの [(項目, 落ちた版の数, 線に近い版の数, 測った版の数, 残りのまん中)]。弱い順。"""
    out = []
    for key in SAID:
        left = [spare(r.checks[key]) for r in rows if key in r.checks]
        left = [x for x in left if x is not None]
        if left:
            out.append((key, sum(x < 0 for x in left), sum(0 <= x < CLOSE for x in left), len(left), float(np.median(left))))
    return sorted(out, key=lambda t: (-t[1], -t[2], t[4]))


def alike(song: Song, rows: List[Row], count: int = NEAR, but: str = "") -> List[Row]:
    """高さと、文字の長さの近い歌。同じ曲は 1 つだけ (いちばん新しい版)。"""
    far = lambda r: abs(r.song.pitch - song.pitch) / 3 + abs(np.log2(r.song.syllable / song.syllable)) * 2  # noqa: E731
    newest = {r.task: r for r in rows if r.song and r.task != but}
    return sorted(newest.values(), key=far)[:count]


def advice(song: Song, rows: List[Row], but: str = "") -> List[str]:
    """似た歌で、落ちたか、線に近かった項目。"""
    near, out = alike(song, rows, but=but), []
    for key in SAID:
        left = [(spare(r.checks[key]), r) for r in near if key in r.checks]
        left = [(x, r) for x, r in left if x is not None]
        tight = [r for x, r in left if x < CLOSE]
        if len(tight) * 2 >= max(2, len(left)):
            worst = min(tight, key=lambda r: spare(r.checks[key]))
            out.append(f"{SAID[key]}: 似た {len(left)} 曲のうち {len(tight)} 曲で、線に近いか落ちた (いちばん悪い {worst.task} {worst.name} で {shown(key, worst.checks[key]['value'])}、線 {shown(key, worst.checks[key]['line'])})")
    return out


class Heard(NamedTuple):
    """1 つの言葉の、聞き取られ方。"""
    times: int                                   # 聞き取らせた回数 (テイク × モデル)
    missed: float                                # 聞き違えられた文字の割合
    lines: List[tuple]                           # 聞き違えられた行の、聞こえ方 [(文, 回数)]


def words_of(score: dict) -> Dict[int, List[str]]:
    """楽譜の行ごとの、言葉 (歌ったかな)。"""
    out: Dict[int, List[str]] = {}
    fresh = True
    for n in (n for s in score["sections"] for n in s["notes"]):
        words = out.setdefault(n["line"], [])
        if fresh or not words:
            words.append("")
        words[-1] += n["kana"].replace("ー", "")
        fresh = n["word_end"]
    return {line: [w for w in words if w] for line, words in out.items()}


def share_missed(words: Sequence[str], heard: str) -> List[float]:
    """言葉ごとの、聞こえたかな heard に無い文字の割合。"""
    kept = {k for a, _, size in SequenceMatcher(None, "".join(words), heard, autojunk=False).get_matching_blocks() for k in range(a, a + size)}
    out, at = [], 0
    for word in words:
        out.append(sum(k not in kept for k in range(at, at + len(word))) / len(word))
        at += len(word)
    return out


def hearing(work: Path = WORK, scores: Path = SCORES) -> Dict[str, Heard]:
    """歌い直した全部のテイクの聞き取り (comp_<モデル>.json) を、言葉ごとに数える。選ぶ前のテイクなので、仕上がりより悪い。"""
    from judge import SAME_SOUND, compare
    seen: Dict[str, list] = {}
    lines: Dict[Path, Dict[int, List[str]]] = {}
    for path in sorted(work.glob("*/voice_*/comp_*.json")):
        rule = next((r for r in RULE.values() if f"_{r}_" in path.parent.name), None)
        score = scores / f"fs_{path.parts[-3]}" / f"lead_{rule}" / "score.json"
        if score not in lines:
            lines[score] = words_of(json.loads(score.read_text(encoding="utf-8"))) if score.exists() else {}
        for r in json.loads(path.read_text(encoding="utf-8"))["lines"]:
            words = [w.translate(SAME_SOUND) for w in lines[score].get(r["line"], [])]
            if "text" not in r or "".join(words) != r["want"].translate(SAME_SOUND):      # 楽譜を書き直す前のテイク
                continue
            for word, missed in zip(words, share_missed(words, compare(r["want"], r["text"])["heard"])):
                times, total, said = seen.setdefault(word, [0, 0.0, Counter()])
                seen[word][:2] = times + 1, total + missed
                if missed:
                    said[r["text"]] += 1
    return {word: Heard(times, total / times, said.most_common(3)) for word, (times, total, said) in seen.items()}


def tell_words(asked: Sequence[str]) -> None:
    sys.path[:0] = [str(HERE.parents[1] / "server")]
    from lyrics_ja import to_kana_line
    found = hearing()
    line = lambda word, h: f"{h.missed:5.0%} {h.times:4d} 回  {word}  " + "、".join(f"「{text[:24]}」×{n}" for text, n in h.lines)  # noqa: E731
    if not asked:
        often = {w: h for w, h in found.items() if h.times >= OFTEN}
        print(f"{len(often)} 語。聞き違えられた文字は、平均 {sum(h.missed * h.times for h in often.values()) / max(1, sum(h.times for h in often.values())):.1%}")
        print("\n".join(line(w, often[w]) for w in sorted(often, key=lambda w: -often[w].missed)[:40]))
    for word in asked:
        near = {w: h for w, h in found.items() if w.startswith(to_kana_line(word))}
        print(f"{word}: " + ("" if near else "まだ歌ったことがない"), *(line(w, near[w]) for w in sorted(near, key=lambda w: -near[w].times)[:5]), sep="\n" if near else "")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--for", dest="task", help="これから歌う曲。楽譜 (lead_flow) ができていること")
    ap.add_argument("--words", nargs="*", metavar="言葉", help="聞き違えられやすかった言葉")
    a = ap.parse_args()
    if a.words is not None:
        return tell_words(a.words)
    rows = gather()
    if a.task:
        path = SCORES / f"fs_{a.task}" / "lead_flow" / "score.json"
        if not path.exists():
            raise SystemExit(f"{path} がありません。先に make_song.py {a.task} … --until score を実行してください")
        song = song_of(json.loads(path.read_text(encoding="utf-8")))
        print(f"{a.task}: まん中の高さ {song.pitch:.0f}、1 文字 {song.syllable:.2f} 秒、1 秒に {song.dense:.1f} 文字")
        for r in alike(song, rows, but=a.task):
            print(f"  似た歌 {r.task} {r.name}: 高さ {r.song.pitch:.0f}、1 文字 {r.song.syllable:.2f} 秒")
        print("\n".join("  気を付ける所 " + x for x in advice(song, rows, a.task)) or "  似た歌では、どの項目も線から離れていた")
        return
    keys = [k for k in SAID if any(k in r.checks for r in rows)]
    print("曲 版 声 高さ 1文字(秒) | " + " ".join(SAID[k] for k in keys))
    for r in rows:
        print(f"{r.task:18s} {r.name:24s} {r.voice:9s} " + (f"{r.song.pitch:3.0f} {r.song.syllable:.2f}" if r.song else "  –    –") + " | "
              + " ".join((shown(k, r.checks[k]["value"]) + ("" if r.checks[k]["ok"] else "✗")) if k in r.checks else "–" for k in keys))
    print("\n項目ごとの弱さ (落ちた・線に近い / 測った版、線までの残りのまん中)")
    for key, failed, tight, count, middle in weak(rows):
        print(f"  {SAID[key]:10s} 落ちた {failed:2d}、近い {tight:2d} / {count}  残り {middle:.0%}")
    voices: Dict[str, List[float]] = {}
    for r in rows:
        if "buzz" in r.checks:
            voices.setdefault(r.voice, []).append(r.checks["buzz"]["value"])
    print("\n声ごとの響き (小さいほど、機械っぽくない)\n  " + "、".join(f"{v} {np.mean(x):.1f} dB ({len(x)})" for v, x in sorted(voices.items(), key=lambda t: np.mean(t[1]))))
    (WORK / "_ledger.json").write_text(json.dumps([{"task": r.task, "name": r.name, "voice": r.voice, **(r.song._asdict() if r.song else {}), **{k: c["value"] for k, c in r.checks.items()},
                                                    "failed": [k for k, c in r.checks.items() if not c["ok"]]} for r in rows], ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
