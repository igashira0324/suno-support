"""コーラスを重ねた歌で、主役の旋律が埋もれていないかと、雑音が増えていないかを測る。CPU だけ、1 曲 40 秒ほど。

    server/venv chorus_check.py ov_xxxxxxxx ミックスの名前 [ミックスの名前 …]

コーラスが鳴る区間ごとに、mixdown.py の出力 (vocals.wav と mix.json) から
  旋律  歌全体から 1 つだけ高さを読み取ったとき、主役と同じ高さになる時間の割合と、いちばん主役に勝っているパート。
        80 % を下回ったら、そのパートを 2 dB 下げる。澄んだ声は、同じ音量でも主役より前に出る。
  雑音  3〜6 kHz の「倍音の間の音 ÷ 倍音の音」(noise_check.py)。声ごとに測り、混ぜた音量で足し合わせる。
        声が重なると、ほかの声の倍音が間を埋めるので、歌全体を noise_check.py にかけても測れない。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
import mixdown  # noqa: E402
from noise_check import HOP, powers, spots  # noqa: E402

BAND = 1                                         # noise_check.BANDS の 3〜6 kHz


def semitones(f0: np.ndarray) -> np.ndarray:
    return np.where(f0 > 0, 69 + 12 * np.log2(np.maximum(f0, 1) / 440), np.nan)


def heard(whole: np.ndarray, lead: np.ndarray, others: Dict[str, np.ndarray], keep: np.ndarray) -> Tuple[float, str, float]:
    """(主役と同じ高さに聞こえる割合, いちばん勝っているパート, その割合)。高さは半音、声の無い所は NaN。"""
    keep = keep & ~np.isnan(whole) & ~np.isnan(lead)
    mine = np.abs(whole - lead) < 0.6
    wins = {k: float(((np.abs(whole - x) < 0.6) & ~mine)[keep].mean()) for k, x in others.items()}
    top = max(wins, key=wins.get, default="")
    return float(mine[keep].mean()), top, wins.get(top, 0.0)


def together(parts: List[Tuple[np.ndarray, np.ndarray, np.ndarray]]) -> np.ndarray:
    """[(間の音, 倍音の音, 音量 (倍))] を足し合わせた、間の音 ÷ 倍音の音 (dB)。主役 (はじめの 1 つ) の声の無い所は NaN。"""
    gap, tone = (sum(np.nan_to_num(p[i]) * p[2] ** 2 for p in parts) for i in (0, 1))
    first = parts[0][1]
    return np.where(first > np.nanpercentile(first, 95) * 1e-3, 10 * np.log10((gap + 1e-14) / (tone + 1e-14)), np.nan)


def main() -> None:
    import soundfile as sf
    from f0_track import track
    from follow_check import V3, voice_path
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    a = ap.parse_args()
    plan = json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    n = int(plan["duration"] / HOP)
    t, size = np.arange(n) * HOP, int((plan["duration"] + 1) * mixdown.SR)

    def read(name: str, soft: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        path = voice_path(a.task, name)
        y, sr = sf.read(str(path), dtype="float32", always_2d=True)
        y = y.mean(1)
        if soft:
            from pedalboard import HighpassFilter, HighShelfFilter, Pedalboard
            y = Pedalboard([HighpassFilter(160), HighShelfFilter(5000, -soft)])(y, sr)
        f0, rate = track(path)
        y = y / np.sqrt((y[np.abs(y) > 10 ** (-45 / 20) * np.abs(y).max()] ** 2).mean())
        fit = lambda x: np.pad(x[:n], (0, max(0, n - len(x))), constant_values=np.nan)  # noqa: E731
        gap, tone, _ = powers(y, sr, f0, rate)
        return fit(gap[:, BAND]), fit(tone[:, BAND]), fit(semitones(f0[np.clip(np.round(np.arange(n) * HOP * rate).astype(int), 0, len(f0) - 1)]))

    for name in a.names:
        made = json.loads((HERE / "work" / a.task / name / "mix.json").read_text(encoding="utf-8"))
        gap, tone, lead = read(made["voice"], 0)
        parts, pitch, loud = [(gap, tone, np.ones(n))], {}, np.zeros(n)
        for spec in made.get("harmony") or []:
            part, db, _, where = (spec + ":").split(":")[:4]
            g = 10 ** (float(db) / 20) * mixdown.places(where, plan["sections"], mixdown.score_of(a.task, part) if where else {}, size)[(t * mixdown.SR).astype(int)]
            x = read(part, made.get("behind") or 0)
            parts.append((x[0], x[1], g))
            pitch[part] = np.where(g > 0.01, x[2], np.nan)
            loud = np.maximum(loud, g)
        whole = read(name, 0)[2]
        print(name)
        for sec in plan["sections"]:
            keep = (t >= sec["start"]) & (t < sec["end"])
            if (loud[keep] > 0.03).sum() * HOP < 1:          # 前の区間の消え際だけなら数えない
                continue
            mine, top, share = heard(whole, lead, pitch, keep & (loud > 0.03))
            said = []
            for group in (parts[:1], parts):
                ratio = np.where(keep, together(group), np.nan)
                said.append(f"{np.nanmedian(ratio):.1f} dB ({sum(q - p for p, q in spots(ratio)) / (HOP * np.isfinite(ratio).sum()):.0%})")
            print(f"  {sec['label']:9s} 主役の旋律が聞こえる時間 {mine:4.0%}  次は {top} {share:.0%}   雑音 主役だけ {said[0]} → 全部 {said[1]}" + ("   ← このパートを 2 dB 下げる" if mine < 0.8 else ""))


if __name__ == "__main__":
    main()
