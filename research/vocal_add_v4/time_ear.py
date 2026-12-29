"""歌と伴奏の、時刻と高さの物差し。CPU だけ、1 曲 20 秒ほど。合格線 (check_song.py) と、AI ミックスのメモ (mix_engineer.py) が使う。

    server/venv time_ear.py <曲> song_v6_pro [ほかの版 …]
    server/venv time_ear.py --beats [曲 …]        歌を置いた拍だけを確かめて、cs_<曲>/beat.json に残す (1 曲 2 秒。省くと全部の曲)。画面は、これを見て、作り直しをすすめる

音程が合っていても、言葉の入りが伴奏のリズムとずれていると、人は「テンポがずれている」「音痴に聞こえる」と感じる (曲 15 で 3 度)。高さだけを見る検査では、全部合格していた。
  拍           伴奏から拍を読み直して、歌を置いた拍 (plan.json) と比べる。読み違えた所は、歌もコーラスも、まとめてずれている
  言葉の入り    主旋律の強い音を歌わずに過ぎてから、そのすぐあとの弱い所で始まる言葉。楽譜だけで決まる (follow_lead.py の決まりが防ぐ)
  歌い始め      できた声の 1 文字ごとの歌い始めが、楽譜の時刻から何ミリ秒ずれているか。物差しは、同じ楽譜を歌声合成に歌わせたもの (line_up.py)
  楽器の高さ    伴奏の楽器ごとの基準が、歌の基準 (ラ = 440 Hz) から何セントずれているか
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
for folder in (HERE, HERE.parents[1] / "server"):
    if str(folder) not in sys.path:
        sys.path.append(str(folder))
import line_up  # noqa: E402

SOON = 2                                         # 16 分。強い音からこれより後ろで始まる言葉は、遅れた入りではなく、別のフレーズとみる
STRAIGHT, SAME = 0.010, 0.03                      # 拍が 1 本の直線からこれ (秒) より離れなければ、機械で作った、速さの変わらない曲。速さの幅がこれ (割合) より大きければ、途中で速さの変わる曲
MADE = 1                                         # 測り方の版。変えたら、前の結果は使わない
APART, MISREAD = 0.040, 0.05                     # 秒。歌を置いた拍が、読み直した拍からこれより離れていたら、読み違い。その割合は、認められた曲で 0〜1 %、ほかの曲でも 3 % まで、「テンポがずれている」と言われた曲 15 で 47 % (2026-12-29)
LOOSE = 0.15                                     # 拍から 25 ミリ秒より大きくずれて始まる文字の割合。主役は 1〜6 %、コーラスは、合わせると 4〜9 %。合わせる前は、どの曲も 51〜68 % (「とてもよかった」と言われた曲 11 も。だから、これだけでは嫌われない)
GUIDES = {"alto": "low", "soprano": "high"}      # コーラスのパート → 楽譜
NAMES = {"lead": "主役", "alto": "アルト", "soprano": "ソプラノ"}


class Late(NamedTuple):
    at: float
    word: str
    by: int                                       # 遅れ (16 分の数)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def late_words(score: dict, heads: Set[int], index) -> Tuple[List[Late], int]:
    """遅れて入る言葉と、言葉の数。heads = 主旋律の音の頭 (16 分の番号)、index = 時刻 → 16 分の番号。"""
    from follow_lead import weight
    shift = int(sum(h % 2 for h in heads) > 0.6 * len(heads))                     # 拍を 16 分 1 つずらして読んでいる曲 (曲 5) では、強い位置もずれる
    strong = lambda u: weight(u + shift)  # noqa: E731
    out, count = [], 0
    for section in score["sections"]:
        notes = sorted(section["notes"], key=lambda n: n["start"])
        begun = {index(n["start"]) for n in notes}
        before: Optional[dict] = None
        for k, n in enumerate(notes):
            if n["kana"] == "ー":
                continue
            if before is None or n["line"] != before["line"] or before.get("word_end"):
                count += 1
                u, since = index(n["start"]), index(before["start"]) if before else index(n["start"]) - SOON - 1
                missed = [h for h in heads if max(since, u - SOON - 1) < h < u and h not in begun and strong(h) > strong(u)]
                if missed:
                    word = [n["kana"]]
                    for m in notes[k + 1:]:
                        if notes[k + len(word) - 1].get("word_end") or m["line"] != n["line"]:
                            break
                        word.append(m["kana"])
                    out.append(Late(n["start"], "".join(word), u - max(missed)))
            before = n
    return out, count


def beat_of(plan: dict) -> dict:
    """テンポ (まん中・いちばん遅い所・速い所) と、拍がまっすぐかどうか。"""
    times = np.array(sorted({t for s in plan["sections"] for t in s["times"][::4]}))
    n = np.concatenate([[0], np.cumsum(np.maximum(1, np.round(np.diff(times) * plan["tempo"] / 60.0)))])      # 歌の無い所をまたいでも、何拍たったかを数え違えない
    slope, start = np.polyfit(n, times, 1)
    sway = float(np.std(times - start - slope * n))
    k = min(16, len(n) - 1)                                                       # 16 拍ごとの速さ。1 拍ずつでは、読み取りの刻みで揺れて見える
    pace = 60.0 * (n[k:] - n[:-k]) / (times[k:] - times[:-k])
    straight = sway < STRAIGHT
    return {"bpm": round(60.0 / float(slope) if straight else float(np.median(pace)), 2), "low": round(float(np.percentile(pace, 2)), 1), "high": round(float(np.percentile(pace, 98)), 1),
            "sway": round(sway, 4), "straight": bool(straight)}


def misread(plan: dict, beats: np.ndarray, tempo: float) -> List[float]:
    """歌を置いた拍のうち、伴奏の拍 (beats、秒。伴奏から読み直したもの) から離れている拍の時刻。

    曲全体が同じだけずれているのは、拍の数え方の違い (裏を表と読んだ、など) なので、数えない。速い曲は、拍を 2 つずつ読んでいることがある。"""
    times = np.array(sorted({t for s in plan["sections"] for t in s["times"][::4]}))
    times = times[(times >= beats[0]) & (times <= beats[-1])]
    rate = 2.0 ** round(float(np.log2(plan["tempo"] / tempo)))
    turn = np.exp(2j * np.pi * rate * np.interp(times, beats, np.arange(len(beats))))
    usual = np.angle(np.median(turn.real) + 1j * np.median(turn.imag))
    away = np.angle(turn * np.exp(-1j * usual)) / (2 * np.pi) * 60.0 / plan["tempo"]
    return [round(float(t), 2) for t, d in zip(times, away) if abs(d) > APART]


def runs(bad: Sequence[float], clock, gap: float = 3.0) -> List[str]:
    """離れている拍の時刻を、続いている所ごとにまとめる。"""
    out: List[List[float]] = []
    for x in bad:
        if out and x - out[-1][1] <= gap:
            out[-1][1] = x
        else:
            out.append([x, x])
    return [f"{clock(a)}〜{clock(b)}" for a, b in out]


def tunings(stems: Dict[str, np.ndarray], sr: int, least: float = 0.02) -> Dict[str, int]:
    """楽器ごとの、基準の高さのずれ (セント)。小さすぎる音と、はっきり決まらない音は載せない。"""
    import song_key
    loud = {k: float(np.mean(x ** 2)) for k, x in stems.items() if k != "drums"}
    whole = sum(loud.values()) + 1e-12
    with ThreadPoolExecutor(3) as pool:
        found = dict(zip((names := [k for k, p in loud.items() if p > least * whole]), pool.map(lambda k: song_key.heard(np.atleast_2d(stems[k]), sr), names)))
    return {k: round(100 * x) for k, x in found.items() if x is not None}


def sounds_of(task: str, voice: str) -> Dict[str, Tuple[Path, Path, Path]]:
    """測る声: 名前 → (できた声, その楽譜, 物差しの歌)。物差しの歌が残っていない声 (前の作り方の曲のコーラス) は載せない。"""
    from follow_check import voice_path
    made = HERE / "work" / task / voice / "job.json"
    sung = read(made).get("voice", voice) if made.exists() else voice
    base = V3 / f"fs_{task}"
    first = max((p for p in base.glob("ds_*") if sung.endswith(p.name[3:])), key=lambda p: len(p.name), default=None)
    out = {}
    if first and (first / "voice.wav").exists():
        out["lead"] = (Path(voice_path(task, voice)), first / "score.json", first / "voice.wav")
        rule = first.name.split("_")[1]
        for part, guide in GUIDES.items():
            for x in "AB":
                own, ruler = base / f"{rule}_{part}{x}v", base / f"{guide}_{rule}" / "guide.wav"
                if ruler.exists() and (own / "voice.wav").exists() and (base / f"{rule}_{part}{x}l").exists():
                    out[f"{part} {x}"] = (own / "voice.wav", own / "score.json", ruler)
    return out


def starts(paths: Tuple[Path, Path, Path]) -> dict:
    """1 本の声の、歌い始めのずれのまとめ (line_up.spread) と、25 ミリ秒より大きくずれた文字。"""
    import librosa
    voice, score, ruler = paths
    shapes = [line_up.shape(librosa.load(str(p), sr=line_up.RATE, mono=True)[0]) for p in (ruler, voice)]
    found = line_up.starts_of(read(score), *shapes)
    return {**line_up.spread(found), "worst": [[round(r.at, 2), r.kana, round(1000 * r.lag)] for r in sorted((r for rows in found for r in rows if r.like >= line_up.SURE and abs(r.lag) > line_up.LATE), key=lambda r: -abs(r.lag))[:12]]}


def pulse_of(task: str) -> Optional[Tuple[np.ndarray, float]]:
    """伴奏から読み直した (拍の時刻, テンポ)。拍の無い曲と、伴奏のファイルが無い曲は None。"""
    source = V3 / f"cs_{task}" / "source.json"
    path = Path(read(source).get("instrumental", "")) if source.exists() else Path()
    if not path.is_file():
        return None
    import librosa
    from beats import RATE, track
    pulse = track(librosa.load(str(path), sr=RATE, mono=True)[0], RATE)
    return (pulse.beats, pulse.tempo) if pulse else None


def beat_check(task: str) -> dict:
    """曲の拍 (beat_of) と、歌を置いた拍の確かめ {"beats": 拍の数, "misread": 離れている拍の時刻, "wrong": 作り直したほうがよいか}。比べられない曲では、確かめは無い。"""
    written = V3 / f"cs_{task}" / "plan.json"
    kept, by = written.with_name("beat.json"), f"{MADE} {written.stat().st_mtime_ns}"
    if kept.exists() and (was := read(kept)).get("by") == by:
        return was
    plan = read(written)
    out = {"by": by, "beat": beat_of(plan)}
    pulse = pulse_of(task) if out["beat"]["high"] <= (1 + SAME) * out["beat"]["low"] else None      # 途中で速さの変わる曲は、採譜が書いた拍を使っている。伴奏だけからは読めない
    if pulse:
        bad, count = misread(plan, *pulse), len({t for s in plan["sections"] for t in s["times"][::4]})
        out |= {"beats": count, "misread": bad, "wrong": len(bad) > MISREAD * count}
    kept.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def study(task: str, voice: str, keep: Optional[Path] = None) -> dict:
    """曲の拍、言葉の入り、声ごとの歌い始め。keep = 結果を置くファイル。声が変わっていなければ、前の結果を使う (合格線と AI ミックスで 2 度測らない)。"""
    from follow_lead import Grid, lead_of
    written, sounds = V3 / f"cs_{task}" / "plan.json", sounds_of(task, voice)
    seen = {"by": MADE, "plan": written.stat().st_mtime_ns, **{k: [f"{p.name} {p.stat().st_mtime_ns}" for p in paths] for k, paths in sounds.items()}}
    if keep and keep.exists() and (was := read(keep)).get("seen") == seen:
        return was
    grid, out = Grid(read(written)), {**beat_check(task), "seen": seen}
    if "lead" in sounds:
        late, words = late_words(read(sounds["lead"][1]), {grid.index(a) for a, _, _ in lead_of(task)}, grid.index)
        out |= {"late": [list(x) for x in late], "words": words}
    with ThreadPoolExecutor(3) as pool:
        out["voices"] = dict(zip(sounds, pool.map(starts, sounds.values())))
    if keep:
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def together(found: dict) -> Optional[float]:
    """コーラスの文字のうち、拍から 25 ミリ秒より大きくずれて始まる割合。測れる声が無ければ None。"""
    rows = [(v["off"], v["notes"] * v["clear"]) for k, v in found["voices"].items() if k != "lead" and "off" in v]
    return sum(a * b for a, b in rows) / sum(b for _, b in rows) if rows else None


def before(task: str, voice: str) -> Optional[float]:
    """コーラスを拍に合わせる前の、together と同じ割合 (line_up.py の記録から)。合わせていない曲は None。"""
    rows = [(read(p)["before"]) for p in (V3 / f"fs_{task}").glob("*_*l/line_up.json")]
    rows = [r for r in rows if "off" in r]
    return sum(r["off"] * r["notes"] * r["clear"] for r in rows) / sum(r["notes"] * r["clear"] for r in rows) if rows else None


def told(found: dict, was: Optional[float], tuned: Dict[str, int], names: Dict[str, str]) -> List[dict]:
    """AI ミックスのメモに載せる、拍・歌の入り・楽器の高さ (mix_engineer.memo_of と同じ形)。was = before の答え、tuned = tunings の答え、names = 楽器の名前。"""
    beat, out = found["beat"], []
    pace = (f"{beat['bpm']:.2f} BPM。はじめから終わりまで一定で、歌もコーラスも、この拍の目盛りに置いた" if beat["straight"] else
            f"約 {beat['bpm']:.0f} BPM ({beat['low']:.0f}〜{beat['high']:.0f})。" + ("途中で速さの変わる曲なので" if beat["high"] / beat["low"] > 1 + SAME else "人の演奏のように少し揺れるので") + "、歌は 1 拍ずつ伴奏に合わせてある")
    if found.get("beats"):
        bad = len(found["misread"])
        pace += f"。伴奏から拍を読み直して、歌を置いた拍と比べると、{found['beats']} 拍のうち{f' {bad} 拍が 40 ミリ秒より離れている' if bad else '、離れている拍はない'}"
    out.append({"what": "テンポと拍", "did": pace, "why": "歌の入りも、やまびこの長さも、ここで読んだ拍から決まる"})
    lead, choir = found["voices"].get("lead", {}), together(found)
    if "off" in lead:
        says = [f"拍から 25 ミリ秒以内で始まる文字は、主役 {1 - lead['off']:.0%}"]
        if choir is not None:
            says.append(f"コーラス {1 - choir:.0%}" + (f" (合わせる前は {1 - was:.0%})" if was is not None else ""))
        late = found.get("late", [])
        says.append(f"旋律の拍より遅れて入る言葉は {len(late)} / {found['words']}" if late else "旋律の拍より遅れて入る言葉はない")
        out.append({"what": "歌の入り", "did": "、".join(says), "why": "音程が合っていても、入りがばらつくと、リズムがずれて、音痴に聞こえる"})
    if tuned:
        far = max(tuned.values(), key=abs)
        gaps = "・".join(f"{names.get(k, k)} {f'{v:+d}'.replace('-', '−') if v else 0}" for k, v in tuned.items())
        out.append({"what": "楽器の音程", "did": f"歌の基準 (ラ = 440 Hz) との差は、{gaps} セント" if far else f"{'・'.join(names.get(k, k) for k in tuned)}とも、歌の基準 (ラ = 440 Hz) とぴったり同じ",
                    "why": "100 セントで半音。" + ("どれも、耳では分からない差" if abs(far) < 10 else "10 セントより大きくずれた楽器は、歌と重なると濁って聞こえることがある")})
    return out


def main(argv: Optional[Sequence[str]] = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task", nargs="?")
    ap.add_argument("names", nargs="*", help="版 (song_v6_pro) か、歌 (best_pro_flow_e)")
    ap.add_argument("--beats", action="store_true", help="拍だけを確かめる")
    a = ap.parse_args(argv)
    if a.beats:
        for task in [a.task, *a.names] if a.task else sorted(p.parent.name[3:] for p in V3.glob("cs_*/plan.json")):
            found = beat_check(task)
            print(f"{task}: " + (f"{found['beat']['bpm']:.2f} BPM、離れている拍 {len(found['misread'])} / {found['beats']}{'  ★ 作り直したほうがよい' if found['wrong'] else ''}" if "beats" in found else "比べられません (途中で速さが変わるか、拍が無いか、伴奏が無い)"), flush=True)
        return
    for name in a.names:
        mix = HERE / "work" / a.task / name / "mix.json"
        found = study(a.task, read(mix)["voice"] if mix.exists() else name)
        beat = found["beat"]
        print(f"{name}: {beat['bpm']:.2f} BPM ({'まっすぐ' if beat['straight'] else '{low}〜{high}'.format(**beat)})、読み違えた拍 {len(found.get('misread', []))} / {found.get('beats', 0)}、遅れて入る言葉 {len(found.get('late', []))} / {found.get('words', 0)}")
        for x in found.get("late", []):
            print(f"    {int(x[0] // 60)}:{x[0] % 60:04.1f} 「{x[1]}」 16 分 {x[2]} つ")
        for k, v in found["voices"].items():
            print(f"  {NAMES[k.split()[0]]} {k.split()[-1] if ' ' in k else ''}: " + (f"歌い始め (10/50/90 %) {v['low']:+d}/{v['middle']:+d}/{v['high']:+d} ms、25 ms を超える文字 {v['off']:.0%}、50 ms {v['far']:.0%} (測れた文字 {v['clear']:.0%})" if "off" in v else "測れませんでした"))


if __name__ == "__main__":
    main()
