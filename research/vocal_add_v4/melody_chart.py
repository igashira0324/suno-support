"""歌がインストの主旋律をなぞっているかを、1 枚の図にする (PNG)。灰色の帯がインストの主旋律、青い線が実際に歌っている音程。

    server/venv melody_chart.py <曲> best_words_e=5番 --at 1:09 [--bars 8] --out outputs/melody.png        その時刻にいちばん近い小節の頭から
    server/venv melody_chart.py <曲> 前の歌=前回 新しい歌=今回 --section 2 --out outputs/melody.png         区間の頭から (0 から数える)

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
from follow_check import V3, line_at, measure, near  # noqa: E402
from follow_lead import clock, lead_of  # noqa: E402

SURFACE, INK, SOFT, GRID, PIANO, VOICE = "#ffffff", "#191919", "#666666", "#ececec", "#c4c4c4", "#257de0"
DOREMI = ["ド", "ド♯", "レ", "ミ♭", "ミ", "ファ", "ファ♯", "ソ", "ラ♭", "ラ", "シ♭", "シ"]
SCALE = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}


def seconds_of(text: str) -> float:
    """「1:09」か「69」。"""
    minutes, _, rest = text.rpartition(":")
    return 60 * int(minutes or 0) + float(rest)


def octaves(m: dict, lead: list) -> int:
    """歌が主旋律 (図に出る所) の何オクターブ上か (下なら負)。図では、主旋律をこれだけ動かして重ねる。"""
    gaps = []
    for s, e, p in lead:
        x = m["sung"][(m["time"] >= s + 0.05) & (m["time"] < e)]
        if np.isfinite(x).sum() >= 5:
            gaps.append(np.nanmedian(x) - p)
    return round(float(np.median(gaps)) / 12) if gaps else 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("voices", nargs="+", help="歌の名前=図に書く名前")
    ap.add_argument("--section", type=int, default=2, help="何番目の区間か (0 から)")
    ap.add_argument("--at", type=seconds_of, help="図の始まりの時刻 (1:09 か秒)。--section より優先")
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
    lead, bar, heads = lead_of(a.task), 240 / plan["tempo"], [t for s in plan["sections"] for t in s["times"][::16]]
    start = plan["sections"][a.section]["start"] if a.at is None else min(heads, key=lambda t: abs(t - a.at))
    end = start + a.bars * bar
    got = [(label or name, measure(a.task, name, plan, lead)) for name, _, label in (v.partition("=") for v in a.voices)]
    notes = [(max(s, start), min(e, end), p) for s, e, p in lead if e > start + .02 and s < end - .02]
    if not notes:
        raise SystemExit(f"{clock(start)} からの {a.bars} 小節には、主旋律がありません")
    up = octaves(got[0][1], notes)
    notes = [(s, e, p + 12 * up) for s, e, p in notes]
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
        here = np.isfinite(m["sung"][keep])
        same = near(m["sung"], line_at(lead, m["time"]), 8)[keep][here].mean() if here.any() else 0.0
        ax.set_title(f"{label}　{clock(start)} から　主旋律と同じ高さで歌っている時間 {same:.0%}（曲全体では {m['pitch']:.0%}）", loc="left", fontsize=14, color=INK, fontweight="bold", pad=10)
    moved = f"（{abs(up)} オクターブ{'上げ' if up > 0 else '下げ'}て表示）" if up else ""
    fig.legend(handles=[Patch(facecolor=PIANO, label=f"インストの主旋律{moved}"), Line2D([], [], color=VOICE, linewidth=2, label="実際に歌っている音程")],
               loc="upper left", bbox_to_anchor=(0.045, 0.995), ncols=2, frameon=False, fontsize=11.5, labelcolor=SOFT)
    fig.tight_layout(rect=(0, 0, 1, 0.955), h_pad=2.2)
    out = a.out if a.out.is_absolute() else ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    print(out, " / ".join(f"{label} {m['pitch']:.0%}" for label, m in got))


if __name__ == "__main__":
    main()
