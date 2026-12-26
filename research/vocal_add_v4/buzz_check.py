"""声の高い成分が、倍音だけでできすぎていないか (ブザーのような、機械っぽい響き) を測る。CPU だけ。

    server/venv buzz_check.py 歌.wav [歌.wav …]
    server/venv buzz_check.py --task ov_xxxxxxxx 名前 [名前 …]

高さが落ち着いている所で、倍音の上 (k × 基音) と、倍音のあいだ ((k + 0.5) × 基音) の強さの差 (dB) を、帯ごとに出す。
人の歌では、上の帯ほど息の音が混ざって差が小さくなる。合成の声は、上の帯でも差が大きいままになりやすい。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
BANDS = ((300, 1500), (1500, 3500), (3500, 6000), (6000, 9000), (9000, 12000))
SIZE = 4096                                      # 44.1 kHz で 93 ms


def frames(path: Path, limit: float = 90.0):
    """高さの落ち着いた所ごとの (秒, 大きさ dB, {帯: 倍音とそのあいだの差 dB})。"""
    import librosa
    from f0_track import track
    hz, rate = track(path)
    y, sr = librosa.load(str(path), sr=44100, mono=True)
    n = min(len(hz), int(len(y) / sr * rate))
    hz = hz[:n]
    calm = np.zeros(n, bool)
    for k in range(5, n - 5):
        x = hz[k - 5:k + 6]
        calm[k] = x.min() > 0 and 1200 * np.log2(x.max() / x.min()) < 35       # 前後 50 ms で 35 セント以内
    at = np.flatnonzero(calm)[::2]
    at = at[:: max(1, len(at) // int(limit * 20))]
    window, out = np.hanning(SIZE), {b: [] for b in BANDS}
    level, when = [], []
    for k in at:
        c = int(k / rate * sr)
        if c < SIZE // 2 or c + SIZE // 2 > len(y):
            continue
        S = np.abs(np.fft.rfft(y[c - SIZE // 2:c + SIZE // 2] * window, SIZE * 2)) + 1e-9
        db, step, f = 20 * np.log10(S), sr / (SIZE * 2), hz[k]
        # RMVPE の高さの細かいずれを、低い倍音で合わせ直す
        near = np.linspace(f * 0.985, f * 1.015, 31)
        high = near[:, None] * np.arange(1, 16)                               # 高さの候補 × 倍音
        f = near[np.argmax(np.where(high < 6000, db[np.minimum(np.rint(high / step).astype(int), SIZE)], 0).sum(1))]
        when.append(k / rate)
        level.append(20 * np.log10(np.sqrt(np.mean(y[c - 512:c + 512] ** 2)) + 1e-9))
        for lo, hi in BANDS:
            ks = np.arange(int(np.ceil(lo / f)), int(hi / f) + 1)
            on = db[np.rint(ks * f / step).astype(int)[:, None] + np.arange(-2, 3)].max(1)
            off = np.sort(db[np.rint((ks + 0.5) * f / step).astype(int)[:, None] + np.arange(-3, 4)], axis=1)[:, 3]      # 7 つのまん中
            out[(lo, hi)].append(np.median(on - off))
    return np.array(when), np.array(level), {b: np.array(v) for b, v in out.items()}


def study(path: Path, limit: float = 90.0) -> dict:
    _, level, out = frames(path, limit)
    keep = level > np.percentile(level, 95) - 20
    return {b: float(np.median(v[keep])) for b, v in out.items()} | {"frames": int(keep.sum())}


def by_line(path: Path, lines: dict, soft: float = 15.0) -> dict:
    """行ごとに、6〜9 kHz の差が soft dB をどれだけ超えたか (10 dB で 1)。落ち着いた所の少ない行は 0。"""
    when, _, gap = frames(path, 45.0)
    inside = {i: gap[(6000, 9000)][(when >= ns[0]["start"]) & (when <= ns[-1]["end"])] for i, ns in lines.items()}
    return {i: max(0.0, float(np.median(x)) - soft) / 10 if len(x) >= 5 else 0.0 for i, x in inside.items()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task")
    ap.add_argument("names", nargs="+")
    a = ap.parse_args()
    print(f"{'':30s}" + "".join(f"{lo / 1000:g}〜{hi / 1000:g} kHz".rjust(13) for lo, hi in BANDS))
    for name in a.names:
        path = Path(name)
        if a.task:
            from follow_check import voice_path
            path = voice_path(a.task, name)
        else:
            name = path.parent.name + "/" + path.stem
        r = study(path)
        print(f"{name:30s}" + "".join(f"{r[b]:12.1f} " for b in BANDS) + f"  ({r['frames']} コマ)", flush=True)


if __name__ == "__main__":
    main()
