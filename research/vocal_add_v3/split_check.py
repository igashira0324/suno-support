"""「ボーカル分離」のモデルを、正解の分かる音源 (歌だけの音 + 元の伴奏で作ったミックス) で比べる。GPU を使う。

    server/venv split_check.py ov_xxxxxxxx [--start 70 --seconds 60]

歌い直しの結果 (outputs/vocal_overlay/<ov_…>/resing の mix.wav と vocal.wav) を使う。伴奏の正解 = mix − vocal。
SDR (dB) は高いほど正解に近い (音量の違いは数えない)。
"""
from __future__ import annotations

import argparse
import logging
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "server")]

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402


def sdr(want: np.ndarray, got: np.ndarray) -> float:
    n = min(len(want), len(got))
    want, got = want[:n], got[:n]
    gain = float((want * got).sum() / ((got * got).sum() + 1e-12))         # 分離モデルの中の音量調整は数えない
    return 10 * np.log10((want ** 2).sum() / (((want - gain * got) ** 2).sum() + 1e-12))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--start", type=float, default=70.0)
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--models", nargs="+", default=["roformer_kim_ft2_bleedless", "htdemucs_ft"])
    args = ap.parse_args()
    logging.disable(logging.INFO)
    import separation
    from flash_song import Lease

    folder = ROOT / "outputs/vocal_overlay" / args.task / "resing"
    rate = sf.info(str(folder / "mix.wav")).samplerate
    cut = dict(start=int(args.start * rate), frames=int(args.seconds * rate), always_2d=True, dtype="float32")
    mix, voice = sf.read(str(folder / "mix.wav"), **cut)[0], sf.read(str(folder / "vocal.wav"), **cut)[0]
    with tempfile.TemporaryDirectory(dir=HERE / "work") as tmp, Lease():
        source = Path(tmp) / "song_(vocals in the name)_x.wav"               # 曲名に vocal があっても取り違えないこと
        sf.write(str(source), mix, rate, subtype="PCM_24")
        for model in args.models:
            separation.settings.vocal_separator_model = model
            started = time.time()
            found = separation.split_song(source, Path(tmp) / model)
            a, sr = sf.read(str(found.vocal_path), always_2d=True, dtype="float32")
            b, _ = sf.read(str(found.instrumental_path), always_2d=True, dtype="float32")
            if sr != rate:
                import librosa
                a, b = (librosa.resample(x.T, orig_sr=sr, target_sr=rate).T for x in (a, b))
            print(f"{found.label:42s} 歌 {sdr(voice, a):5.1f} dB  伴奏 {sdr(mix - voice, b):5.1f} dB  {time.time() - started:.0f}s "
                  f"{sorted(p.name for p in (Path(tmp) / model).iterdir())} {found.warnings or ''}", flush=True)


if __name__ == "__main__":
    main()
