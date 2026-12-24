"""できあがっている曲では、歌が伴奏よりどれだけ大きいか。歌付与の「標準の音量」と声の音作りを決めるための測定。GPU を使う。

    server/venv mix_levels.py 曲1.mp3 曲2.mp3 … [--seconds 45]

曲の真ん中あたりを切り出して歌と伴奏に分け、歌っているフレームだけで大きさの差 (dB) を測る。
歌の無い曲は、歌っているフレームの割合が小さいので分かる。
「色」は、声そのものの帯域ごとの大きさ (60〜16000 Hz 全体との差, dB): 200〜500 / 500〜1000 / 1000〜4000 / 4000〜10000 Hz。

2026-12-24 の結果 (仕上がった 7 曲): 歌 − 伴奏の中央値は A 特性 +6.9 dB、60〜16k -1.6 dB、1〜4k +8.2 dB。
伴奏に手を付けない歌付与では、60〜16k で +3 dB (VOICE_LEVEL_DB) にすると、A 特性で +6〜8 dB になり、これとそろう。
声の色の中央値は [-5.5, -4.8, -4.4, -12.6] (10〜90% は [-8.1〜-4.7, -7.0〜-3.6, -7.3〜-3.5, -15.8〜-11.1])。Flash の歌は
低めが 1〜3 dB 厚く、1〜4 kHz が 3〜4 dB 薄い ([-4.1, -4.3, -7.5, -13.8] と [-2.8, -5.2, -8.9, -15.1])。この中央値へ寄せる EQ (差の 7 割、
最大 4 dB) も試したが、ミックスの中での歌詞の聞き取りは変わらなかった (small のかなの誤り、3 本の平均 7.1% → 6.9%) ので入れていない。
"""
from __future__ import annotations

import argparse
import logging
import sys
import tempfile
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "server")]

import numpy as np  # noqa: E402


COLOR = ((200, 500), (500, 1000), (1000, 4000), (4000, 10000))


def levels(voice: np.ndarray, backing: np.ndarray, sr: int) -> dict:
    """モノラルの歌と伴奏。差は 3 通り: 聞こえの重み (A 特性)、60〜16000 Hz、1〜4 kHz。"""
    import librosa
    f = librosa.fft_frequencies(sr=sr, n_fft=2048)
    V, B = (np.abs(librosa.stft(x, n_fft=2048, hop_length=1024)) ** 2 for x in (voice, backing))
    a = 10 ** (librosa.A_weighting(f) / 10)
    weights = {"A": a, "60-16k": ((f >= 60) & (f < 16000)) * 1.0, "1-4k": ((f >= 1000) & (f < 4000)) * 1.0}
    loud, under = (V * a[:, None]).sum(0), (B * a[:, None]).sum(0)
    on = (loud > np.percentile(loud, 95) * 1e-2) & (loud > np.percentile(under, 50) * 1e-2)      # 分離の残りかすは歌とみなさない
    out = {k: 10 * np.log10((V * w[:, None]).sum(0)[on].mean() / (B * w[:, None]).sum(0)[on].mean()) if on.any() else np.nan for k, w in weights.items()}
    mean = V[:, on].mean(1) if on.any() else np.ones(len(f))
    color = [10 * np.log10(mean[(f >= lo) & (f < hi)].sum() / mean[(f >= 60) & (f < 16000)].sum()) for lo, hi in COLOR]
    return {**{k: round(float(v), 1) for k, v in out.items()}, "singing": round(float(on.mean()), 2), "color": [round(float(c), 1) for c in color]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("songs", nargs="+", type=Path)
    ap.add_argument("--seconds", type=float, default=45.0)
    args = ap.parse_args()
    logging.disable(logging.INFO)
    import librosa
    import soundfile as sf
    import separation
    from flash_song import Lease
    rows = []
    with tempfile.TemporaryDirectory(dir=HERE / "work") as tmp, Lease():
        for k, song in enumerate(args.songs):
            whole = librosa.get_duration(path=str(song))
            y, sr = librosa.load(str(song), sr=44100, mono=False, offset=max(0.0, whole * 0.4 - 5), duration=args.seconds)
            source = Path(tmp) / f"part{k}.wav"
            sf.write(str(source), np.atleast_2d(y).T, sr, subtype="PCM_24")
            found = separation.split_song(source, Path(tmp) / str(k))
            parts = [librosa.load(str(p), sr=44100, mono=True)[0] for p in (found.vocal_path, found.instrumental_path)]
            rows.append(levels(*parts, 44100))
            print(f"{song.stem[:36]:38s} {whole:4.0f}s  歌 − 伴奏: A 特性 {rows[-1]['A']:5.1f}  60-16k {rows[-1]['60-16k']:5.1f}  1-4k {rows[-1]['1-4k']:5.1f}  歌っている割合 {rows[-1]['singing']}  色 {rows[-1]['color']}", flush=True)
    sung = [r for r in rows if r["singing"] > 0.3 and r["A"] > -15]
    for k in ("A", "60-16k", "1-4k"):
        x = np.array([r[k] for r in sung])
        print(f"{k:7s} 歌のある {len(x)} 曲: 中央値 {np.median(x):.1f} dB, 10-90% {np.percentile(x, 10):.1f}〜{np.percentile(x, 90):.1f}, 標準偏差 {x.std():.1f}")
    color = np.array([r["color"] for r in sung])
    print("声の色  中央値", np.round(np.median(color, axis=0), 1), "10%", np.round(np.percentile(color, 10, axis=0), 1), "90%", np.round(np.percentile(color, 90, axis=0), 1))


if __name__ == "__main__":
    main()
