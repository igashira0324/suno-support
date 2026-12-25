"""歌が、インストの主旋律をどれだけなぞっているかを測る。

    server/venv follow_check.py ov_xxxxxxxx 名前 [名前 …] [--by-section]

名前は work/<ov_…>/<名前>/vocals.wav か render.wav (歌だけの音)、または v3 の fs_<ov_…>/<名前>/vocal.wav。
  高さ    歌っている時間のうち、その瞬間の主旋律と同じ音 (オクターブ違いは同じとみなす、±50 セント) の割合。±80 ms のずれは許す
          主旋律は、読み違いを直したもの (follow_lead.py の melody_checked.json)。かっこの中は、直す前の採譜と比べた割合
  なぞり  逆向きに、歌の区間で鳴る主旋律の音のうち、歌がその高さで歌っている割合 (音の長さで重みを付ける。歌が休んでいる所は「なぞっていない」に数える)
  打鍵    同じ高さの音が、ピアノの打鍵の読み取り (basic-pitch。採譜とは別のモデル) でもその時に鳴っている割合 (確かめ用)
  動き    主旋律の音が変わる所のうち、歌も同じ向き・同じ幅で動いている割合 (±1 半音)
  偶然    歌を何拍かずらしたときの「高さ」の平均。たまたま合う割合の目安
  遅れ    歌の音の変わり目が、ピアノの打鍵より何ミリ秒遅いか (いちばんよく重なるずれ)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
sys.path.insert(0, str(HERE))
from follow_lead import clock, lead_of, rounds  # noqa: E402


def line_at(notes: list, seconds: np.ndarray) -> np.ndarray:
    """時刻ごとの主旋律の高さ (無い所は nan)。"""
    out = np.full(len(seconds), np.nan)
    for a, b, p in notes:
        out[(seconds >= a) & (seconds < b)] = p
    return out


def near(sung: np.ndarray, lead: np.ndarray, reach: int, cents: float = 50) -> np.ndarray:
    """前後 reach コマのどこかで、同じ音名に cents 以内で合っているか。"""
    ok = np.zeros(len(sung), bool)
    for d in range(-reach, reach + 1):
        gap = np.abs((sung - np.roll(lead, d) + 6) % 12 - 6)
        ok |= np.nan_to_num(gap, nan=9.0) <= cents / 100
    return ok


def voice_path(task: str, name: str) -> Path:
    new, old = HERE / "work" / task / name, V3 / f"fs_{task}" / name
    return next(p for p in (new / "vocals.wav", new / "render.wav", old / "vocal.wav", old / "voice.wav") if p.exists())


def measure(task: str, name: str, plan: dict, lead: list) -> dict:
    """1 つの歌ぶん。割合は 0〜1。pitch = 主旋律と同じ高さ、rest = 主旋律が休んでいる所で歌っている、traced = なぞった主旋律。
    time・sung・same = コマごとの、時刻・歌の高さ (歌っていなければ nan)・主旋律と同じ高さか。"""
    from f0_track import track
    struck = json.loads((HERE / "work" / task / "_lead" / "piano_notes.json").read_text(encoding="utf-8"))
    hz, rate = track(voice_path(task, name))
    t = np.arange(len(hz)) / rate
    inside = np.zeros(len(hz), bool)
    for s in plan["sections"]:
        inside |= (t >= s["start"] - 2.2) & (t < s["end"] + 0.5)
    sung = np.where((hz > 0) & inside, 69 + 12 * np.log2(np.maximum(hz, 1) / 440), np.nan)
    live = ~np.isnan(sung)
    line = line_at(lead, t)
    ok = near(sung, line, 8)
    beat = int(round(60 / plan["tempo"] * rate))
    chance = np.mean([near(sung, np.roll(line, k * beat), 8)[live].mean() for k in (3, 5, 7, 11, 13, -3, -5, -7, -11, -13)])
    shifts = range(-15, 26)                                                       # 10 ms きざみ。採譜の時刻は打鍵とほぼ同じ (中央の差 1 ms)
    fits = [near(sung, np.roll(line, k), 0)[live].mean() for k in shifts]
    lag = 1000 / rate * shifts[int(np.argmax(np.convolve(np.pad(fits, 1, "edge"), np.ones(3) / 3, "valid")))]
    keys = np.zeros((128, len(hz)), bool)
    for s, e, p, _ in struck:
        keys[p, int(max(0, s - 0.05) * rate):int((max(e, s + 0.15) + 0.05) * rate)] = True
    level = np.where(live, np.round(np.nan_to_num(sung)), 0).astype(int)
    heard = np.zeros(len(hz), bool)
    for up in (12, 24):                                                           # 歌の 1〜2 オクターブ上で、その音が鳴っているか
        heard |= keys[np.clip(level + up, 0, 127), np.arange(len(hz))]
    traced = [0.0, 0.0]
    for s0, s1, _ in lead:
        if any(x["start"] - 0.1 <= s0 < x["end"] - 0.1 for x in plan["sections"]):
            i, j = int(s0 * rate), max(int(s0 * rate) + 1, int(s1 * rate))
            traced[1] += s1 - s0
            traced[0] += (s1 - s0) * (ok[i:j].mean() >= 0.4)
    moves = [0, 0]
    for (a0, a1, p), (b0, b1, q) in zip(lead, lead[1:]):
        if p == q or b0 - a1 > 0.1 or a1 - a0 < 0.2 or b1 - b0 < 0.2:
            continue
        x, y = sung[int((a0 + 0.08) * rate):int((a1 - 0.02) * rate)], sung[int((b0 + 0.08) * rate):int((b1 - 0.02) * rate)]
        if np.isnan(x).mean() > 0.6 or np.isnan(y).mean() > 0.6:
            continue
        moves[1] += 1
        moves[0] += abs((np.nanmedian(y) - np.nanmedian(x)) - (q - p)) < 1.0
    part = lambda start, end: ok[live & (t >= start - .1) & (t < end)]  # noqa: E731
    silent = np.convolve(~np.isnan(line), np.ones(17), "same") == 0                 # 主旋律が休んでいる所 (前後 80 ms にも無い)
    return {"pitch": float(ok[live].mean()), "rest": float((silent & live).sum() / live.sum()), "traced": traced[0] / max(1e-9, traced[1]), "struck": float(heard[live].mean()), "moves": moves[0] / max(1, moves[1]),
            "places": moves[1], "chance": float(chance), "lag": lag, "seconds": live.sum() / rate, "parts": [(label, start, float(part(start, end).mean()) if len(part(start, end)) else 0.0) for label, start, end in rounds(plan)],
            "time": t, "sung": sung, "same": ok}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--by-section", action="store_true")
    a = ap.parse_args()
    plan = json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    lead, raw = lead_of(a.task), lead_of(a.task, checked=False)
    for name in a.names:
        m = measure(a.task, name, plan, lead)
        print(f"{name:26s} 高さ {m['pitch']:4.0%} ({measure(a.task, name, plan, raw)['pitch']:.0%})  なぞり {m['traced']:4.0%}  打鍵 {m['struck']:4.0%}  動き {m['moves']:4.0%} ({m['places']} か所)  "
              f"偶然 {m['chance']:4.0%}  遅れ {m['lag']:+4.0f} ms  歌っている時間 {m['seconds']:.0f} 秒", flush=True)
        if a.by_section:
            print("   " + "  ".join(f"{clock(start)} {label} {x:.0%}" for label, start, x in m["parts"]))


if __name__ == "__main__":
    main()
