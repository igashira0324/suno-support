"""コーラスの譜面と、曲の混ぜ方を自分で決める。CPU だけ。これまで人が曲を見て決めていた所を、曲ごとに自動で決める。

    server/venv balance.py <曲> parts --score lead_words --choir words          アルトとソプラノの譜面 (low_words・high_words)。鳴らす区間の分だけ
    server/venv balance.py <曲> mix --score lead_words --voice comp_words_e --choir words --out song_v5 [--phrase 0.3]      4 分の曲で 2〜4 分

  - コーラスの鳴らし方 (places_for)。はじめのサビはアルトだけで薄く始め、後半からソプラノが加わる。サビを重ねるごとに厚くし、最後のサビで全部
  - サビで重ねる主役の声 (doubles) は、主役がそのサビで使っていないテイクだけから選ぶ。同じテイクだと、少しずれて重なって、こもった響きになる
  - 混ぜたあとで、主役の旋律が聞こえる時間を区間ごとに測る (chorus_check.py)。80 % を下回ったら、いちばん前に出ているパートを 2 dB 下げて混ぜ直す
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List

HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
sys.path.insert(0, str(HERE))
PARTS = {"alto": (-11.0, 0.55), "soprano": (-15.0, 0.35), "double": (-15.0, 0.9)}      # 主役からの大きさ (dB) と、左右の広がり
DOWN, TURNS = 2.0, 4                             # 前に出すぎたパートを下げる幅 (dB) と、混ぜ直す回数の上限

Places = Dict[int, float]                        # {区間 (1〜2 桁) か行 (3 桁): dB}


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def lines_in(score: dict) -> Dict[int, List[int]]:
    """{区間の番号 (1 から): 行の番号}"""
    return {sec["section"]: list(dict.fromkeys(n["line"] for n in sec["notes"])) for sec in score["sections"]}


def places_for(kinds: List[str], lines: Dict[int, List[int]]) -> Dict[str, Places]:
    """kinds = 区間の種類 (verse・pre・chorus・bridge・outro) の並び。"""
    chorus = [k for k, kind in enumerate(kinds, 1) if kind == "chorus"]
    alto, soprano = {}, {}
    for order, k in enumerate(chorus):
        half, tail = lines[k][len(lines[k]) // 2:], lines[k][len(lines[k]) * 3 // 4:]
        if k == chorus[-1]:
            alto[k], soprano[k] = 0.0, 0.0
            soprano.update({i: 1.0 for i in half})
        else:
            more = min(order, 2)
            alto[k] = -3.0 + more
            soprano.update({i: (-5.0 if i in tail else -6.0) + more for i in half})
    if chorus:
        before = chorus[-1] - 1
        if before >= 1 and kinds[before - 1] in ("bridge", "pre"):                     # 最後のサビへ上がっていく 1 行だけ、うっすら
            alto[lines[before][-1]], soprano[lines[before][-1]] = -5.0, -6.0
        for k in range(chorus[-1] + 1, len(kinds) + 1):
            if kinds[k - 1] == "outro":
                alto[k], soprano[k] = -3.0, -4.0
    return {"alto": dict(sorted(alto.items(), key=lambda x: x[0] if x[0] >= 100 else 100 * x[0])), "soprano": dict(sorted(soprano.items(), key=lambda x: x[0] if x[0] >= 100 else 100 * x[0]))}


def sections_of(places: Dict[str, Places]) -> List[int]:
    """コーラスが鳴る区間。"""
    return sorted({k // 100 if k >= 100 else k for p in places.values() for k in p})


def written(places: Places) -> str:
    """mixdown.py --harmony の書き方。"""
    return ",".join(f"{k}={v:g}" for k, v in places.items())


def doubles(job: dict, busy: List[int], error: Dict[str, float]) -> List[str]:
    """サビで重ねる 2 本。job = comp.py の版の job.json、busy = 重ねる行、error = テイクごとの言葉の誤り。主役が busy で使ったテイクは選ばない。
    作り直しの強さ (名前の t0.65 など) が違うものを 1 本ずつ選ぶと、響きがそろいすぎない。"""
    used = Counter(job["takes"][k] for line, k in job["chosen"].items() if int(line) in busy)
    free = sorted((t for t in job["takes"] if not used[t]), key=lambda t: (error.get(t, 1.0), t))
    strength = lambda t: next((x for x in t.split("_") if x.startswith("t0.")), "")  # noqa: E731
    first = free[:1]
    return first + ([next((t for t in free[1:] if strength(t) != strength(first[0])), free[1])] if len(free) > 1 else [])


def lower(places: Dict[str, Places], who: str, section: int) -> None:
    for key in places[who]:
        if key == section or key // 100 == section:
            places[who][key] -= DOWN


def make_parts(a) -> None:
    import harmony
    kinds = [s["kind"] for s in read(V3 / f"cs_{a.task}" / "plan.json")["sections"]]
    wanted = [str(k) for k in sections_of(places_for(kinds, lines_in(read(V3 / f"fs_{a.task}" / a.score / "score.json"))))]
    if not wanted:
        raise SystemExit("サビ ([Chorus]) が無いので、コーラスは作れません")
    harmony.main([a.task, "--score", a.score, "--name", f"low_{a.choir}", "--sections", *wanted])
    harmony.main([a.task, "--score", a.score, "--name", f"high_{a.choir}", "--side", "high", "--sections", *wanted, "--beside", f"low_{a.choir}"])


def mix(a) -> None:
    import chorus_check
    import mixdown
    base, plan = HERE / "work" / a.task, read(V3 / f"cs_{a.task}" / "plan.json")
    kinds, lines = [s["kind"] for s in plan["sections"]], lines_in(read(V3 / f"fs_{a.task}" / a.score / "score.json"))
    song = read(base / "_lead" / "song.json")
    common = ["--make-room", "3", "--level", "2.5", "--space", "0.10", "--arc", "2", "--behind", "4", "--phrase", str(a.phrase),
              "--piano", "2" if "+" in song.get("instrument", "") else "3"]           # 主旋律の楽器を 1 つに絞れない曲では、伴奏の和音まで下がるので控えめに
    places, voices = {}, []
    if a.choir:
        places = places_for(kinds, lines)
        names = a.parts or [f"{a.choir}_{part}{x}v" for part in ("alto", "soprano") for x in "AB"]
        for name, (part, side) in zip(names, (("alto", -1), ("alto", 1), ("soprano", 1), ("soprano", -1))):
            voices.append((name, part, side))
        chorus = [k for k, kind in enumerate(kinds, 1) if kind == "chorus"]
        job = read(base / a.voice / "job.json")
        heard = {t: read(base / t / "comp_small.json")["cer"] for t in job.get("takes", []) if (base / t / "comp_small.json").exists()}
        places["double"] = {k: 0.0 for k in chorus}
        extra = job["doubles"] if "doubles" in job else doubles(job, [i for k in chorus for i in lines[k]], heard)      # キャラクターの声の版は、重ねる 2 本も同じ声で歌ってある
        voices += [(name, "double", side) for name, side in zip(extra, (1, -1))]
    rows = []
    for turn in range(TURNS):
        harmony = [f"{name}:{PARTS[part][0]:g}:{side * PARTS[part][1]:g}:{written(places[part])}" for name, part, side in voices]
        mixdown.main([a.task, "--voice", a.voice, "--out", a.out, *common] + (["--harmony", *harmony] if harmony else []))
        rows = chorus_check.study(a.task, a.out) if harmony else []
        weak = [r for r in rows if r["lead"] < chorus_check.LEAST]
        for r in rows:
            print(f"  {r['label']:9s} 主役の旋律が聞こえる時間 {r['lead']:4.0%}  次は {r['next']} {r['next_share']:.0%}", flush=True)
        if not weak or turn == TURNS - 1:
            break
        for r in weak:
            who = next(part for name, part, _ in voices if name == r["next"])
            lower(places, who, r["section"])
            print(f"  → {r['label']} の {who} を {DOWN:g} dB 下げて混ぜ直す", flush=True)
    (base / a.out / "balance.json").write_text(json.dumps({"places": places, "voices": [v[0] for v in voices], "lead_heard": rows, "turns": turn + 1}, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("what", choices=["parts", "mix"])
    ap.add_argument("--score", required=True)
    ap.add_argument("--choir", default="", help="コーラスの名前の頭 (parts で作り、mix で使う)。mix で省くと、コーラスなし")
    ap.add_argument("--voice")
    ap.add_argument("--out")
    ap.add_argument("--phrase", type=float, default=0.0)
    ap.add_argument("--parts", nargs=4, help="コーラス 4 本 (アルト 2 本、ソプラノ 2 本) の名前を直接渡す")
    a = ap.parse_args()
    make_parts(a) if a.what == "parts" else mix(a)


if __name__ == "__main__":
    main()
