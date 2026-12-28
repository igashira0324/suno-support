"""歌の 6 kHz から上だけを、同じ歌をもう一度声の変換に通したものと取り替える (試作。利用者が「いま」の仕上げを選んだので、工程には入れない。2026-12-28)。

    server/venv top_band.py <曲> best_pro_flow_e --who pro --out top_pro_flow_e        2 分 (変換は GPU、取り替えは CPU)
    server/venv balance.py <曲> mix --score lead_flow --voice top_pro_flow_e --choir flow --out song_v6_pro_top --phrase 0.3

ACE-Step は、音をいちど圧縮してから戻す。そのとき、高い帯の息の音が落ちて倍音だけが残り、機械っぽい響きになる
(圧縮して戻すだけで、buzz_check.py の 6〜9 kHz が 11 → 18 dB。歌い直しの設定を変えても直らない)。
声の変換は、この圧縮を通らないので、息の音が残る。ただし、声を丸ごと替えると言葉が崩れる (誤り 2 → 7 %)。
言葉の手がかりの少ない 6 kHz から上だけを替えると、言葉も旋律もそのままで、18 → 11 dB になる。4.5 kHz から替えると、言葉が少し悪くなる。
大きさは、替える前の高い帯に合わせる (子音の強さを変えない)。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = HERE.parent / "vocal_add_v3"
CROSS = 6000.0                                   # Hz
WINDOW, MOST = 0.05, 9.0                         # 大きさを合わせる刻み (秒) と、持ち上げる上限 (dB)


def loudness(x: np.ndarray, size: int) -> np.ndarray:
    """(サンプル, チャンネル) → サンプルごとの大きさ。"""
    w = np.hanning(size + 2)[1:-1]
    return np.sqrt(np.convolve((x ** 2).mean(1), w / w.sum(), "same") + 1e-14)


def swap(now: np.ndarray, other: np.ndarray, sr: int, cross: float = CROSS) -> np.ndarray:
    """now の cross Hz から上を other に替える。どちらも (サンプル, チャンネル) で、同じ時刻に同じ言葉を歌っているもの。"""
    from scipy.signal import butter, sosfiltfilt
    n = min(len(now), len(other))
    now, other = now[:n].astype(np.float64), other[:n].astype(np.float64)
    if other.shape[1] != now.shape[1]:
        other = np.repeat(other.mean(1, keepdims=True), now.shape[1], axis=1)
    above = butter(4, cross, "highpass", fs=sr, output="sos")
    old, new = (sosfiltfilt(above, x, axis=0) for x in (now, other))          # 前後にかけるので、時刻はずれない
    size = int(WINDOW * sr)
    gain = np.minimum(loudness(old, size) / loudness(new, size), 10 ** (MOST / 20))
    return now - old + new * gain[:, None]


def converted(task: str, name: str, who: str) -> Path:
    """name の歌を、もう一度声の変換に通す。返すのは、変換した歌の WAV。"""
    work = V3 / "work" / f"fs_{task}"
    made = json.loads((HERE / "work" / task / name / "job.json").read_text(encoding="utf-8"))
    before, after = work / f"top_{name}_before", work / f"top_{name}_after"
    before.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / "work" / task / name / "render.wav", before / "vocal.wav")
    shutil.copyfile(work / made["voice"] / "score.json", before / "score.json")
    like = ROOT / "diffsinger" / "voices" / f"{'lead' if who == 'standard' else who}.wav"
    subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore", str(V3 / "voice_swap.py"), task, "--of", before.name, "--like", str(like), "--out", after.name], check=True)
    return after / "vocal.wav"


def main() -> None:
    import soundfile as sf
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("voice", help="行ごとに選んだあとの歌 (best_…)")
    ap.add_argument("--who", default="standard", help="声の見本の名前")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cross", type=float, default=CROSS)
    a = ap.parse_args()
    base = HERE / "work" / a.task
    now, sr = sf.read(str(base / a.voice / "render.wav"), always_2d=True)
    other, rate = sf.read(str(converted(a.task, a.voice, a.who)), always_2d=True)
    if rate != sr:
        import librosa
        other = librosa.resample(other.T, orig_sr=rate, target_sr=sr).T
    into = base / a.out
    into.mkdir(exist_ok=True)
    sf.write(str(into / "render.wav"), swap(now, other, sr, a.cross), sr, subtype="PCM_24")
    shutil.copyfile(base / a.voice / "job.json", into / "job.json")              # どのテイクから選んだかは同じ。重ねる声を選ぶのに使う
    for step in ("before", "after"):
        shutil.rmtree(V3 / "work" / f"fs_{a.task}" / f"top_{a.voice}_{step}")
    subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore", str(HERE / "judge.py"), a.task, a.out, "--words", "--no-like", "--models", "large-v3-turbo", "small"], check=True)
    subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore", str(HERE / "buzz_check.py"), "--task", a.task, a.voice, a.out], check=True)


if __name__ == "__main__":
    main()
