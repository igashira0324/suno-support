"""歌だけの音から、人らしい歌い回しがどれだけあるかを測る。楽譜は要らないので、別の曲の歌とも比べられる。

    server/venv expression_check.py 歌.wav [歌.wav …]
    server/venv expression_check.py --task ov_xxxxxxxx 名前 [名前 …]        名前は v4 か v3 の版

  ビブラート  0.4 秒以上のばした音の後ろ 6 割で、4〜8 Hz の揺れの幅 (片側、セント) の中央値と、15 セント以上揺れている音の割合、速さ
  しゃくり    休みや子音のあとの声の出だしが、落ち着く高さより 40 セント以上低い割合と、その深さ
  フォール    休みの前の声の終わりが、60 セント以上下がる割合
  こぶし      音と音のあいだで、行き先を 40 セント以上越えてから戻る・飾りが入る割合
  音の強弱    声の出ている所だけの、音量の幅 (dB、10〜90 %)。1 フレーズの中と、曲全体
  息          フレーズの前に息の音がある割合
  かすれ      声の中の息の成分 (dB)。0 に近いほど、息まじりの声
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
HOP = 0.01                                       # 秒


def runs(on: np.ndarray, least: int = 1) -> list:
    """True が続く所 [(始まり, 終わり), …]。"""
    edge = np.flatnonzero(np.diff(np.r_[0, on.astype(int), 0]))
    return [(a, b) for a, b in zip(edge[::2], edge[1::2]) if b - a >= least]


def smooth(x: np.ndarray, n: int) -> np.ndarray:
    pad = np.pad(x, (n // 2, n - 1 - n // 2), "edge")
    return np.convolve(pad, np.ones(n) / n, "valid")


def notes_in(pitch: np.ndarray) -> list:
    """声の続いている 1 区間 (半音) を、落ち着いている高さごとに分ける [(始まり, 終わり, 高さ)]。揺れ (ビブラート) では分けない。"""
    flat = smooth(pitch, 17) if len(pitch) >= 17 else np.full(len(pitch), np.median(pitch))
    out, a = [], 0
    for k in range(1, len(flat) + 1):
        if k == len(flat) or abs(flat[k] - np.median(flat[a:k])) > 0.6:
            if k - a >= 10:
                out.append((a, k, float(np.median(flat[a:k]))))
            a = k
    return out


def wobble(x: np.ndarray) -> tuple:
    """(揺れの幅 (片側、セント), 速さ Hz)。x は半音。"""
    x = 100 * (x - np.polyval(np.polyfit(np.arange(len(x)), x, 1), np.arange(len(x))))
    n = 512
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x)), n)) * 4 / len(x)
    f = np.fft.rfftfreq(n, HOP)
    band = (f >= 4) & (f <= 8)
    k = int(np.argmax(np.where(band, spectrum, 0)))
    return float(spectrum[k]), float(f[k])


def study(path: Path) -> dict:
    import librosa
    from f0_track import track
    hz, _ = track(path)
    y, sr = librosa.load(str(path), sr=24000, mono=True)                       # 1 コマをちょうど 10 ms にする (22050 だと 0.23 % ずつずれる)
    hop = int(sr * HOP)
    n = min(len(hz), len(y) // hop)
    hz, frames = hz[:n], np.pad(y, (hop, hop))
    loud = 10 * np.log10(np.convolve(frames ** 2, np.ones(3 * hop) / (3 * hop), "same")[hop: hop + n * hop: hop] + 1e-10)
    top = np.percentile(loud[hz > 0], 95)
    live = (hz > 0) & (loud > top - 35)
    pitch = np.where(live, 69 + 12 * np.log2(np.maximum(hz, 1) / 440), np.nan)
    held, scoops, falls, turns, ranges, breaths = [], [], [], [], [], []
    spans = runs(live, 8)
    for i, (a, b) in enumerate(spans):
        x = pitch[a:b]
        notes = notes_in(x)
        if not notes:
            continue
        for u, v, p in notes:
            if v - u >= 40:
                held.append(wobble(x[u + int(0.4 * (v - u)):v]))
        u, v, p = notes[0]
        if u <= 12:
            scoops.append(100 * (np.median(x[1:4]) - np.median(x[u + 8:v]) if v - u > 12 else 0.0))
        after = spans[i + 1][0] - b if i + 1 < len(spans) else 999
        if after >= 15:
            u, v, p = notes[-1]
            falls.append(100 * (np.median(x[-4:-1]) - p))
        for (u0, v0, p0), (u1, v1, p1) in zip(notes, notes[1:]):
            around = x[max(0, u1 - 6): u1 + 14]
            way = np.sign(p1 - p0) or 1
            turns.append(100 * float(np.max(way * (around - p1))))
    joined = live.copy()                                                      # 0.25 秒までの途切れは、同じフレーズ
    for a, b in runs(~live):
        if b - a < 25 and a > 0 and b < n:
            joined[a:b] = True
    phrases = runs(joined, 60)
    for k, (a, b) in enumerate(phrases):
        v = smooth(loud, 5)[a:b][live[a:b]]
        ranges.append(np.percentile(v, 90) - np.percentile(v, 10))
        before = loud[max(0, a - 45): max(1, a - 4)]
        if k and a - phrases[k - 1][1] >= 25 and len(before):
            breaths.append(bool(np.sort(before)[-12:].mean() > top - 42))
    S = np.abs(librosa.stft(y, n_fft=1024, hop_length=hop))[:, :n] ** 2       # 声の中の息: 倍音の谷の深さ (3〜7 kHz) と、低い帯との差
    f = librosa.fft_frequencies(sr=sr, n_fft=1024)
    high, low = 10 * np.log10(S[(f > 4000) & (f < 9000)].sum(0) + 1e-10), 10 * np.log10(S[(f > 150) & (f < 3500)].sum(0) + 1e-10)
    held = np.array(held) if held else np.zeros((1, 2))
    scoops, falls, turns = np.array(scoops), np.array(falls), np.array(turns)
    return {"vib_cents": float(np.median(held[:, 0])), "vib_share": float((held[:, 0] >= 15).mean()), "vib_hz": float(np.median(held[held[:, 0] >= 15, 1])) if (held[:, 0] >= 15).any() else 0.0,
            "held": len(held), "scoop_share": float((scoops <= -40).mean()), "scoop_cents": float(np.median(scoops[scoops <= -40])) if (scoops <= -40).any() else 0.0,
            "fall_share": float((falls <= -60).mean()) if len(falls) else 0.0, "turn_share": float((turns >= 40).mean()) if len(turns) else 0.0,
            "phrase_db": float(np.median(ranges)), "song_db": float(np.percentile(loud[live], 90) - np.percentile(loud[live], 10)),
            "breath": float(np.mean(breaths)) if breaths else 0.0, "air_db": float(np.median((high - low)[live[:S.shape[1]]])), "seconds": float(live.sum() * HOP)}


def show(name: str, r: dict) -> str:
    return (f"{name:30s} ビブラート {r['vib_cents']:4.0f} セント・{r['vib_share']:4.0%} ({r['vib_hz']:.1f} Hz)  しゃくり {r['scoop_share']:4.0%} ({r['scoop_cents']:+.0f})  フォール {r['fall_share']:4.0%}  "
            f"こぶし {r['turn_share']:4.0%}  強弱 {r['phrase_db']:4.1f} / {r['song_db']:4.1f} dB  息 {r['breath']:4.0%}  かすれ {r['air_db']:.0f} dB  声 {r['seconds']:.0f} 秒")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task")
    ap.add_argument("names", nargs="+")
    a = ap.parse_args()
    for name in a.names:
        if a.task:
            from follow_check import voice_path
            path = voice_path(a.task, name)
        else:
            path, name = Path(name), Path(name).parent.name + "/" + Path(name).stem
        print(show(name, study(path)), flush=True)


if __name__ == "__main__":
    main()
