"""歌声合成で歌った版 B の声だけを、Flash が歌った版 A の声質に変える (Seed-VC、GPU)。旋律・言葉・タイミングは B のまま。

    server/venv voice_swap.py ov_xxxxxxxx [--of ds_compose] [--like pick] [--out vc_compose] [--steps 50] [--remix]

言葉は B の方がはっきりし、声の自然さは A の方が上なので、両方の良い所を取れるかを試す。
お手本の声は、--like に WAV を渡せばそれを、版の名前を渡せば、その版のうち 2 つの聞き取りモデルのどちらでも誤りの無かった行をつないで 12 秒ほどにする
(Seed-VC は歌とお手本を合わせて 30 秒ずつ処理するので、お手本が長いほど、一度に見える歌が短くなる)。
BREAK 秒より長い休みは変換に渡さず、あとで無音として戻す (変換は 1.2 秒の声に 1 秒ほどかかるので、歌の少ないコーラスほど早く済む)。
歌付与の仕事 (make_song.py) から呼ばれたときは、続けて頼まれている変換もここで一緒に済ませる (モデルの読み込みが 1 回で済み、コーラス 4 本で 45 秒ほど早い)。
次に呼ばれたときは、その声を使って重ねる所だけを行う。1 本ずつ変換させるには、環境変数 VOICE_TOGETHER=0。
変換する声の隣に pitch.npy (line_up.py が、拍に合わせて直した高さの線) があれば、高さは、声から読む代わりに、それを使う。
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
READY = "ready.json"              # まだ使っていない、変換した声の印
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


def options() -> argparse.ArgumentParser:
    import resing
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--of", default="ds_compose")
    ap.add_argument("--like", default="pick")
    ap.add_argument("--out", default="vc_compose")
    ap.add_argument("--steps", type=int, default=50)
    ap.add_argument("--level", type=float, default=resing.DEFAULT_LEVEL_DB)
    ap.add_argument("--remix", action="store_true", help="前に変換した声を使い、重ねる所だけやり直す")
    return ap


def height_of(kept: List[Tuple[float, float, float]], line: np.ndarray, seconds: float, rate: int = 100) -> np.ndarray:
    """高さの線 (曲の時刻、1 秒に rate 個) から、without_breaks で残した所だけを、抜いた声と同じ並びで取り出す。seconds = 抜いた声の長さ。"""
    at = np.arange(int(np.ceil(seconds * rate))) / rate
    out = np.zeros(len(at), np.float32)
    for start, end, begin in kept:
        here = (at >= begin) & (at < begin + end - start)
        out[here] = line[np.minimum(np.round((at[here] - begin + start) * rate).astype(int), len(line) - 1)]
    return out


def sung_by(a: argparse.Namespace) -> Tuple[Path, bool]:
    """変換する声と、それが音作りの前のものか。音作りの前の声が無ければ、音作りの後の声を使う。"""
    source = HERE / "work" / f"fs_{a.task}" / a.of / "voice.wav"
    return (source, True) if source.exists() else (source.with_name("vocal.wav"), False)


def mark_of(a: argparse.Namespace) -> str:
    """何を、何に似せて、何段で変換したか。声を先に変換しておいたとき、頼まれたものと同じかを確かめる。"""
    like = Path(a.like) if a.like.lower().endswith(".wav") else HERE / "work" / f"fs_{a.task}" / a.like / "vocal.wav"
    seen = [(str(f), f.stat().st_size, f.stat().st_mtime_ns) if f.exists() else str(f) for f in (sung_by(a)[0], like, sung_by(a)[0].with_name("pitch.npy"))]
    return json.dumps([seen, a.steps], ensure_ascii=False)


def converted(a: argparse.Namespace) -> bool:
    """前の変換と一緒に、もう変換してあるか。"""
    made = HERE / "work" / f"fs_{a.task}" / a.out / "seed_vc"
    return (made / READY).exists() and (made / READY).read_text(encoding="utf-8") == mark_of(a) and any(made.glob("vc_*.wav"))


def asked_next() -> List[argparse.Namespace]:
    """このあと続けて頼まれている変換 (make_song.py が VOCAL_ADD_NEXT に、残りのコマンドを書いて渡す)。"""
    found = []
    if os.environ.get("VOICE_TOGETHER") != "0":
        for command in json.loads(os.environ.get("VOCAL_ADD_NEXT") or "[]"):
            at = next((k for k, part in enumerate(command) if Path(part).name == Path(__file__).name), None)
            if at is not None:
                found.append(options().parse_args(command[at + 1:]))
    return [b for b in found if not b.remix and sung_by(b)[0].exists()]


def convert(jobs: List[argparse.Namespace]) -> None:
    """声を続けて変換する。どれも、できた声の隣に印 (ready.json) を置く。"""
    import soundfile as sf
    from flash_song import Lease
    started, lengths, command = time.time(), [], [sys.executable, str(HERE / "voice_batch.py"), "--steps", str(jobs[0].steps)]
    for a in jobs:
        base = HERE / "work" / f"fs_{a.task}"
        out, made = base / a.out, base / a.out / "seed_vc"
        shutil.rmtree(made, ignore_errors=True)
        made.mkdir(parents=True)
        if a.like.lower().endswith(".wav"):
            shutil.copy(a.like, out / "like.wav")
        else:
            sf.write(str(out / "like.wav"), clear_lines(base / a.like), 48000, subtype="PCM_16")
        whole, rate = sf.read(str(sung_by(a)[0]), dtype="float32", always_2d=True)
        short, kept = without_breaks(whole.mean(1), rate)
        sf.write(str(out / "short.wav"), short, rate, subtype="PCM_24")
        (out / "kept.json").write_text(json.dumps(kept), encoding="utf-8")
        line = sung_by(a)[0].with_name("pitch.npy")
        if line.exists():
            np.save(made / "pitch.npy", height_of(kept, np.load(line), len(short) / rate))
        lengths.append(f"{len(whole) / rate:.0f} 秒のうち、歌のある {len(short) / rate:.0f} 秒")
        command += ["--job", str(out / "short.wav"), str(out / "like.wav"), str(made)]
    with Lease():
        done = subprocess.run(command, cwd=str(ROOT / "seed-vc"), env={**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONUTF8": "1"}, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    if done.returncode:
        raise SystemExit(done.stderr[-1500:])
    for a in jobs:
        (HERE / "work" / f"fs_{a.task}" / a.out / "seed_vc" / READY).write_text(mark_of(a), encoding="utf-8")
    print(f"変換 {time.time() - started:.0f}s ({' / '.join(lengths)})", flush=True)


def main() -> None:
    import librosa
    import soundfile as sf
    import resing
    a = options().parse_args()
    base = HERE / "work" / f"fs_{a.task}"
    out, made = base / a.out, base / a.out / "seed_vc"
    source, dry = sung_by(a)
    if not a.remix:
        if converted(a):
            print("変換は、前の声と一緒に済んでいます", flush=True)
        else:
            convert([a] + [b for b in asked_next() if b.steps == a.steps and b.out != a.out and not converted(b)])
        (made / READY).unlink(missing_ok=True)              # 使ったら印を消す。もう一度頼まれたら、変換からやり直す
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
