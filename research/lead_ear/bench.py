"""いくつもの学習結果を、同じ曲で、まとめて比べる (yue2/.venv-sheetsage2、GPU)。聴く部分はどれも同じなので、聴くのは 1 回だけ。書くのは、own.py の速い書き方で 20 曲ずつ。

  bench.py hear <組,…> [--late 0,0.15,0.3]        聴き取った中身をしまう。組 = real (本物の曲)、練習曲の組 (exam4 など)、音を足した組 (unseen_noisy など)。--late は real だけ (頭に無音を足した読み)
  bench.py read <重み,…> --sets real,exam4,…       書かせて答え合わせ。base = 元の AI、runs/ からの相対の名前でもよい (over2/000600_b30)。
                                                 real は real_read/<名前>[@late]/ に入り、real.py table と同じように見られる。ほかは bench/<組>/<名前>.json
  bench.py table <重み,…> --sets exam4,…           組ごとの平均 (GPU は使わない)"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]
STORE = Path("F:/AItool-cache/lead_ear")
BENCH = STORE / "bench"
SIZE = 20                                                          # 1 度に書かせる曲の数


def called(weights: str) -> str:
    return weights.replace(".safetensors", "").replace("\\", "/").split("runs/")[-1].replace("/", "_")


def hear(sets: list, lates: list) -> None:
    import ear
    from gpu_turn import Lease
    todo = []
    for name in sets:
        folder = BENCH / name
        folder.mkdir(parents=True, exist_ok=True)
        if name == "real":
            songs = sorted(json.loads((STORE / "songs.json").read_text(encoding="utf-8")))
            todo += [(STORE / "real_wave" / f"{h}.npy", late, folder / f"{h}{f'@{round(1000 * late)}' if late else ''}.mem.npy") for late in lates for h in songs]
        else:
            todo += [(f, 0.0, folder / f"{f.stem}.mem.npy") for f in sorted((STORE / name).glob("?????.npy"))]
    todo = [x for x in todo if not x[2].exists()]
    with Lease(purpose="採譜の学習 (lead_ear)"):
        model, began = ear.load(), time.time()
        for k in range(0, len(todo), 4):
            group = todo[k:k + 4]
            memory = ear.listen(model, [np.pad(np.load(f) / 32768, (round(late * ear.SR), 0)) for f, late, _ in group])
            for (_, _, out), m in zip(group, memory):
                np.save(out, m.half().cpu().numpy())
        print(f"{len(todo)} 曲を聴いた ({time.time() - began:.0f} 秒)", flush=True)


def goal(name: str, stem: str, model) -> list:
    """答えの旋律"""
    import ear
    info = STORE / name / f"{stem}.json"
    return ear.truth(json.loads(info.read_text(encoding="utf-8"))) if info.exists() else ear.notes(model, np.load(STORE / name / f"{stem}.tokens.npy").tolist())[0]


def read(weights: list, sets: list) -> None:
    import ear
    import own
    import torch
    from ear_score import line
    from gpu_turn import Lease
    from safetensors.torch import load_file
    with Lease(purpose="採譜の学習 (lead_ear)"):
        own.within()
        model = ear.load()
        model.encoder = None
        tables, first = own.grammar(model.tokenizer), {k: v.detach().clone() for k, v in model.state_dict().items()}
        for w in weights:
            path = Path(w) if Path(w).is_absolute() else STORE / "runs" / f"{w.removesuffix('.safetensors')}.safetensors"
            model.load_state_dict(first, strict=False)
            if w != "base":
                model.load_state_dict(load_file(str(path), device="cuda"), strict=False)
            for name in sets:
                files, began, rows = sorted((BENCH / name).glob("*.mem.npy")), time.time(), {}
                for k in range(0, len(files), SIZE):
                    group = files[k:k + SIZE]
                    wrote = own.write(model, torch.from_numpy(np.stack([np.load(f) for f in group])).to("cuda"), 299.9, tables)
                    for f, tokens in zip(group, wrote):
                        stem, _, late = f.name.removesuffix(".mem.npy").partition("@")
                        tune, beats = ear.notes(model, tokens.tolist())
                        if name == "real":
                            late_s, into = int(late or 0) / 1000, STORE / "real_read" / (called(w) + (f"@{late}" if late else ""))
                            into.mkdir(parents=True, exist_ok=True)
                            tune, beats = [(a - late_s, b - late_s, p) for a, b, p in tune], [b - late_s for b in beats]
                            (into / f"{stem}.json").write_text(json.dumps({"tune": tune, "beats": beats, "tokens": [int(x) for x in tokens]}), encoding="utf-8")
                        else:
                            true = goal(name, stem, model)
                            end = max((b for _, b, _ in true), default=0) + 0.1
                            tune = [n for n in tune if n[0] < end]
                            rows[stem] = {**ear.score(tune, true), "same": (found := line(tune, true))["same"], "line": found["octave"], "wrote": found["extra"]}
                if rows:
                    (BENCH / name / f"{called(w)}.json").write_text(json.dumps(rows), encoding="utf-8")
                print(f"{called(w)} {name}: {len(files)} 曲 {time.time() - began:.0f} 秒", flush=True)


def table(weights: list, sets: list) -> None:
    for name in sets:
        kept = {w: json.loads(p.read_text(encoding="utf-8")) for w in map(called, weights) if (p := BENCH / name / f"{w}.json").exists()}
        if not kept:
            continue
        songs = sorted(set.intersection(*(set(k) for k in kept.values())))
        first = next(iter(kept.values()))
        print(f"{name} ({len(songs)} 曲)            音の一致 %  (オクターブ違いも可)   高さの線 %  (オクターブ違いも可)   休みに書いた %   はじめの重みより良い曲・悪い曲")
        for w, rows in kept.items():
            mean = lambda key: float(np.mean([rows[s][key] for s in songs]))  # noqa: E731, B023
            gap = [rows[s]["line"] - first[s]["line"] for s in songs]
            print(f"  {w:26s} {mean('f1'):6.1f} ({mean('octave'):5.1f})            {mean('same'):6.1f} ({mean('line'):5.1f})            {mean('wrote'):5.1f}        {sum(g > 1 for g in gap)}・{sum(g < -1 for g in gap)}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("hear", "read", "table"))
    ap.add_argument("names")
    ap.add_argument("--sets", default="real")
    ap.add_argument("--late", default="0,0.15,0.3")
    args = ap.parse_args()
    names, sets = args.names.split(","), args.sets.split(",")
    {"hear": lambda: hear(names, [float(x) for x in args.late.split(",")]), "read": lambda: read(names, sets), "table": lambda: table(names, sets)}[args.what]()


if __name__ == "__main__":
    main()
