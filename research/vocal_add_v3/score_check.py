"""歌い直しの楽譜が伴奏にどれだけ合っているかを、区間ごとに測る (合成はしない)。

    python score_check.py ov_xxxxxxxx [--score 既存の score.json] [--save out.json]
chord  = 伴奏の和音 (確信のある拍だけ) の構成音に乗っている時間の割合
scale  = その時刻の調の音階に乗っている時間の割合
support = その音名が伴奏でどれだけ鳴っているか (0〜1)
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
if os.name == "nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server"))

import numpy as np  # noqa: E402


def measure(score: dict, chords, keys) -> dict:
    from music_key import region_at
    beat, tones, sure, chroma = chords
    ft, out, total = 512 / 22050, {}, np.zeros(5)
    for sec in score["sections"]:
        acc = np.zeros(5)
        for n in sec["notes"]:
            d, pc = n["end"] - n["start"], n["pitch"] % 12
            b = int(np.clip(np.searchsorted(beat, n["start"] + 0.05) - 1, 0, len(tones) - 1))
            c = chroma[:, int(n["start"] / ft): max(int(n["end"] / ft), int(n["start"] / ft) + 1)].mean(1)
            ok = sure[b] >= 0.08
            acc += [d, d * ok, d * ok * (pc in tones[b]), d * (pc in region_at(keys, n["start"]).scale),
                    d * c[pc] / (c.max() + 1e-9)]
        total += acc
        out[sec["section"]] = {"label": sec["label"], "chord": round(acc[2] / max(acc[1], 1e-9), 2),
                               "scale": round(acc[3] / acc[0], 2), "support": round(acc[4] / acc[0], 2)}
    out["all"] = {"label": "", "chord": round(total[2] / total[1], 3), "scale": round(total[3] / total[0], 3),
                  "support": round(total[4] / total[0], 3)}
    return out


def context(meta: dict):
    import librosa
    import resing
    from music_key import key_regions
    y, _ = librosa.load(meta["instrumental_path"], sr=resing.SR, mono=True)
    _, beats = librosa.beat.beat_track(y=y, sr=resing.SR, units="time")
    chords = resing.estimate_chords(y, beats)
    return chords, key_regions(chords[3], 512 / resing.SR, beats)


def voice():
    from routers.svs import svs_service
    return svs_service.voice


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--score")
    ap.add_argument("--save")
    args = ap.parse_args()
    import resing
    meta = json.loads((ROOT / "outputs/vocal_overlay" / args.task / "overlay.json").read_text(encoding="utf-8"))
    chords, keys = context(meta)
    print("keys:", " | ".join(f"{k.start:.1f}s {k.name}" for k in keys))
    if args.score:
        old = json.loads(Path(args.score).read_text(encoding="utf-8"))
        for k, v in measure(old, chords, keys).items():
            print("old", k, v)
    score = resing.build_score(meta, voice())
    for k, v in measure(score, chords, keys).items():
        print("new", k, v)
    print("borrowed", {r["section"]: r["borrowed_from"] for r in score["report"] if r.get("borrowed_from")},
          "warnings", score["warnings"])
    if args.save:
        Path(args.save).write_text(json.dumps(score, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
