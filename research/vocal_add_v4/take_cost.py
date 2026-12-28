"""テイクの歌い方を、行ごとに点にする (小さいほど良い)。flash_pick.py --extra へ渡して、行ごとのテイク選びに使う。CPU だけ。

    server/venv take_cost.py ov_xxxxxxxx fl7_piano_1 fl7_piano_2 … --out extra.json
    server/venv take_cost.py ov_xxxxxxxx alto_1 alto_2 alto_3 --out extra.json --flat 0 --off 1 --noise 0.05 [--avoid altoA]      バックコーラス用

  切れ  言葉の途中の途切れ (phrase_check.py)。許す長さを超えた 0.1 秒ごとに 0.06
  揺れ  0.45 秒以上のばす音に、ビブラート (片側 25 セント) が付いていない割合 × 0.08
  外れ  楽譜から 0.4 半音以上外れた音の割合 × --off (ふつうは 0。ハモリは音の飛びが大きく、テイクごとに外す音が違うので 1)
  雑音  3〜6 kHz の澄み具合 (noise_check.py) が、人の歌のふつう (−11.5 dB) より悪い分 1 dB ごとに --noise
  --avoid  前に選んだ版。同じ行で同じテイクを使わないようにする (同じパートを、別の歌い方で 2 本作るとき)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
V3 = HERE.parent / "vocal_add_v3" / "work"
from noise_check import HOP, between  # noqa: E402
from phrase_check import allowed, inside_word, loudness, silence  # noqa: E402
from tune import off_by  # noqa: E402


def cost_of(path: Path, score: dict) -> Dict[int, dict]:
    import soundfile as sf
    from expression_check import wobble
    from f0_track import track
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    e = loudness(y.mean(1), sr)
    f0, rate = track(path)
    notes = [n for s in score["sections"] for n in s["notes"]]
    out = {n["line"]: {"cut": 0.0, "sway": []} for n in notes}
    for p, n in zip(notes, notes[1:]):
        if inside_word(p, n):
            a, b = silence(e, p, n)
            out[n["line"]]["cut"] += min(0.25, max(0.0, b - a - allowed(n))) / 0.1
    for n in notes:
        long = n["end"] - n["start"]
        if long >= 0.45:
            hz = f0[int((n["start"] + 0.35 * long) * rate):int((n["end"] - 0.03) * rate)]
            if len(hz) >= 22:
                out[n["line"]]["sway"].append(min(1.0, wobble(69 + 12 * np.log2(hz / 440))[0] / 25) if (hz > 0).all() else 0.0)
    off: Dict[int, list] = {}
    for n, _, _, d in off_by(score, f0, rate):
        off.setdefault(n["line"], []).append(abs(d) >= 0.4)
    clear = between(y.mean(1), sr, f0, rate)[:, 1]
    dirt = {}
    for line in out:
        ns = [n for n in notes if n["line"] == line]
        x = clear[int(ns[0]["start"] / HOP):int(ns[-1]["end"] / HOP)]
        dirt[line] = max(0.0, float(np.nanmedian(x)) + 11.5) if np.isfinite(x).any() else 0.0
    return {k: {"noise": round(dirt[k], 1), "cut": round(v["cut"], 2), "flat": round(1 - float(np.mean(v["sway"])), 2) if v["sway"] else 0.0, "off": round(float(np.mean(off[k])), 3)} for k, v in out.items()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--cut", type=float, default=0.06)
    ap.add_argument("--flat", type=float, default=0.08)
    ap.add_argument("--off", type=float, default=0.0)
    ap.add_argument("--noise", type=float, default=0.0)
    ap.add_argument("--avoid")
    a = ap.parse_args()
    table, used = {}, {}
    if a.avoid:
        used = {r["line"]: r["take"] for r in json.loads((V3 / f"fs_{a.task}" / a.avoid / "pick.json").read_text(encoding="utf-8"))["lines"]}
    for name in a.names:
        folder = V3 / f"fs_{a.task}" / name
        score = json.loads((folder / "score.json").read_text(encoding="utf-8"))
        if not any(sec["notes"] for sec in score["sections"]):                   # choir_fill.py の、歌い直す行が無かったもの
            continue
        rows = cost_of(folder / "voice.wav", score)
        table[name] = {str(k): round(a.cut * r["cut"] + a.flat * r["flat"] + a.off * r["off"] + a.noise * r["noise"] + (1.0 if used.get(k) == name else 0.0), 3) for k, r in rows.items()}
        print(f"{name:16s} 切れ {sum(r['cut'] for r in rows.values()):5.1f}  揺れの無さ {np.mean([r['flat'] for r in rows.values()]):.2f}  外れた音 {np.mean([r['off'] for r in rows.values()]):.0%}  雑音 +{np.mean([r['noise'] for r in rows.values()]):.1f} dB  点の平均 {np.mean(list(table[name].values())):.3f}")
    a.out.write_text(json.dumps(table), encoding="utf-8")


if __name__ == "__main__":
    main()
