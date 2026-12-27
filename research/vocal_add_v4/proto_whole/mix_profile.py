"""曲の「仕上がり」を数字にする。分けた歌と伴奏 (split_refs.py・band_pick.py の出力) から測る。CPU。

    server/venv mix_profile.py フォルダ [フォルダ …] [--json 出力]
  フォルダには music.wav・vocals.wav・instrumental.wav がある
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[2] / "server")]
OCT = [(40, 80), (80, 160), (160, 320), (320, 640), (640, 1250), (1250, 2500), (2500, 5000), (5000, 10000), (10000, 16000)]


def loudness(path: Path) -> dict:
    said = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    tail = said[said.rfind("Summary:"):]
    pick = lambda k: float(re.search(k + r":\s*(-?[\d.]+)", tail).group(1))  # noqa: E731
    return {"I": pick("I"), "LRA": pick("LRA"), "peak": pick("Peak")}


def db(x) -> np.ndarray:
    return 10 * np.log10(np.maximum(x, 1e-12))


def study(folder: str) -> dict:
    import librosa
    import soundfile as sf
    folder = Path(folder)
    got = {}
    for k in ("music", "vocals", "instrumental"):
        y, sr = sf.read(str(folder / f"{k}.wav"), dtype="float32", always_2d=True)
        if sr != 48000:
            y = librosa.resample(y.T, orig_sr=sr, target_sr=48000).T
        got[k] = y if y.shape[1] == 2 else np.repeat(y, 2, 1)
    n = min(len(y) for y in got.values())
    got = {k: y[:n] for k, y in got.items()}
    sr, size, hop = 48000, 4096, 2400                                                    # 50 ms ごと
    win, freq = np.hanning(size).astype(np.float32), np.fft.rfftfreq(size, 1 / 48000)
    at = np.arange(0, n - size, hop)
    spec = {}
    for k, y in got.items():
        for ch, x in (("mid", (y[:, 0] + y[:, 1]) / 2), ("side", (y[:, 0] - y[:, 1]) / 2)):
            P = np.empty((len(at), len(OCT)), np.float64)
            for i in range(0, len(at), 512):
                S = np.abs(np.fft.rfft(x[at[i:i + 512, None] + np.arange(size)] * win, axis=1)) ** 2
                P[i:i + 512] = np.stack([S[:, (freq >= a) & (freq < b)].sum(1) for a, b in OCT], 1)
            spec[k, ch] = P
    total = lambda k: spec[k, "mid"] + spec[k, "side"]  # noqa: E731
    f0 = np.load(folder / "vocals.f0.npy") if (folder / "vocals.f0.npy").exists() else None
    v = total("vocals").sum(1)
    voiced = np.ones(len(at), bool) if f0 is None else np.interp((at + size / 2) / sr, np.arange(len(f0)) / 100, (f0 > 0).astype(float)) > 0.5
    sing = voiced & (db(v) > np.percentile(db(v[voiced]), 95) - 22)
    out = {"name": folder.name, **{k: v_ for k, v_ in loudness(folder / "music.wav").items()}}
    out["PLR"] = round(out["peak"] - out["I"], 1)
    band = lambda k, i: db(total(k)[sing][:, i].sum(1).mean())  # noqa: E731
    out["vocal_minus_backing"] = round(float(band("vocals", slice(0, 9)) - band("instrumental", slice(0, 9))), 1)
    out["words_band"] = round(float(band("vocals", slice(5, 7)) - band("instrumental", slice(5, 7))), 1)
    level = db(np.convolve(v, np.ones(3) / 3, "same"))[sing]
    out["vocal_spread"] = round(float(np.percentile(level, 90) - np.percentile(level, 10)), 1)
    out["vocal_width"] = round(float(db(spec["vocals", "side"][sing].sum() / spec["vocals", "mid"][sing].sum())), 1)
    out["backing_width"] = round(float(db(spec["instrumental", "side"][sing][:, 3:].sum() / spec["instrumental", "mid"][sing][:, 3:].sum())), 1)
    # 歌い終わりの響き: 歌が止まってから 0.2〜0.5 秒後の、歌っているときからの落ち方
    ends = [i for i in np.flatnonzero(sing[:-1] & ~sing[1:]) if not voiced[i + 2:i + 12].any() and sing[max(0, i - 6):i].all()]
    tail = [db(v[i + 5:i + 11].mean()) - db(v[max(0, i - 6):i].mean()) for i in ends if i + 11 < len(v)]
    out["tail_db"], out["tails"] = (round(float(np.median(tail)), 1) if tail else None), len(tail)
    mix = total("music").mean(0)
    out["spectrum"] = [round(float(x), 1) for x in db(mix) - db(mix.sum())]
    voice = total("vocals")[sing].mean(0)
    out["voice_spectrum"] = [round(float(x), 1) for x in db(voice) - db(voice.sum())]
    if f0 is not None:                                                                   # 伴奏が、歌と同じ高さの音をどれだけ強く鳴らしているか
        x = got["instrumental"].mean(1)
        hits = []
        for i in np.flatnonzero(sing)[::2]:
            hz = f0[min(len(f0) - 1, int((at[i] + size / 2) / sr * 100))]
            if hz <= 0:
                continue
            P = np.abs(np.fft.rfft(x[at[i]:at[i] + size] * win, size * 4)) ** 2
            f = np.fft.rfftfreq(size * 4, 1 / sr)
            near = lambda c, w: P[np.searchsorted(f, c * 2 ** (-w / 12)):np.searchsorted(f, c * 2 ** (w / 12)) + 1].max()  # noqa: E731
            same = np.mean([db(near(hz * k, 0.4)) for k in (1, 2, 3)])                       # 歌の高さ (とその倍音)
            away = np.mean([db(near(hz * k * 2 ** (s / 12), 0.4)) for k in (1, 2, 3) for s in (-6, -1, 1, 6)])      # ほかの高さ
            hits.append(same - away)
        out["unison"] = round(float(np.mean(hits)), 1)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    with ProcessPoolExecutor(3) as pool:
        rows = list(pool.map(study, a.folders))
    keys = ["I", "PLR", "LRA", "vocal_minus_backing", "words_band", "vocal_spread", "vocal_width", "backing_width", "tail_db", "unison"]
    print(f"{'':26s}" + "".join(f"{k[:12]:>13s}" for k in keys))
    for r in rows:
        print(f"{r['name'][:26]:26s}" + "".join(f"{r.get(k) if r.get(k) is not None else '-':>13}" for k in keys))
    print("曲の音の配分 (dB)  " + " ".join(f"{a_}-{b}" for a_, b in OCT))
    for r in rows:
        print(f"{r['name'][:26]:26s}", " ".join(f"{x:6.1f}" for x in r["spectrum"]), "| 歌", " ".join(f"{x:6.1f}" for x in r["voice_spectrum"]))
    if a.json:
        a.json.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
