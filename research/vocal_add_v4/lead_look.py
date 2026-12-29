"""採譜した主旋律が、実際に鳴っている音と合っているかを見る。CPU だけ、1 分ほど。採譜を読みちがえたまま歌わせると、音痴に聞こえる。

    server/venv lead_look.py <曲>                                          区間ごとの「となりの高さのほうが大きい時間」
    server/venv lead_look.py <曲> --draw outputs/絵.png 30-37.6 37.5-45    その範囲の絵 (灰 = 鳴っている音、青 = 採譜、赤 = 読み直しの案)
    server/venv lead_look.py <曲> --draw outputs/絵.png --beat 120 0.25 8 12 40
                                                                           くり返しの所 (小節の番号) を重ねて平均した、4 小節の絵。青 = 採譜、赤い字 = 歌の文字

曲は、hear.py <曲> split read を済ませた名前。検査の「インストの旋律をなぞる」は、歌を採譜と比べるので、採譜そのものの誤りは見つけられない。ここで見つける。

  割合    採譜の高さより、上下 4 半音のどこかのほうが LOUDER dB 以上大きく鳴っている時間。区間で WEAK を超えたら ★。
          「音程がずれていて、音痴に聞こえる」と言われた曲 15 の A メロは 32 % と 19 %。好まれた曲の区間は、ほとんどが 0〜15 % (2026-12-28)。
          ★ は「絵を見て確かめる」のしるしで、誤りとは限らない。旋律が小さく、和音が大きい所 (静かな前奏、分散和音) でも上がる。
  赤い線  いちばん強くつながる 1 本の線。和音の音へ跳ぶことがあるので、そのまま使わない。くり返しの所を並べて、どの回でも同じ動きを採る。
  跳び    楽譜まで済んだ曲 (make_song.py … --until score) では、歌の隣り合う音が 1 オクターブ以上跳ぶ所も数える。MANY を超えたら ★。
          旋律の楽器が 1 オクターブの上げ下げをくり返す曲 (曲 17 は 5 %) で、のばす音の途中や言葉の途中で跳ぶ。これまでの曲は 0〜1 %。
          lead_fix.py --lift / --drop で、となりの音のオクターブにそろえる (音の名前は変えない。検査はオクターブ違いを同じ高さと数える)。
直すときは、--beat の絵で読む。横の目盛りは、小節の頭から数えた 16 分で、lead_fix.py --with の「拍」「小節」の書き方と同じ番号。BPM と 1 拍目の秒は、キックが並ぶところから測る。
重ねると、旋律だけが濃く残り、回ごとに違う音は薄くなる。歌詞の文字の数も、直した音の数に合わせて書き直す。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Sequence, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
LOUDER, WEAK = 3.0, 0.18
MANY = 0.02                                          # 1 オクターブ以上跳ぶ所の割合
LOW, HIGH = 48, 107                                  # 見る高さ (MIDI)
STEMS = ("other", "vocals", "guitar", "piano")       # 主旋律のシンセは、いくつかの組に分かれて入ることがある
FPS = 22050 / 512
NAMES = "C C# D Eb E F F# G Ab A Bb B".split()


def level(stems: Path, start: float = 0.0, end: float = 1e9, which: Sequence[str] = STEMS) -> np.ndarray:
    """(高さ, 時刻) の大きさ (dB、いちばん大きい所が 0)。行 k は高さ LOW + k、1 秒に FPS 列。"""
    import librosa
    import soundfile as sf
    rate = sf.info(str(stems / f"{which[0]}.wav")).samplerate
    early = min(1.0, start)
    y = sum(sf.read(str(stems / f"{k}.wav"), start=int((start - early) * rate), stop=int(min(end + 1, 1e5) * rate), dtype="float32", always_2d=True)[0].mean(1) for k in which)
    y = librosa.resample(y, orig_sr=rate, target_sr=22050)
    fine = np.abs(librosa.cqt(y, sr=22050, hop_length=512, fmin=librosa.midi_to_hz(LOW - 1 / 3), n_bins=3 * (HIGH - LOW + 1), bins_per_octave=36))
    out = librosa.amplitude_to_db(np.stack([fine[3 * k:3 * k + 3].max(0) for k in range(HIGH - LOW + 1)]), ref=np.max)
    return out[:, int(early * FPS):int((min(end, 1e5) - start + early) * FPS)]


def beside(loud: np.ndarray, notes: Sequence[Sequence[float]]) -> np.ndarray:
    """採譜の 1 音ごとに、上下 4 半音でいちばん大きい音が、その音より何 dB 大きいか (負なら、採譜の音がいちばん大きい)。"""
    out = []
    for start, end, pitch in notes:
        k = int(pitch) - LOW
        if not 4 <= k < len(loud) - 4:
            out.append(np.nan)
            continue
        a = int(start * FPS) + 1
        here = loud[:, a:max(a + 2, int(end * FPS))].mean(1)
        out.append(max(here[k + d] for d in range(-4, 5) if d) - here[k] if here.size and not np.isnan(here).any() else np.nan)
    return np.array(out)


def share(gap: np.ndarray, notes: Sequence[Sequence[float]], start: float, end: float) -> float:
    """start〜end の採譜のうち、となりの高さのほうがはっきり大きい時間の割合。"""
    rows = [(b - a, g) for (a, b, _), g in zip(notes, gap) if start <= a < end and not np.isnan(g)]
    return sum(d for d, g in rows if g > LOUDER) / max(1e-9, sum(d for d, _ in rows))


def leaps(sections: Sequence[dict]) -> Tuple[List[Tuple[dict, dict]], int]:
    """楽譜の、同じ区間で隣り合う音が 1 オクターブ以上離れている所と、隣り合う音の数。"""
    pairs = [(a, b) for s in sections for a, b in zip(s["notes"], s["notes"][1:])]
    return [(a, b) for a, b in pairs if abs(a["pitch"] - b["pitch"]) >= 12], len(pairs)


def strongest(loud: np.ndarray, low: int, high: int, change: float = 55.0) -> List[Tuple[float, float, int]]:
    """low〜high の中で、いちばん強くつながる 1 本の線 [(始まり秒, 終わり秒, 高さ), …]。change = 高さを変えるたびに引く点 (dB × 列)。"""
    x = np.maximum(loud[low - LOW:high - LOW + 1], -40.0)
    x = x - 0.35 * np.median(x, axis=1, keepdims=True)                     # ずっと鳴っている和音の音を、少し引く
    total, came = x[:, 0].copy(), np.zeros(x.shape, int)
    for t in range(1, x.shape[1]):
        top = int(np.argmax(total))
        came[:, t] = np.where(total >= total[top] - change, np.arange(len(x)), top)
        total = np.maximum(total, total[top] - change) + x[:, t]
    path = [int(np.argmax(total))]
    for t in range(x.shape[1] - 1, 0, -1):
        path.append(int(came[path[-1], t]))
    p = np.array(path[::-1]) + low
    cut = [0, *(np.flatnonzero(np.diff(p)) + 1), len(p)]
    return [(a / FPS, b / FPS, int(p[a])) for a, b in zip(cut, cut[1:])]


def draw(stems: Path, notes: Sequence[Sequence[float]], spans: Sequence[Tuple[float, float]], out: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = "Yu Gothic"
    _, axes = plt.subplots(len(spans), 1, figsize=(17, 4.6 * len(spans)))
    for ax, (a, b) in zip(np.atleast_1d(axes), spans):
        here = [n for n in notes if a <= n[0] < b]
        low, high = (int(min(n[2] for n in here)), int(max(n[2] for n in here))) if here else (64, 84)
        loud = level(stems, a, b)
        ax.imshow(loud - loud.max(), origin="lower", aspect="auto", extent=(a, b, LOW - 0.5, HIGH + 0.5), cmap="Greys", vmin=-38, vmax=0)
        for start, end, pitch in here:
            ax.plot([start, end - 0.02], [pitch] * 2, color="#1f6fd6", lw=8, alpha=0.4, solid_capstyle="butt")
        line = strongest(loud, max(LOW, low - 2), min(HIGH, high + 2))
        for start, end, pitch in line:
            ax.plot([a + start, a + end], [pitch] * 2, color="#d62f2f", lw=2.2)
        ticks = range(low - 4, high + 5)
        ax.set(ylim=(low - 4.5, high + 4.5), yticks=list(ticks), yticklabels=[f"{NAMES[k % 12]}{k // 12 - 1}" for k in ticks], title=f"{a:g}〜{b:g} 秒  灰 = 鳴っている音  青 = 採譜  赤 = 読み直しの案")
        ax.grid(axis="y", lw=0.3, alpha=0.5)
        print(f"[{a:g}〜{b:g}]", " ".join(f"{a + s:.2f}:{NAMES[p % 12]}{p // 12 - 1}×{e - s:.2f}" for s, e, p in line))
    plt.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out, dpi=66)


def draw_beats(stems: Path, notes: Sequence[Sequence[float]], sung: Sequence[dict], bpm: float, zero: float, bars: Sequence[int], out: Path, long: int = 4) -> None:
    """小節 bars から long 小節ずつの音を、重ねて平均した絵。目盛りは 16 分。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = "Yu Gothic"
    unit = 15 / bpm
    heads, size = [zero + 16 * unit * k for k in bars], 16 * long
    each = [level(stems, h, h + size * unit) for h in heads]
    loud = np.mean([x[:, :min(map(np.shape, each))[1]] for x in each], 0)
    here = [n for n in notes if heads[0] - 0.02 <= n[0] < heads[0] + size * unit - 0.02]
    low, high = (min(n[2] for n in here) - 6, max(n[2] for n in here) + 6) if here else (62, 90)
    _, ax = plt.subplots(figsize=(21, 7))
    ax.imshow(loud - loud.max(), origin="lower", aspect="auto", extent=(0, size, LOW - 0.5, HIGH + 0.5), cmap="Greys", vmin=-30, vmax=-2)
    for u in range(size + 1):
        ax.axvline(u, color="#1a9a50" if u % 4 == 0 else "#7fb8e8", lw=1.4 if u % 4 == 0 else 0.5, alpha=0.7)
    for start, end, pitch in here:
        ax.plot([(start - heads[0]) / unit, (end - heads[0]) / unit - 0.1], [pitch] * 2, color="#1f6fd6", lw=7, alpha=0.35, solid_capstyle="butt")
    for head, side in zip(heads, (1.0, -2.0)):                             # 歌の文字は、はじめの 2 回分。絵の中に入るオクターブで書く
        for n in sung:
            u = (n["start"] - head) / unit
            if -0.5 <= u < size - 0.5:
                ax.text(u, n["pitch"] + 12 * round(((low + high) / 2 - n["pitch"]) / 12) + side, n["kana"], color="#d62f2f", fontsize=13, ha="center")
    ticks = range(int(low), int(high) + 1)
    ax.set(xlim=(0, size), ylim=(low - 0.5, high + 0.5), xticks=range(size + 1), yticks=list(ticks), yticklabels=[f"{NAMES[k % 12]}{k // 12 - 1}" for k in ticks],
           title=f"小節 {' '.join(map(str, bars))} を重ねた平均。目盛りは 16 分 (緑 = 拍)  灰 = 鳴っている音  青 = 採譜  赤い字 = 歌の文字 (上 = 1 回目、下 = 2 回目)")
    ax.tick_params(labelsize=8)
    plt.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out, dpi=60)


