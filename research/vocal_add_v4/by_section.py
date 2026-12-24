"""区間ごとに、歌い方がどれだけ変わっているかを測る (ささやき → 力強い声)。CPU だけ。

    server/venv by_section.py ov_xxxxxxxx 名前 [名前 …]

  大きさ  歌っている所の音量 (dB)。曲全体の平均との差
  息      4〜9 kHz と 150〜3500 Hz の差 (dB)。大きいほど、息まじりの声
  芯      倍音の山と谷の差 (dB、1.5〜3.5 kHz)。小さいほど、ささやきに近い
  揺れ    0.4 秒以上の音のビブラート (片側、セント) の中央値
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
V3 = HERE.parent / "vocal_add_v3" / "work"


def study(path: Path, score: dict) -> list:
    import librosa
    from expression_check import wobble
    from f0_track import track
    f0, rate = track(path)
    y, sr = librosa.load(str(path), sr=24000, mono=True)                       # 100 で割り切れる値にする (22050 だと 1 コマが 10 ms にならず、曲の後ろほどずれる)
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=sr // 100)) ** 2
    f = librosa.fft_frequencies(sr=sr, n_fft=2048)
    band = lambda lo, hi: S[(f >= lo) & (f < hi)].sum(0) + 1e-10  # noqa: E731
    low, high, every = band(150, 3500), band(4000, 9000), band(80, 11000)
    n = min(S.shape[1], len(f0))
    out = []
    for sec in score["sections"]:
        on = np.zeros(n, bool)
        sway = []
        for x in sec["notes"]:
            a, b = int(x["start"] * 100), int(x["end"] * 100)
            on[a:b] = True
            if x["end"] - x["start"] >= 0.4:
                hz = f0[int((x["start"] + 0.35 * (x["end"] - x["start"])) * rate):int((x["end"] - 0.03) * rate)]
                if len(hz) >= 22 and (hz > 0).all():
                    sway.append(wobble(69 + 12 * np.log2(hz / 440))[0])
        on &= f0[:n] > 0
        if on.sum() < 20:
            continue
        core = []
        for k in np.flatnonzero(on)[::7]:
            db, ks = 10 * np.log10(S[:, k] + 1e-12), np.arange(int(np.ceil(1500 / f0[k])), int(3500 / f0[k]) + 1)
            step = f[1]
            core.append(np.median([db[int(round(m * f0[k] / step)) - 1:int(round(m * f0[k] / step)) + 2].max() - db[int(round((m + .5) * f0[k] / step))] for m in ks]))
        out.append({"label": sec["label"], "level": 10 * np.log10(np.mean(every[:n][on])), "air": float(np.median(10 * np.log10(high[:n][on] / low[:n][on]))),
                    "core": float(np.median(core)), "sway": float(np.median(sway)) if sway else float("nan")})
    mean = np.mean([r["level"] for r in out])
    return [{**r, "level": r["level"] - mean} for r in out]


def main() -> None:
    from follow_check import voice_path
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--score", default="lead7")
    ap.add_argument("--file", default="", help="v3 の版の、別のファイル (voice.wav など)")
    a = ap.parse_args()
    for name in a.names:
        path = V3 / f"fs_{a.task}" / name / a.file if a.file else voice_path(a.task, name)
        own = V3 / f"fs_{a.task}" / name / "score.json"
        score = json.loads((own if own.exists() else V3 / f"fs_{a.task}" / a.score / "score.json").read_text(encoding="utf-8"))
        print(name)
        for r in study(path, score):
            print(f"   {r['label']:9s} 大きさ {r['level']:+5.1f}  息 {r['air']:6.1f}  芯 {r['core']:5.1f}  揺れ {r['sway']:4.0f}")


if __name__ == "__main__":
    main()
