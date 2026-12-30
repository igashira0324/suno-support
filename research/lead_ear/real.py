"""本物の曲で、学習の前と後を比べる (yue2/.venv-sheetsage2、GPU)。

  real.py find                        棚の採譜と、もとの音源を結びつけ、24 kHz の波形にする (server/venv、CPU。songs.json)
  real.py read [--weights 重み] [--late 0.2]       採譜して、手で直した旋律・直す前の旋律と比べる
                                      重みを省くと元の AI。そのときだけ、答え合わせに使わない曲の採譜を「忘れさせないための教材」として real/ にしまう
                                      --late = 頭に無音を足して読む (秒)。同じ曲でも、読みは少し変わる。何回か読ませた平均で比べると、たまたまの差に惑わされない
  real.py table <読み> <読み> … [--sung] [--line] [--views]   いくつかの読みを 1 つの表にする (GPU は使わない)。--sung = 実際に歌った区間だけで比べる (耳で確かめてもらったのは、そこだけなので)。
                                      --line = 弾き直しの数を問わず、鳴っている高さだけで比べる。--views = --late で読んだものとの平均

songs.json は公開しない (曲の名前が入る)。置き場所は F: の作業フォルダー。"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STORE = Path("F:/AItool-cache/lead_ear")
SHELF = ROOT / "research/vocal_add_v4/work/_heard"
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]


def lab(path: Path) -> list:
    """melody の .lab → [(始まり秒, 終わり秒, 高さ)]"""
    out = []
    for row in path.read_text(encoding="utf-8").splitlines():
        a, b, p = row.split("\t")[:3] if "\t" in row else row.split()[:3]
        out.append((float(a), float(b), int(float(p))))
    return out


def find() -> None:
    wanted, songs = {p.name for p in SHELF.iterdir() if (p / "sheetsage" / "melody_full.lab").exists()}, {}
    places = [p for p in (ROOT / "input").glob("*") if p.is_file()]
    for source in (ROOT / "research/vocal_add_v3/work").glob("cs_*/source.json"):
        places.append(Path(json.loads(source.read_text(encoding="utf-8")).get("instrumental", "")))
    for p in places:
        if p.is_file():
            h = hashlib.sha1(p.read_bytes()).hexdigest()[:16]
            if h in wanted:
                songs.setdefault(h, str(p))
    import librosa
    (STORE / "real_wave").mkdir(parents=True, exist_ok=True)
    for h, p in songs.items():
        kept = STORE / "real_wave" / f"{h}.npy"
        if not kept.exists():
            np.save(kept, (np.clip(librosa.load(p, sr=24000, mono=True)[0], -1, 1) * 32767).astype(np.int16))
    (STORE / "songs.json").write_text(json.dumps(songs, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(songs)}/{len(wanted)} 曲の音源が見つかった。無いもの: {sorted(wanted - set(songs))}")


def sung_spans() -> dict:
    """曲 → 実際に歌った区間 [(始まり, 終わり)]。同じ曲を何度も作っていれば、いちばん新しい計画"""
    out = {}
    songs = {v: k for k, v in json.loads((STORE / "songs.json").read_text(encoding="utf-8")).items()}
    sums = {}
    for plan in sorted((ROOT / "research/vocal_add_v3/work").glob("cs_*/plan.json"), key=lambda p: p.stat().st_mtime):
        source = Path(json.loads((plan.parent / "source.json").read_text(encoding="utf-8")).get("instrumental", "")) if (plan.parent / "source.json").exists() else Path()
        if source.is_file():
            h = sums.setdefault(str(source), songs.get(str(source)) or hashlib.sha1(source.read_bytes()).hexdigest()[:16])
            out[h] = [(x["start"], x["end"]) for x in json.loads(plan.read_text(encoding="utf-8"))["sections"]]
    return out


def table(names: list, sung: bool = False, as_line: bool = False, views: bool = False) -> None:
    """読みごとの、いまの旋律 (直した曲は、直した旋律) との一致 %。かっこの中は、オクターブ違いも合っているとした場合"""
    from ear_score import line, score
    from tunes import KEEP_OUT
    every = {n: [n, *(sorted(d.name for d in (STORE / "real_read").glob(f"{n}@*")) if views else [])] for n in names}
    songs = [h for h in sorted(json.loads((STORE / "songs.json").read_text(encoding="utf-8"))) if all((STORE / "real_read" / v / f"{h}.json").exists() for n in names for v in every[n])]
    fixed = lambda h: any((SHELF / h / "sheetsage" / f"melody_full.{k}.lab").exists() for k in ("heard", "apart"))  # noqa: E731
    spans = sung_spans() if sung else {}
    songs = [h for h in songs if not sung or h in spans]
    inside = lambda h, notes: [n for n in notes if not sung or any(a - 0.05 <= n[0] < b for a, b in spans[h])]  # noqa: E731
    groups = (("手で直した曲 (答え合わせ用)", [h for h in songs if h in KEEP_OUT and fixed(h)]), ("直さずに認められた曲 (答え合わせ用)", [h for h in songs if h in KEEP_OUT and not fixed(h)]), ("ほかの曲 (元の AI の読みとの一致)", [h for h in songs if h not in KEEP_OUT]))
    compare = (lambda told, true: {"f1": (found := line(told, true))["same"], "octave": found["octave"]}) if as_line else score
    read = lambda h, v: inside(h, json.loads((STORE / "real_read" / v / f"{h}.json").read_text(encoding="utf-8"))["tune"])  # noqa: E731
    mean = lambda found: {k: float(np.mean([f[k] for f in found])) for k in ("f1", "octave")}  # noqa: E731
    print(" " * 10 + "  ".join(f"{n[-14:]:>14s}" for n in names) + (f"   読んだ回数 {[len(every[n]) for n in names]}" if views else ""))
    for title, group in groups:
        rows = [[mean([compare(read(h, v), inside(h, lab(SHELF / h / "sheetsage" / "melody_full.lab"))) for v in every[n]]) for n in names] for h in group]
        for h, row in zip(group, rows):
            print(f"{h[:8]}  " + "  ".join(f"{r['f1']:5.1f} ({r['octave']:5.1f})" for r in row))
        if rows:
            print("  平均    " + "  ".join(f"{np.mean([r[k]['f1'] for r in rows]):5.1f} ({np.mean([r[k]['octave'] for r in rows]):5.1f})" for k in range(len(names))) + f"   {title}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("find", "read", "table"))
    ap.add_argument("names", nargs="*")
    ap.add_argument("--weights", type=Path)
    ap.add_argument("--batch", type=int, default=6)
    ap.add_argument("--only", default="")
    ap.add_argument("--sung", action="store_true")
    ap.add_argument("--line", action="store_true", help="弾き直しの数を問わず、鳴っている高さだけで比べる")
    ap.add_argument("--views", action="store_true")
    ap.add_argument("--late", type=float, default=0.0)
    args = ap.parse_args()
    if args.what != "read":
        return find() if args.what == "find" else table(args.names, args.sung, args.line, args.views)
    import ear
    from gpu_turn import Lease
    from tunes import KEEP_OUT
    songs = json.loads((STORE / "songs.json").read_text(encoding="utf-8"))
    todo = [h for h in sorted(songs) if not args.only or h[:8] in args.only.split(",")]
    waves = {h: STORE / "real_wave" / f"{h}.npy" for h in todo}
    rows, name = [], (f"{args.weights.parent.name}_{args.weights.stem}" if args.weights else "base") + (f"@{round(1000 * args.late)}" if args.late else "")
    first_time = args.weights is None and not args.late
    with Lease(purpose="採譜の学習 (lead_ear)"):
        model = ear.load(args.weights)
        for k in range(0, len(todo), args.batch):
            group, t = todo[k:k + args.batch], time.time()
            memory = ear.listen(model, [np.pad(np.load(waves[h]) / 32768, (round(args.late * ear.SR), 0)) for h in group])
            for h, m in zip(group, memory):
                if first_time and h not in KEEP_OUT:
                    (STORE / "real").mkdir(exist_ok=True)
                    np.save(STORE / "real" / f"{h}.mem.npy", m.cpu().numpy())
            for h, tokens in zip(group, ear.write(model, memory, 299.9)):
                tune, beats = ear.notes(model, tokens)
                tune, beats = [(a - args.late, b - args.late, p) for a, b, p in tune], [b - args.late for b in beats]
                if first_time and h not in KEEP_OUT:
                    np.save(STORE / "real" / f"{h}.tokens.npy", np.asarray(tokens))
                (STORE / "real_read" / name).mkdir(parents=True, exist_ok=True)
                (STORE / "real_read" / name / f"{h}.json").write_text(json.dumps({"tune": tune, "beats": beats, "tokens": [int(x) for x in tokens]}), encoding="utf-8")
                folder = SHELF / h / "sheetsage"
                first = next(p for p in (folder / "melody_full.heard.lab", folder / "melody_full.apart.lab", folder / "melody_full.lab") if p.exists())
                rows.append((h, len(tune), ear.score(tune, lab(first)), ear.score(tune, lab(folder / "melody_full.lab")), first.name))
            print(f"{k + len(group)}/{len(todo)} {time.time() - t:.0f} 秒", flush=True)
    print("曲        音の数  直す前の旋律と一致 % (オクターブ違いも可)   手で直した旋律と一致 % (オクターブ違いも可)")
    for h, count, was, now, first in rows:
        print(f"{h[:8]}  {count:5d}   {was['f1']:5.1f} ({was['octave']:5.1f})   {now['f1']:5.1f} ({now['octave']:5.1f})  {'答え合わせ用' if h in KEEP_OUT else ''} {'手直しあり' if first != 'melody_full.lab' else ''}")


if __name__ == "__main__":
    main()
