"""曲全体の高さ (キー) を変えた伴奏を作る。速さと長さは変わらない。CPU だけ、3 分の曲で 20 秒ほど。

    server/venv song_key.py 伴奏.mp3 --steps -6 --out 伴奏_key-6.wav

旋律の音域が広い曲は、そのままの高さだと 1 つのオクターブでは歌いきれず (follow_lead.SAFE)、歌の途中で 1 オクターブ上がったり下がったりする。
キーを変えて全部の音が声の音域に入るなら、旋律の形を変えずに歌える。suggest は、歌う所の主旋律から、そういうキーを探す。
もとの伴奏の採譜がもうあれば、同じだけずらしたものを、新しい伴奏の採譜にする (歌う位置を確かめたときと、作るときで、旋律の読み方が変わらない)。
歌は、いつも ラ = 440 Hz の目盛りで歌う。伴奏の基準がそこからずれていれば (生のピアノの録音など。曲 10 は 17 セント高い)、キーを変えるついでにそろえる。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.append(str(HERE))
WAYS = (-36, -24, -12, 0, 12)                    # 歌は、主旋律から何オクターブ移してもよい。だから、変えるキーは上下 6 半音までで足りる
MOST = 6
NEED, FINE = 0.05, 0.01                          # いまのキーで声の音域から出る時間が NEED より多く、変えれば FINE 以下になるときだけ勧める
WARMUP = 0.4                                     # 区間の少し前から歌い始めることがある (秒)
AGREE = 0.08                                     # 基準のずれは、曲の 3 か所で測る。この幅 (半音) にそろわなければ、音程のはっきりしない音とみて使わない
NOTE = {name: k for k, names in enumerate(("C B#", "C# Db", "D", "D# Eb", "E Fb", "F E#", "F# Gb", "G", "G# Ab", "A", "A# Bb", "B Cb")) for name in names.split()}
MAJOR, MINOR = "C Db D Eb E F F# G Ab A Bb B".split(), "C C# D Eb E F F# G G# A Bb B".split()      # 調号の少ないほうの書き方


# ── どのキーなら歌えるか ─────────────────────────────────────────────────

def unfit(notes: Sequence[Tuple[float, int]], steps: int) -> Tuple[float, float]:
    """notes = [(長さ, 高さ), …] を steps 半音ずらして、いちばん楽なオクターブで歌うとき。(声の音域から出る時間の割合, そのときの高さのまん中)"""
    from follow_lead import SAFE, strain
    length, pitch = (np.array(x, dtype=float) for x in zip(*notes))
    way = min(WAYS, key=lambda w: sum(d * strain(int(p) + steps + w) for d, p in notes))
    sung = pitch + steps + way
    order = np.argsort(sung)
    middle = sung[order][np.searchsorted(np.cumsum(length[order]), length.sum() / 2)]
    return float(length[(sung < SAFE[0]) | (sung > SAFE[1])].sum() / length.sum()), float(middle)


def suggest(lead: Sequence[Tuple[float, float, int]], spans: Sequence[Tuple[float, float]]) -> Optional[dict]:
    """lead = 主旋律 [(始まり秒, 終わり秒, 高さ), …]、spans = 歌う区間 [(始まり, 終わり), …]。勧めるキーが無ければ (いまのままで歌える、変えても入りきらない) None。
    いくつかのキーで歌えるときは、サビが沈まないように、いちばん高く歌えるものにする。"""
    notes = [(b - a, p) for a, b, p in lead if b > a and any(s - WARMUP <= a < e for s, e in spans)]
    if len(notes) < 10:
        return None
    now = unfit(notes, 0)[0]
    if now <= NEED:
        return None
    good = [(middle, -abs(s), -s) for s in range(-MOST, MOST + 1) if s for out, middle in [unfit(notes, s)] if out <= FINE]
    return {"steps": -max(good)[2], "now": round(now, 3)} if good else None


# ── 伴奏と採譜をずらす ───────────────────────────────────────────────────

def load(audio: Path) -> Tuple[np.ndarray, int]:
    import soundfile as sf
    try:
        y, rate = sf.read(str(audio), dtype="float32", always_2d=True)
        return np.ascontiguousarray(y.T), rate
    except sf.LibsndfileError:                                                          # M4A など
        import librosa
        y, rate = librosa.load(str(audio), sr=None, mono=False)
        return np.atleast_2d(y).astype(np.float32), int(rate)


def tuning(y: np.ndarray, rate: int) -> float:
    """音の高さの基準が、ラ = 440 Hz の目盛りからどれだけずれているか (半音、±0.5)。測れなければ 0。"""
    return heard(y, rate) or 0.0


def heard(y: np.ndarray, rate: int) -> Optional[float]:
    """tuning と同じ。はっきり決まらなければ None (ぴったり 0 と区別する)。"""
    import librosa
    y = librosa.resample(y.mean(0), orig_sr=rate, target_sr=22050)
    found = np.array([librosa.estimate_tuning(y=part, sr=22050, n_fft=8192, resolution=0.01) for part in np.array_split(y, 3)])
    found -= np.round(found - found[0])                                                 # +0.49 と -0.49 は、となりどうし
    middle = float(np.median(found))
    return middle if float(np.abs(found - middle).max()) < AGREE else None


def move(audio: Path, steps: int, out: Path) -> float:
    """audio を steps 半音ずらした写しを out に作る。基準のずれも直し、直す前のずれ (半音) を返す。
    high_quality (Rubber Band の新しい方式) は使わない。ピアノで 9〜20 ms 早く鳴り、歌と拍がずれる。前からの方式は 0〜3 ms で、音の濁りも同じか少ない (2026-12-27)。"""
    import soundfile as sf
    from pedalboard import time_stretch
    y, rate = load(audio)
    off = tuning(y, rate)
    moved = time_stretch(y, rate, pitch_shift_in_semitones=steps - off, high_quality=False)
    moved = moved * np.float32(min(1.0, 0.98 / max(1e-9, float(np.abs(moved).max()))))
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.stem + "_part.wav")
    sf.write(str(part), moved.T, rate, subtype="PCM_24")
    part.replace(out)
    return off


def renamed(label: str, steps: int) -> str:
    """和音や調の名前 (D:min7/b3・D:minor・N) を steps 半音ずらしたもの。"""
    root, colon, kind = label.partition(":")
    root, slash, under = root.partition("/")
    if root not in NOTE:
        return label
    return (MINOR if kind.startswith("min") else MAJOR)[(NOTE[root] + steps) % 12] + slash + under + colon + kind


def heard_again(audio: Path, steps: int, out: Path) -> bool:
    """audio の採譜がもうあれば、steps 半音ずらしたものを、out の採譜にする。"""
    from hear import lead_heard
    was, now = lead_heard(audio), lead_heard(out)
    if not was.exists() or now.exists():
        return now.exists()
    part = now.parent.with_name(now.parent.name + "_part")
    part.mkdir(parents=True, exist_ok=True)
    for path in was.parent.glob("*.lab"):
        rows = [r.split("\t") for r in path.read_text(encoding="utf-8").splitlines()]
        if path.stem.startswith("melody"):
            rows = [[r[0], r[1], str(int(float(r[2])) + steps), *r[3:]] if len(r) > 2 else r for r in rows]
        elif path.stem in ("chord", "key"):
            rows = [[*r[:2], renamed(r[2], steps), *r[3:]] if len(r) > 2 else r for r in rows]
        (part / path.name).write_text("".join("\t".join(r) + "\n" for r in rows), encoding="utf-8")
    part.rename(now.parent)
    return True


def main(given: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("audio", type=Path)
    ap.add_argument("--steps", type=int, required=True, help="半音の数。負なら低く")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(given)
    began = time.time()
    off = move(a.audio, a.steps, a.out)
    print(f"{a.out.name}: {a.steps:+d} 半音 (基準のずれ {100 * off:+.0f} セントも直しました){'、採譜も同じだけずらしました' if heard_again(a.audio, a.steps, a.out) else ''} ({time.time() - began:.0f} 秒)")


if __name__ == "__main__":
    main()
