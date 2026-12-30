"""同じ曲を、少しずつ速さを変えて (高さも一緒に動く) 何回か読ませ、いちばん多くの回で読まれた音を採る (yue2/.venv-sheetsage2、GPU)。学習は要らない。

  vote.py [--weights 重み] [--only 棚の番号,…] [--turns=-2,-1,0,1,2]

**2026-12-29 の結果: 効かない。** 速さを変えた回は、もとの速さの 1 回より悪く (手で直した 5 曲の平均 84 % → 81 %)、多数決でも取り返せなかった。
1 回ごとの読みちがいは、速さを変えると別の所に出る、という見込みだった。
結果は real_read/<名前>/<番号>.json。手で直した旋律があれば、比べて表にする。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]
from real import SHELF, STORE, lab  # noqa: E402
from turn import SPEED, turned  # noqa: E402


def vote(reads: list, need: float = 0.5, near: float = 0.05) -> list:
    """読み [[(始まり, 終わり, 高さ)]] → 半分より多くの回で読まれた音。1 オクターブだけ違う読みは同じ音とみなし、高さは多いほうを採る。"""
    pile = sorted((a, b, p, v) for v, notes in enumerate(reads) for a, b, p in notes)
    groups = []                                                    # [始まりの並び, 終わり, 高さ, 回]
    for a, b, p, v in pile:
        fits = [g for g in groups[-24:] if g["tone"] == p % 12 and v not in g["who"] and abs(a - np.median(g["a"])) <= near]
        if fits:
            g = min(fits, key=lambda g: abs(a - np.median(g["a"])))
            g["a"].append(a), g["b"].append(b), g["p"].append(p), g["who"].add(v)
        else:
            groups.append({"tone": p % 12, "a": [a], "b": [b], "p": [p], "who": {v}})
    kept = sorted((float(np.median(g["a"])), float(np.median(g["b"])), max(sorted(set(g["p"])), key=g["p"].count), len(g["who"])) for g in groups if len(g["who"]) > need * len(reads))
    out = []
    for a, b, p, n in kept:
        if out and a - out[-1][0] < 0.04:                          # 同じ時刻に 2 つ残ったら、多く読まれたほう
            if n > out[-1][3]:
                out[-1] = (a, b, p, n)
            continue
        if out and out[-1][1] > a:
            out[-1] = (out[-1][0], a, *out[-1][2:])
        out.append((a, b, p, n))
    return [(a, b, p) for a, b, p, _ in out]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", type=Path)
    ap.add_argument("--only", default="")
    ap.add_argument("--turns", default="-2,-1,0,1,2")
    ap.add_argument("--name", default="")
    args = ap.parse_args()
    import ear
    from gpu_turn import Lease
    from tunes import KEEP_OUT
    songs = json.loads((STORE / "songs.json").read_text(encoding="utf-8"))
    todo = [h for h in sorted(songs) if (h[:8] in args.only.split(",") if args.only else h in KEEP_OUT)]
    name = args.name or ("vote_" + (f"{args.weights.parent.name}_{args.weights.stem}" if args.weights else "base"))
    out = STORE / "real_read" / name
    out.mkdir(parents=True, exist_ok=True)
    with Lease(purpose="採譜の学習 (lead_ear)"):
        model = ear.load(args.weights)
        print("曲        手で直した旋律と一致 % (オクターブ違いも可)   ", args.turns, "  | いちばん他と似た回 | 多数決", flush=True)
        for h in todo:
            t, y = time.time(), np.load(STORE / "real_wave" / f"{h}.npy") / 32768
            turns = [k for k in map(int, args.turns.split(",")) if len(y) / 24000 * SPEED[k][0] / SPEED[k][1] < 299]
            memory = ear.listen(model, [turned(y, k) for k in turns])
            reads = []
            for k, tokens in zip(turns, ear.write(model, memory, 299.9)):
                rate = SPEED[k][1] / SPEED[k][0]
                reads.append([(a * rate, b * rate, p - k) for a, b, p in ear.notes(model, tokens)[0]])
            alike = [np.mean([ear.score(a, b)["f1"] for j, b in enumerate(reads) if j != i]) for i, a in enumerate(reads)]
            best, voted = int(np.argmax(alike)), vote(reads)
            (out / f"{h}.json").write_text(json.dumps({"tune": voted, "reads": reads, "turns": turns, "alike": alike}), encoding="utf-8")
            true = lab(SHELF / h / "sheetsage" / "melody_full.lab")
            show = lambda told: "{f1:5.1f} ({octave:5.1f})".format(**ear.score(told, true))  # noqa: E731
            print(h[:8], "  ".join(show(r) for r in reads), " |", show(reads[best]), f"({turns[best]:+d}) |", show(voted), f" 音の数 {len(voted)} / {len(true)}、読みどうしの一致 {np.mean(alike):.0f} %、{time.time() - t:.0f} 秒", flush=True)


if __name__ == "__main__":
    main()
