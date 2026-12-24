"""どのパートが、曲のどこで、どの高さを歌っているかを 1 枚の図にする (PNG)。CPU だけ、20 秒ほど。

    server/venv parts_chart.py ov_xxxxxxxx <ミックスの名前> --soprano c7_sopranoAt --alto c7_altoAt --section 5 [--bars 8] --out outputs/listen_v7/song1_parts.png

上: 曲全体。帯の太さがそのパートの大きさ (主役を基準に、細いほど小さい)。下: 1 つの区間を拡大した、3 パートの音程と、インストの主旋律 (灰色)。
大きさと鳴らす所は、mixdown.py が残した mix.json から読む。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "server")]
import mixdown  # noqa: E402
from follow_check import V3, voice_path  # noqa: E402
from follow_lead import lead_of  # noqa: E402

SURFACE, INK, SOFT, GRID, PIANO = "#ffffff", "#191919", "#666666", "#ececec", "#d2d2d2"
COLORS = {"主役": "#257de0", "ソプラノ": "#f47230", "アルト": "#00b894"}
DOREMI = ["ド", "ド♯", "レ", "ミ♭", "ミ", "ファ", "ファ♯", "ソ", "ラ♭", "ラ", "シ♭", "シ"]
NAMES = {"verse": "A メロ", "chorus": "サビ", "bridge": "ブリッジ", "outro": "終わり", "pre": "B メロ"}
RATE = 100


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("mix")
    ap.add_argument("--soprano", required=True)
    ap.add_argument("--alto", required=True)
    ap.add_argument("--section", type=int, default=5)
    ap.add_argument("--bars", type=int, default=8)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import soundfile as sf
    from f0_track import track
    from matplotlib.patches import FancyBboxPatch, Patch
    from phrase_check import loudness
    plt.rcParams.update({"font.family": ["Yu Gothic", "Meiryo"], "axes.unicode_minus": False})
    plan = json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    made = json.loads((HERE / "work" / a.task / a.mix / "mix.json").read_text(encoding="utf-8"))
    specs = {(h + ":").split(":")[0]: (h + ":").split(":")[1:4] for h in made["harmony"]}
    n = int(plan["duration"] * mixdown.SR)
    rows = {"ソプラノ": a.soprano, "主役": made["voice"], "アルト": a.alto}
    fig, (top, low) = plt.subplots(2, 1, figsize=(12.8, 8.6), dpi=125, facecolor=SURFACE, gridspec_kw={"height_ratios": [1, 2.1]})

    pitches = {}
    for y, (label, name) in zip((2, 1, 0), rows.items()):
        path = voice_path(a.task, name)
        voice, sr = sf.read(str(path), dtype="float32", always_2d=True)
        f0, rate = track(path)
        level = loudness(voice.mean(1), sr)                                     # 5 ms ごとの dB
        t = np.arange(int(plan["duration"] * RATE)) / RATE
        on = np.interp(t, np.arange(len(level)) * 0.005, level) > np.percentile(level, 95) - 30
        gain = np.ones(len(t))
        if label != "主役":
            db, _, where = specs[name]
            gain = 10 ** (float(db) / 20) * mixdown.places(where, plan["sections"], mixdown.score_of(a.task, name) if where else {}, n)[(t * mixdown.SR).astype(int).clip(0, n - 1)]
        size = 0.42 * np.clip((20 * np.log10(np.maximum(gain, 1e-6)) + 26) / 26, 0, 1) * (np.convolve(on, np.ones(25), "same") > 0)
        top.fill_between(t, y - size, y + size, color=COLORS[label], linewidth=0, zorder=3)
        hz = f0[np.clip(np.round(t * rate).astype(int), 0, len(f0) - 1)]
        pitches[label] = np.where((hz > 0) & (gain > 10 ** (-40 / 20)), 69 + 12 * np.log2(np.maximum(hz, 1) / 440), np.nan)
    top.set_yticks([2, 1, 0], list(rows), fontsize=13, color=INK)
    top.set_ylim(-0.6, 3.0)
    top.set_xlim(0, plan["duration"])
    for i, sec in enumerate(plan["sections"]):
        top.axvspan(sec["start"], sec["end"], color="#f6f6f6" if sec["kind"] != "chorus" else "#eef4fc", zorder=0)
        top.text((sec["start"] + sec["end"]) / 2, 2.72, NAMES.get(sec["kind"], ""), ha="center", fontsize=11, color=SOFT)
    clock = lambda s: f"{int(s) // 60}:{int(s) % 60:02d}"  # noqa: E731
    marks = [0] + [s["start"] for s in plan["sections"][:-1]] + [plan["duration"]]
    top.set_xticks(marks, [clock(s) for s in marks], fontsize=11, color=SOFT)
    top.set_title("曲のどこで、だれが歌っているか（帯が太いほど大きい）", loc="left", fontsize=14, color=INK, fontweight="bold", pad=10)

    sec, bar = plan["sections"][a.section], 240 / plan["tempo"]
    start, end = sec["start"], sec["start"] + a.bars * bar
    for s, e, p in lead_of(a.task):
        s, e, p = max(s, start), min(e, end), p - 12
        if e > s + 0.02:
            low.add_patch(FancyBboxPatch((s - start + .02, p - .34), max(.03, e - s - .04), .68, boxstyle="round,pad=0,rounding_size=0.05", mutation_aspect=4, linewidth=0, facecolor=PIANO, zorder=2))
    t = np.arange(int(plan["duration"] * RATE)) / RATE
    keep = (t >= start) & (t < end)
    for label, p in pitches.items():
        low.plot(t[keep] - start, p[keep], color=COLORS[label], linewidth=2, solid_capstyle="round", zorder=3)
        seen = np.flatnonzero(keep & ~np.isnan(p))
        if len(seen):
            low.text(end - start + 0.12, float(np.nanmedian(p[seen[-40:]])), label, color=INK, fontsize=12, va="center")
            low.plot([end - start + 0.05], [float(np.nanmedian(p[seen[-40:]]))], "o", color=COLORS[label], markersize=6, clip_on=False)
    every = np.concatenate([p[keep] for p in pitches.values()])
    lo, hi = np.nanpercentile(every, 0.5) - 1, np.nanpercentile(every, 99.5) + 1
    key = (plan["family"] + sec["transpose"]) % 12
    ticks = [p for p in range(int(np.ceil(lo)), int(np.floor(hi)) + 1) if (p - key) % 12 in (0, 2, 4, 5, 7, 9, 11)]
    flat = {1: "レ♭", 6: "ソ♭"} if key in (5, 10, 3, 8, 1) else {}                    # ♭ の調では、♭ の名前で書く
    low.set_yticks(ticks, [flat.get(p % 12, DOREMI[p % 12]) for p in ticks], fontsize=11, color=SOFT)
    low.set_ylim(lo, hi)
    low.set_xlim(0, end - start)
    low.set_xticks([k * bar for k in range(a.bars)], [f"{k + 1} 小節目" for k in range(a.bars)], fontsize=11, color=SOFT, ha="left")
    low.grid(True, color=GRID, linewidth=1, zorder=0)
    low.set_title(f"{NAMES.get(sec['kind'], '')}（{clock(start)}〜{clock(end)}）の 3 パートの音程", loc="left", fontsize=14, color=INK, fontweight="bold", pad=10)
    for ax in (top, low):
        ax.set_facecolor(SURFACE)
        ax.tick_params(length=0)
        for side in ax.spines.values():
            side.set_visible(False)
    fig.legend(handles=[Patch(facecolor=PIANO, label="インストの主旋律（ピアノ。1 オクターブ下げて表示）")] + [Patch(facecolor=c, label=k) for k, c in COLORS.items()],
               loc="lower left", bbox_to_anchor=(0.045, 0.0), ncols=4, frameon=False, fontsize=11.5, labelcolor=SOFT)
    fig.tight_layout(rect=(0, 0.045, 0.965, 1), h_pad=2.4)
    out = a.out if a.out.is_absolute() else ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    print(out)


if __name__ == "__main__":
    main()
