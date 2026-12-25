"""歌声合成で歌った版 B の声だけを、Flash が歌った版 A の声質に変える (Seed-VC、GPU)。旋律・言葉・タイミングは B のまま。

    server/venv voice_swap.py ov_xxxxxxxx [--of ds_compose] [--like pick] [--out vc_compose] [--steps 50] [--remix]

言葉は B の方がはっきりし、声の自然さは A の方が上なので、両方の良い所を取れるかを試す。
お手本の声は、--like に WAV を渡せばそれを、版の名前を渡せば、その版のうち 2 つの聞き取りモデルのどちらでも誤りの無かった行をつないで 12 秒ほどにする
(Seed-VC は歌とお手本を合わせて 30 秒ずつ処理するので、お手本が長いほど、一度に見える歌が短くなる)。
BREAK 秒より長い休みは変換に渡さず、あとで無音として戻す (変換は 1.2 秒の声に 1 秒ほどかかるので、歌の少ないコーラスほど早く済む)。
出力: work/fs_<ov_…>/<out>/{like.wav, short.wav, kept.json, voice.wav, vocal.wav, mix.wav, score.json}。言葉は flash_words.py で測る。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import List, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "server"), str(HERE)]

import numpy as np  # noqa: E402

LIKE_SECONDS = 12.0
REST_DB = 50.0                    # いちばん大きい所よりこれだけ小さければ、黙っているとみる
LEAD, TAIL = 0.08, 0.3            # 歌う前と後に残す秒数 (息継ぎと余韻)
BREAK, MARGIN = 2.0, 0.4          # これより長く黙っている所は、変換に渡さない。前後に残す秒数


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def lines_of(score: dict) -> List[Tuple[int, float, float]]:
    found = defaultdict(list)
    for sec in score["sections"]:
        for n in sec["notes"]:
            found[n["line"]].append(n)
    return sorted((lid, min(n["start"] for n in ns), max(n["end"] for n in ns)) for lid, ns in found.items())


def clear_lines(folder: Path) -> np.ndarray:
    """お手本: 2 つのモデルがどちらも歌詞どおりに聞き取った行を、曲全体から広く選んでつなぐ。(歌, 48 kHz)"""
    import soundfile as sf
    words = read(folder / "words.json")
    wrong = defaultdict(int)
    for model in ("large-v3-turbo", "small"):
        for row in words[model]["lines"]:
            wrong[row["line"]] += row["err"]
    voice, sr = sf.read(str(folder / "voice.wav"), dtype="float32")
    good = [(lid, a, b) for lid, a, b in lines_of(read(folder / "score.json")) if wrong[lid] == 0] \
        or sorted(lines_of(read(folder / "score.json")), key=lambda x: wrong[x[0]])[:4]
    order = [good[i] for i in dict.fromkeys(np.linspace(0, len(good) - 1, min(len(good), 5)).round().astype(int))]
    pieces, total = [], 0.0
    for lid, a, b in order:
        if total >= LIKE_SECONDS:
            break
        piece = voice[int(max(0, a - 0.05) * sr):int((b + 0.1) * sr)].copy()
        n = int(0.02 * sr)
        piece[:n] *= np.linspace(0, 1, n)
        piece[-n:] *= np.linspace(1, 0, n)
        pieces += [piece, np.zeros(int(0.15 * sr), np.float32)]
        total += len(piece) / sr
        print(f"お手本 {lid} {a:.1f}-{b:.1f}s", flush=True)
    return np.concatenate(pieces)[:int((LIKE_SECONDS + 1) * sr)]


def sounding(source: np.ndarray, sr: int, count: int, hop: float) -> np.ndarray:
    """hop 秒ごとに、声が鳴っているか (前後の息と余韻も含める)。count コマぶん。"""
    size = int(hop * sr)
    level = np.abs(np.pad(source, (0, count * size))[:count * size]).reshape(count, size).max(1)
    sung = level > np.percentile(level, 95) * 10 ** (-REST_DB / 20)
    lead, tail = (int(round(t / hop)) for t in (LEAD, TAIL))
    return np.convolve(sung, np.ones(lead + tail + 1))[lead:lead + count] > 0


def without_breaks(voice: np.ndarray, sr: int, hop: float = 0.01) -> Tuple[np.ndarray, List[Tuple[float, float, float]]]:
    """BREAK 秒より長く黙っている所を抜いた声と、残した所 [(元の始まり秒, 元の終わり秒, 抜いた声の中での始まり秒), …]。
    変換にかかる時間は音の長さで決まるので、前奏・間奏や、コーラスの入らない区間を渡さなければ、その分だけ早く済む。"""
    on = np.flatnonzero(sounding(voice, sr, int(np.ceil(len(voice) / int(hop * sr))), hop))
    if not len(on):
        return voice, [(0.0, len(voice) / sr, 0.0)]
    cuts = np.flatnonzero(np.diff(on) * hop > BREAK)
    kept, pieces, at = [], [], 0.0
    for a, b in zip(on[np.append(0, cuts + 1)], on[np.append(cuts, len(on) - 1)]):
        i, j = int(max(0.0, a * hop - MARGIN) * sr), min(len(voice), int(((b + 1) * hop + MARGIN) * sr))
        kept.append((i / sr, j / sr, at))
        pieces.append(voice[i:j])
        at += (j - i) / sr
    return np.concatenate(pieces), kept


def put_back(voice: np.ndarray, sr: int, kept: List[Tuple[float, float, float]], length: int) -> np.ndarray:
    """without_breaks で抜いた所を、無音にして元の長さに戻す。"""
    out, fade = np.zeros(length, np.float32), int(0.01 * sr)
    for start, end, at in kept:
        i, k = int(round(start * sr)), int(round(at * sr))
        piece = voice[k:k + min(int(round((end - start) * sr)), length - i)].copy()
        if len(piece) > 2 * fade:
            piece[:fade] *= np.linspace(0, 1, fade)
            piece[-fade:] *= np.linspace(1, 0, fade)
        out[i:i + len(piece)] = piece
    return out


def only_where_sung(voice: np.ndarray, source: np.ndarray, sr: int, hop: float = 0.01) -> np.ndarray:
    """元の声が黙っている所を無音にする。変換は、休みや前奏にも息や唸りのような音を作る (歌の大きい所に対して -13〜-40 dB)。"""
    size, n = int(hop * sr), int(np.ceil(len(voice) / int(hop * sr)))
    near, soft = sounding(source, sr, n, hop), int(round(0.06 / hop))
    gain = np.convolve(near, np.hanning(soft + 2)[1:-1] / np.hanning(soft + 2).sum(), mode="same")
    return voice * np.interp(np.arange(len(voice)) / size, np.arange(n) + 0.5, gain).astype(np.float32)


def main() -> None:
    import librosa
    import soundfile as sf
    import resing
    from flash_song import Lease
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--of", default="ds_compose")
    ap.add_argument("--like", default="pick")
    ap.add_argument("--out", default="vc_compose")
    ap.add_argument("--steps", type=int, default=50)
    ap.add_argument("--level", type=float, default=resing.DEFAULT_LEVEL_DB)
    ap.add_argument("--remix", action="store_true", help="前に変換した声を使い、重ねる所だけやり直す")
    a = ap.parse_args()
    base = HERE / "work" / f"fs_{a.task}"
    out, made = base / a.out, base / a.out / "seed_vc"
    source = base / a.of / "voice.wav"
    dry = source.exists()                                   # 音作りの前の声が無ければ、音作りの後の声を使う
    source = source if dry else base / a.of / "vocal.wav"
    if not a.remix:
        shutil.rmtree(made, ignore_errors=True)
        made.mkdir(parents=True)
        if a.like.lower().endswith(".wav"):
            shutil.copy(a.like, out / "like.wav")
        else:
            sf.write(str(out / "like.wav"), clear_lines(base / a.like), 48000, subtype="PCM_16")
        started, (whole, rate) = time.time(), sf.read(str(source), dtype="float32", always_2d=True)
        short, kept = without_breaks(whole.mean(1), rate)
        sf.write(str(out / "short.wav"), short, rate, subtype="PCM_24")
        (out / "kept.json").write_text(json.dumps(kept), encoding="utf-8")
        with Lease():
            done = subprocess.run(
                [sys.executable, "inference.py", "--source", str(out / "short.wav"), "--target", str(out / "like.wav"), "--output", str(made),
                 "--diffusion-steps", str(a.steps), "--f0-condition", "True", "--auto-f0-adjust", "False", "--semi-tone-shift", "0", "--fp16", "True"],
                cwd=str(ROOT / "seed-vc"), env={**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONUTF8": "1"}, capture_output=True, text=True,
                encoding="utf-8", errors="replace")
        if done.returncode:
            raise SystemExit(done.stderr[-1500:])
        print(f"変換 {time.time() - started:.0f}s ({len(whole) / rate:.0f} 秒のうち、歌のある {len(short) / rate:.0f} 秒)", flush=True)
    voice, sung = (librosa.load(str(f), sr=resing.MIX_SR, mono=True)[0] for f in (next(made.glob("vc_*.wav")), source))
    if (out / "kept.json").exists():
        voice = put_back(voice, resing.MIX_SR, read(out / "kept.json"), len(sung))
    voice = only_where_sung(voice, sung, resing.MIX_SR)
    if not dry:                                             # 音作りは済んでいるので、もう一度かけない
        resing.vocal_chain = lambda v: np.stack([v, v])
    mixed = resing.mix_over(voice, resing.MIX_SR, read(HERE / "work" / f"cs_{a.task}" / "plan.json")["instrumental"], a.level)
    sf.write(str(out / "voice.wav"), voice, resing.MIX_SR, subtype="PCM_24")
    sf.write(str(out / "vocal.wav"), mixed["vocal"].T, resing.MIX_SR, subtype="PCM_24")
    sf.write(str(out / "mix.wav"), mixed["mix"].T, resing.MIX_SR, subtype="PCM_24")
    shutil.copy(base / a.of / "score.json", out / "score.json")
    print(out / "mix.wav", f"歌のゲイン {mixed['vocal_gain_db']} dB、言葉の帯域 {mixed['word_band_db']} dB")


if __name__ == "__main__":
    main()
