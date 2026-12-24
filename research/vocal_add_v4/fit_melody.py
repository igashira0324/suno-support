"""旋律の候補を「実際に鳴っている伴奏」と突き合わせて選び直す (compose_song.py の drafts.json を使う)。CPU だけ、1 分ほど。

    server/venv fit_melody.py ov_xxxxxxxx [--weight 3.0] [--keep Chorus] [--name fit]

compose_song.py の点は、推定した和音 (1 小節に 1〜2 個) との合い方しか見ていない。伴奏が主旋律のある楽器 (ピアノなど) を鳴らしていると、
和音には合っていても、その瞬間の音と半音でぶつかることがある。ここでは伴奏の音を高さごとに取り出し、
  clash  歌っている時間のうち、伴奏の強い音 (同時に 4 つまで) と半音 (±1 と、その 1 オクターブ違い) でぶつかる割合
  same   同じ高さ (オクターブ違いも) が伴奏で鳴っている割合
を候補ごとに測り、元の点 − weight × clash + 0.5 × weight × same が最も高い候補を選ぶ。
出力: work/<ov_…>/<name>.json (選んだ候補の番号) と、v3 の work/fs_<ov_…>/<name>/score.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = ROOT / "research" / "vocal_add_v3"
sys.path[:0] = [str(ROOT / "server"), str(V3)]
LOW, HIGH = 36, 96                               # 音を取り出す高さ (MIDI)
HEARD = 52                                       # ぶつかりを数えるのはここから上 (ベースは歌とぶつかって聞こえない)
SR, HOP = 22050, 512


def sounding(path: str) -> np.ndarray:
    """伴奏で鳴っている音の強さ (高さ × 時間)。打楽器を除き、倍音は基音から差し引く。"""
    import librosa
    y = librosa.load(path, sr=SR, mono=True)[0]
    y = librosa.effects.harmonic(y, margin=2.0)
    power = np.abs(librosa.cqt(y, sr=SR, hop_length=HOP, fmin=librosa.midi_to_hz(LOW), n_bins=HIGH - LOW, bins_per_octave=12))
    left = power.copy()
    for lag, share in ((12, 0.6), (19, 0.45), (24, 0.35), (28, 0.25)):
        left[lag:] -= share * power[:-lag]
    weight = 10 ** (librosa.A_weighting(librosa.midi_to_hz(np.arange(LOW, HIGH))) / 20)[:, None]        # 聞こえの重み
    left = np.maximum(left, 0.0) * weight
    left[: HEARD - LOW] = 0.0
    return left


def fit(notes, sound: np.ndarray, top: int = 4) -> tuple:
    """notes = [(始まり秒, 終わり秒, 高さ)] → (clash, same)。音符の長さで重みを付ける。"""
    fps, clash, same, total = SR / HOP, 0.0, 0.0, 0.0
    for start, end, pitch in notes:
        a = int(start * fps)
        h = sound[:, a:max(a + 2, int(end * fps))].mean(1)
        floor = max(np.sort(h)[-top], 0.15 * h.max())           # 強い方から top 個。いちばん強い音の 15% に届かない音は数えない
        on = lambda q: LOW <= q < HIGH and h[q - LOW] >= floor and h[q - LOW] > 0  # noqa: E731
        length = end - start
        total += length
        clash += length * any(on(pitch + d) for d in (-1, 1, 11, 13, -11, -13))
        same += length * any(on(pitch + d) for d in (0, 12, -12))
    return clash / max(total, 1e-9), same / max(total, 1e-9)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--weight", type=float, default=3.0)
    ap.add_argument("--keep", nargs="*", default=[], help="今の候補のままにする区間の種類 (Chorus など)")
    ap.add_argument("--name", default="fit")
    a = ap.parse_args()
    import compose_song as cs
    p, drafts = cs.read(cs.folder(a.task) / "plan.json"), cs.read(cs.folder(a.task) / "drafts.json")
    sound = sounding(p["instrumental"])
    chosen, seen = {}, {}
    for section in p["sections"]:
        seen.setdefault("\n".join(ln["text"] for ln in section["lines"]) + f"/{section['per']}", []).append(section)
    for name, places in seen.items():
        rated = drafts["written"].get(name, {}).get("drafts")
        if not rated:
            continue
        rows = []
        for k, d in enumerate(rated):
            got = [fit([(s["times"][n[0]], s["times"][n[0] + n[1]], n[2] - cs.WRITTEN_ABOVE + s["transpose"]) for n in d["notes"]], sound)
                   for s in places]                              # 同じ旋律を 2 回歌うサビは、両方の場所の平均
            clash, same = np.mean(got, 0)
            rows.append((d["score"] - a.weight * clash + 0.5 * a.weight * same, k, d["score"], clash, same))
        label = places[0]["label"]
        best = rows[0] if label.split()[0] in a.keep else max(rows)
        chosen[label] = best[1]
        mean = np.mean([[r[3], r[4]] for r in rows], 0)
        print(f"{label:9s} 今 (0 番): 点 {rows[0][2]:+.2f} ぶつかり {rows[0][3]:.2f} 同じ音 {rows[0][4]:.2f}  →  選んだ {best[1]:2d} 番: 点 {best[2]:+.2f} "
              f"ぶつかり {best[3]:.2f} 同じ音 {best[4]:.2f}   (候補 {len(rows)} の平均 {mean[0]:.2f} / {mean[1]:.2f})", flush=True)
    (HERE / "work" / a.task).mkdir(parents=True, exist_ok=True)
    (HERE / "work" / a.task / f"{a.name}.json").write_text(json.dumps(chosen, ensure_ascii=False), encoding="utf-8")
    into = V3 / "work" / f"fs_{a.task}" / a.name
    into.mkdir(parents=True, exist_ok=True)
    cs.write_json(into / "score.json", cs.build_score(p, drafts, chosen))


if __name__ == "__main__":
    main()
