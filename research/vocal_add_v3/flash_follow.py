"""ACE Music Flash が、自分に渡された楽譜 (ABC) のとおりに歌うかを測る。

    python flash_follow.py <outputs/acemusic/ID> <分離した歌.wav>

楽譜どおりの音程・時刻で歌うなら、伴奏に合わせて書いた楽譜を歌わせ、歌だけを取り出して元の伴奏に重ねられる。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]

import librosa  # noqa: E402

import flash_lm as F  # noqa: E402
import song_map as sm  # noqa: E402
from beats import track  # noqa: E402

SR, HOP = 22050, 256


def main() -> None:
    folder, vocal = Path(sys.argv[1]), sys.argv[2]
    events = [json.loads(ln) for ln in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    abc = [e["text"] for e in events if e["event"] == "abc"][-1]
    meta = next(e["metadata"] for e in events if e["event"] == "metadata")
    head = dict(ln.split(":", 1) for ln in abc.splitlines() if len(ln) > 1 and ln[1] == ":")
    bpm = float(head["Q"].split("=")[1])
    notes = F.read_voice(abc, "Vocal", head["K"].strip())
    unit = 60.0 / bpm / 4
    print(f"plan {meta.get('bpm')} BPM {meta.get('keyscale', meta.get('key', ''))}, score Q={bpm} K={head['K'].strip()}, "
          f"{len(notes)} notes to {notes[-1][0] / 16:.1f} bars = {(notes[-1][0] + notes[-1][1]) * unit:.1f} s")

    mix, _ = librosa.load(str(folder / "music.wav"), sr=sm.SR, mono=True)
    pulse = track(mix, sm.SR)
    if pulse is None:
        raise SystemExit("拍が取れません")
    grid, clear = pulse.beats, pulse.clear
    print(f"music {len(mix) / sm.SR:.1f} s, measured {60 * (len(grid) - 1) / (grid[-1] - grid[0]):.2f} BPM (clear {clear:.2f}), first beats {np.round(grid[:3], 3)}")

    y, _ = librosa.load(vocal, sr=SR, mono=True)
    f0, voiced, _ = librosa.pyin(y, fmin=110, fmax=1200, sr=SR, hop_length=HOP, frame_length=2048)
    midi = np.where(voiced, librosa.hz_to_midi(np.nan_to_num(f0, nan=440.0)), np.nan)
    at = np.arange(len(midi)) * HOP / SR
    level = librosa.feature.rms(y=y, frame_length=1024, hop_length=HOP)[0][:len(midi)]
    midi[level < 0.08 * np.percentile(level, 95)] = np.nan

    def target(offset: float, stretch: float, t: np.ndarray) -> np.ndarray:
        out = np.full(len(t), np.nan)
        for s, n, p in notes:
            a, b = offset + s * unit * stretch, offset + (s + n) * unit * stretch
            out[(t >= a) & (t < b)] = p
        return out

    def agree(want: np.ndarray, sung: np.ndarray) -> float:
        both = ~np.isnan(want) & ~np.isnan(sung)
        if both.sum() < 20:
            return 0.0
        return float((np.abs((sung[both] - want[both] + 6) % 12 - 6) < 0.6).sum() / (~np.isnan(want)).sum())

    tries = [(agree(target(o, st, at), midi), o, st) for st in (0.99, 0.995, 1.0, 1.005, 1.01) for o in np.arange(-2.0, 4.0, 0.03)]
    score, offset, stretch = max(tries)
    others = sorted(s for s, o, st in tries if abs(o - offset) > 0.4)
    want = target(offset, stretch, at)
    both = ~np.isnan(want) & ~np.isnan(midi)
    gap = midi[both] - want[both]
    print(f"best offset {offset:+.2f} s, stretch {stretch}: {score:.2f} of the written time is sung at the written pitch class "
          f"(other offsets: median {np.median(others):.2f}, best {others[-1]:.2f}); sung − written {np.median(gap):+.1f} semitones; "
          f"written time with a voice {both.sum() / (~np.isnan(want)).sum():.2f}")

    # 音符ごと: 音程と、始まりの時刻
    hits, late = [], []
    for s, n, p in notes:
        a, b = offset + s * unit * stretch, offset + (s + n) * unit * stretch
        inside = midi[(at >= a + 0.03) & (at < b)]
        inside = inside[~np.isnan(inside)]
        if len(inside) < 3:
            hits.append(None)
            continue
        hits.append(bool(abs((np.median(inside) - p + 6) % 12 - 6) < 0.6))
        near = [(agree(np.where((at >= a + d) & (at < b + d), p, np.nan), midi), -abs(d), d) for d in np.arange(-0.2, 0.21, 0.02)]
        if hits[-1] and n >= 2:
            top = [d for q, _, d in near if q >= max(near)[0] - 1e-9]
            late.append(float(np.median(top)))
    known = [h for h in hits if h is not None]
    print(f"notes: {len(known)} of {len(notes)} have a clear pitch, {np.mean(known):.2f} of them are the written note; "
          f"shift per note: median {np.median(late) * 1000:+.0f} ms, 10–90% {np.percentile(late, 10) * 1000:+.0f}…{np.percentile(late, 90) * 1000:+.0f} ms")


if __name__ == "__main__":
    main()
