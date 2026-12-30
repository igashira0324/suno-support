"""練習曲を採譜させて、答え合わせをする (yue2/.venv-sheetsage2、GPU)。

  probe.py <組の名前> [--weights 学習した重み] [--batch 6] [--limit 60] [--out 結果.json]"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]
import ear  # noqa: E402

STORE = Path("F:/AItool-cache/lead_ear")


def table(rows: list) -> None:
    mean = lambda rs, k: float(np.mean([r[k] for r in rs])) if rs else float("nan")  # noqa: E731
    groups = [("全部", rows)] + [(s, [r for r in rows if r["style"] == s]) for s in ("dance", "game", "rock", "ballad", "piano")]
    groups += [("引っ込む (旋律も)", [r for r in rows if r["flags"].get("duck_lead")]), ("引っ込まない dance", [r for r in rows if r["style"] == "dance" and not r["flags"].get("duck_lead")]),
               ("刻み", [r for r in rows if "tick" in r["flags"]]), ("分散和音", [r for r in rows if "arp" in r["flags"]]), ("和音ごと", [r for r in rows if r["flags"].get("stack")]), ("オクターブ重ね", [r for r in rows if r["flags"].get("layer")]),
               ("どれも無し", [r for r in rows if not any(r["flags"].get(k) for k in ("duck_lead", "tick", "arp", "stack", "layer"))])]
    print(f"{'':16s} 曲   一致 %  (オクターブ違いも可)  長い音 1 つの中の弾き直し  休みに書いた音 %  拍のずれ ms")
    for name, rs in groups:
        if rs:
            print(f"{name:16s} {len(rs):3d}  {mean(rs, 'f1'):5.1f}  {mean(rs, 'octave'):5.1f}  {mean(rs, 'cut'):6.2f}  {mean(rs, 'extra'):5.1f}  {mean(rs, 'late'):6.1f}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("--weights", type=Path)
    ap.add_argument("--batch", type=int, default=6)
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    from gpu_turn import Lease
    files = sorted((STORE / args.name).glob("*.json"))[:args.limit]
    with Lease(purpose="採譜の学習 (lead_ear)"):
        began, model, rows = time.time(), ear.load(args.weights), []
        print(f"読み込み {time.time() - began:.0f} 秒", flush=True)
        for k in range(0, len(files), args.batch):
            infos = [json.loads(f.read_text(encoding="utf-8")) for f in files[k:k + args.batch]]
            t = time.time()
            memory = ear.listen(model, [np.load(f.with_suffix(".npy")) / 32768 for f in files[k:k + args.batch]])
            heard = time.time() - t
            wrote = ear.write(model, memory, 299.0)
            for f, info, tokens in zip(files[k:k + args.batch], infos, wrote):
                tune, beats = ear.notes(model, tokens)
                ends = info["clock"][-1] + 0.1
                near = [min((b - c for c in info["clock"][::4]), key=abs) for b in beats if b < ends]
                rows.append({"file": f.stem, "style": info["style"], "bpm": info["bpm"], "flags": info["flags"], "late": 1000 * float(np.median(near)) if near else 0.0, **ear.score([n for n in tune if n[0] < ends], ear.truth(info))})
            print(f"{k + len(infos)}/{len(files)} 聴く {heard:.1f} 秒、書く {time.time() - t - heard:.1f} 秒、記号 {[len(w) for w in wrote]}", flush=True)
        import torch
        print(f"GPU メモリー最大 {torch.cuda.max_memory_allocated() / 2 ** 30:.1f} GB")
    table(rows)
    if args.out:
        args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