def main() -> None:
    from follow_lead import clock
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("spans", nargs="*", help="始まり-終わり (秒)")
    ap.add_argument("--draw", type=Path)
    ap.add_argument("--beat", nargs="+", type=float, metavar="数", help="BPM、はじめの小節の 1 拍目の秒、重ねる小節の番号 (0 から) …")
    a = ap.parse_intermixed_args()
    base, plan = HERE / "work" / a.task, HERE.parent / "vocal_add_v3" / "work" / f"cs_{a.task}" / "plan.json"
    known = base / "_lead" / "sheetsage" / "melody_full.lab"
    notes = [tuple(float(x) for x in line.split("\t")[:3]) for line in known.read_text(encoding="utf-8").splitlines() if line.strip()]
    written = HERE.parent / "vocal_add_v3" / "work" / f"fs_{a.task}" / "lead_flow" / "score.json"
    sung = json.loads(written.read_text(encoding="utf-8"))["sections"] if written.exists() else []
    if a.beat:
        if not a.draw or len(a.beat) < 3:
            ap.error("--draw 絵.png --beat BPM 秒 小節 …")
        return draw_beats(base / "_stems", notes, [n for sec in sung for n in sec["notes"]], a.beat[0], a.beat[1], [int(k) for k in a.beat[2:]], a.draw)
    if a.draw:
        return draw(base / "_stems", notes, [tuple(map(float, s.split("-"))) for s in a.spans], a.draw)
    gap = beside(level(base / "_stems"), notes)
    spans = [(s["start"], s["end"], s.get("label", "")) for s in json.loads(plan.read_text(encoding="utf-8"))["sections"]] if plan.exists() else []
    if not spans or "end" not in json.loads(plan.read_text(encoding="utf-8"))["sections"][0]:
        spans = [(t, t + 15.0, "") for t in np.arange(0, notes[-1][1], 15.0)]
    for start, end, label in spans:
        part = share(gap, notes, start, end)
        print(f"{'★' if part > WEAK else '  '} {clock(start)}〜{clock(end)} {label}  となりの高さのほうが大きい時間 {part:.0%}")
    if sung:
        far, count = leaps(sung)
        print(f"{'★' if len(far) > MANY * count else '  '} 歌が 1 オクターブ以上跳ぶ所 {len(far)} / {count}  " + " ".join(f"{clock(x['start'])}「{x['kana']}→{y['kana']}」" for x, y in far[:12]))


if __name__ == "__main__":
    main()
