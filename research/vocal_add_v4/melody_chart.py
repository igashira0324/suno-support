"""歌がインストの主旋律をなぞっているかを、1 枚の図にする (PNG)。灰色の帯がピアノの主旋律、青い線が実際に歌っている音程。

    server/venv melody_chart.py ov_xxxxxxxx 前の歌=前回 新しい歌=今回 --section 2 [--bars 8] --out outputs/listen_v4/song1_melody.png

歌の名前は follow_check.py と同じ。ハモリの入っていない、歌だけの版を渡す (ハモリがあると、音程の読み取りが迷う)。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from follow_check import V3, measure  # noqa: E402
from follow_lead import lead_of  # noqa: E402

SURFACE, INK, SOFT, GRID, PIANO, VOICE = "#ffffff", "#191919", "#666666", "#ececec", "#c4c4c4", "#257de0"
DOREMI = ["ド", "ド♯", "レ", "ミ♭", "ミ", "ファ", "ファ♯", "ソ", "ラ♭", "ラ", "シ♭", "シ"]
SCALE = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("voices", nargs="+", help="歌の名前=図に書く名前")
    ap.add_argument("--section", type=int, default=2)
    ap.add_argument("--bars", type=int, default=8)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import FancyBboxPatch, Patch
    plt.rcParams.update({"font.family": ["Yu Gothic", "Meiryo"], "axes.unicode_minus": False})
    plan = json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    sec, lead, bar = plan["sections"][a.section], lead_of(a.task), 240 / plan["tempo"]
    start, end = sec["start"], sec["start"] + a.bars * bar
    notes = [(max(s, start), min(e, end), p - 12) for s, e, p in lead if e > start + .02 and s < end - .02]      # 歌は 1 オクターブ下
    got = [(label, measure(a.task, name, plan, lead)) for name, label in (v.split("=", 1) for v in a.voices)]
    seen = [m["sung"][(m["time"] >= start) & (m["time"] < end)] for _, m in got]
    low = min([p for _, _, p in notes] + [np.nanpercentile(x, 1) for x in seen]) - 1.2
    high = max([p for _, _, p in notes] + [np.nanpercentile(x, 99) for x in seen]) + 1.2
    fig, axes = plt.subplots(len(got), 1, figsize=(12.8, 0.9 + 3.5 * len(got)), dpi=125, sharex=True, facecolor=SURFACE)
    root = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[plan["key_name"][0]] + (1 if "#" in plan["key_name"] else -1 if "b" in plan["key_name"][1:3] else 0)
    white = {(root + k) % 12 for k in SCALE["minor" if "minor" in plan["key_name"].lower() or "m" == plan["key_name"][-1:] else "major"]}
    for ax, (label, m) in zip(np.atleast_1d(axes), got):
        ax.set_facecolor(SURFACE)
        for s, e, p in notes:
            ax.add_patch(FancyBboxPatch((s - start + .02, p - .34), max(.03, e - s - .04), .68, boxstyle="round,pad=0,rounding_size=0.05", mutation_aspect=4, linewidth=0, facecolor=PIANO, zorder=2))
        keep = (m["time"] >= start) & (m["time"] < end)
        ax.plot(m["time"][keep] - start, m["sung"][keep], color=VOICE, linewidth=2, solid_capstyle="round", solid_joinstyle="round", zorder=3)
        ticks = [p for p in range(int(np.ceil(low)), int(np.floor(high)) + 1) if p % 12 in white]
        ax.set_yticks(ticks, [DOREMI[p % 12] for p in ticks], fontsize=11, color=SOFT)
        ax.set_ylim(low, high)
        ax.set_xlim(0, end - start)
        ax.set_xticks([k * bar for k in range(a.bars + 1)], [f"{k + 1} 小節目" if k < a.bars else "" for k in range(a.bars + 1)], fontsize=11, color=SOFT, ha="left")
        ax.grid(True, color=GRID, linewidth=1, zorder=0)
        ax.tick_params(length=0, labelbottom=True)
        for side in ax.spines.values():
            side.set_visible(False)
        ax.set_title(f"{label}　ピアノの主旋律と同じ高さで歌っている時間 {m['pitch']:.0%}（曲全体）", loc="left", fontsize=14, color=INK, fontweight="bold", pad=10)
    fig.legend(handles=[Patch(facecolor=PIANO, label="インストの主旋律（ピアノ。1 オクターブ下げて表示）"), Line2D([], [], color=VOICE, linewidth=2, label="実際に歌っている音程")],
               loc="upper left", bbox_to_anchor=(0.045, 0.995), ncols=2, frameon=False, fontsize=11.5, labelcolor=SOFT)
    fig.tight_layout(rect=(0, 0, 1, 0.955), h_pad=2.2)
    out = a.out if a.out.is_absolute() else ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    print(out, " / ".join(f"{label} {m['pitch']:.0%}" for label, m in got))


if __name__ == "__main__":
    main()
