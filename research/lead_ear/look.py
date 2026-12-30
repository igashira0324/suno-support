"""学習の前と後の読みを、元の音で比べる (server/venv、CPU)。手で直していない曲でも、どちらの読みが音に近いかが分かる。

  look.py <前> <後> [--only 棚の番号,…]        real_read/<前>/ と real_read/<後>/ を比べる

違っている音ごとに、その高さが元の音に本当に鳴り始めたか (倍音 1〜3 の強さが、直前より 4 dB 以上増えたか) を数える。
違いが、ただの飾りか、旋律の取りちがえかは、最後は耳で決める。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from real import STORE  # noqa: E402

SR, HOP, SIZE = 24000, 240, 2048


def sound(h: str):
    import librosa
    y = np.load(STORE / "real_wave" / f"{h}.npy") / 32768
    return np.abs(librosa.stft(y.astype(np.float32), n_fft=SIZE, hop_length=HOP)) ** 2


def struck(power, note) -> bool:
    """その音が、書かれた時刻に鳴り始めたか"""
    a, _, p = note
    f = 440 * 2 ** ((p - 69) / 12)
    bins = [round(f * h * SIZE / SR) for h in (1, 2, 3)]
    k = int(a * SR / HOP)
    if k < 8 or k + 12 >= power.shape[1]:
        return True
    line = sum(power[max(0, b - 1):b + 2].sum(0) for b in bins if b < power.shape[0] - 2) if bins else 0
    level = 10 * np.log10(line[k - 8:k + 12] + 1e-9)
    return bool(level[7:16].max() - level[:7].min() > 4)


def only_in(a: list, b: list, near: float = 0.06) -> list:
    """a にだけある音 (始まりと高さで比べる)"""
    starts = np.array([n[0] for n in b]) if b else np.zeros(0)
    return [n for n in a if not any(b[k][2] == n[2] for k in np.flatnonzero(np.abs(starts - n[0]) <= near))]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    folder = STORE / "real_read"
    names = sorted(f.stem for f in (folder / args.after).glob("*.json") if (folder / args.before / f.name).exists() and (not args.only or f.stem[:8] in args.only.split(",")))
    print("曲        音の数 前 → 後   前だけの音 (うち鳴り始めている %)   後だけの音 (うち鳴り始めている %)   両方にある音で鳴り始めている %")
    for h in names:
        a, b = (json.loads((folder / n / f"{h}.json").read_text(encoding="utf-8"))["tune"] for n in (args.before, args.after))
        power = sound(h)
        share = lambda notes: 100 * np.mean([struck(power, n) for n in notes]) if notes else float("nan")  # noqa: E731
        lost, new = only_in(a, b), only_in(b, a)
        print(f"{h[:8]}   {len(a):4d} → {len(b):4d}     {len(lost):4d} ({share(lost):3.0f} %)      {len(new):4d} ({share(new):3.0f} %)      {share([n for n in a if n not in lost]):3.0f} %")


if __name__ == "__main__":
    main()
