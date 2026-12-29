"""雑音を取る変換でぼやけたコーラスの行だけを、歌声合成で歌い直して替える。ぼやけた行が無ければ、すぐ終わる。

    server/venv choir_mend.py <曲> --rule flow [--tries 2]

高く速い言葉では、選んだテイクが正しく歌えていた行でも、雑音を取る声の変換 (voice_swap.py、Seed-VC) のあとで、違う言葉に聞こえることがある (曲 12 のソプラノは、誤り 9〜19 % が
23〜24 % に増えた)。その行だけを歌声合成 (コシラズ) に歌わせ、同じ見本の声へ変換し直す。変換は毎回すこし違う声を出すので --tries 本作り、聞き取りの誤りがいちばん少ないものに替える。
前より良くならない行は、そのまま残す。同じテイクをもう一度変換しても良くならない (曲 12 の 18 か所で、誤り 184 → 190・185。歌い直すと 19・19)。
つなぐのは、行と行のあいだの、どちらの声も小さい所 (tune.stillest)。声が途切れない行は、つながった行をまとめて 1 つとして替える。
変えるもの: ../vocal_add_v3/work/fs_<曲>/<rule>_<声>v/{voice.wav, vocal.wav, mix.wav, words.json}。記録: 同じ所の <rule>_mend.json
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, NamedTuple, Sequence, Set, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "vocal_add_v3"
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(OLD), str(ROOT / "server")]
V3 = OLD / "work"
VOICES = tuple(part + x for part in ("alto", "soprano") for x in "AB")
GUIDE = {"alto": "low", "soprano": "high"}       # パート → 歌う楽譜 (choir_fill.py と同じ)
MODELS = ("large-v3-turbo", "small")
AROUND, GAP = 0.3, 0.3                           # 秒。変換に渡す、行の前後の余裕と、行と行のあいだに置く無音
EDGE, FADE = 0.12, 0.02                          # 秒。となりの行が遠いときに、行の外まで替える長さと、つなぎ目で入れかわる長さ


class Block(NamedTuple):
    """つなぎ目のある所から所まで。lines は、その中の行の番号。"""
    start: float
    end: float
    lines: Tuple[int, ...]


def level(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.asarray(x, np.float64) ** 2))) + 1e-9


def blocks_of(rows: Dict[int, list], y: np.ndarray, sr: int) -> List[Block]:
    """rows = {行: [(音, 始まり, 終わり, ずれ), …]} (tune.off_by)。声がいったん小さくなる所で区切った、替えられる単位。"""
    from tune import NEAR, stillest
    order, out = sorted(rows.items(), key=lambda x: x[1][0][1]), []
    start, lines = max(0.0, order[0][1][0][1] - EDGE), []
    for k, (line, notes) in enumerate(order):
        lines.append(line)
        if k + 1 == len(order):
            out.append(Block(start, min(len(y) / sr, notes[-1][2] + EDGE), tuple(lines)))
            break
        after = order[k + 1][1][0]
        if after[1] - notes[-1][2] > NEAR:
            end, begin = notes[-1][2] + EDGE, after[1] - EDGE
        else:
            end = begin = stillest(y, sr, notes[-1], after)
        if end is not None:
            out.append(Block(start, end, tuple(lines)))
            start, lines = begin, []
    return out


def clip_of(y: np.ndarray, sr: int, blocks: Sequence[Block]) -> Tuple[np.ndarray, List[float]]:
    """変換に渡す音 (blocks を、前後 AROUND 秒ずつ付けて並べたもの) と、その中での、それぞれの start の時刻。"""
    pieces, begins, at = [], [], 0.0
    for b in blocks:
        i, j = max(0, round((b.start - AROUND) * sr)), min(len(y), round((b.end + AROUND) * sr))
        pieces += [y[i:j], np.zeros(int(GAP * sr), np.float32)]
        begins.append(at + b.start - i / sr)
        at += (j - i + int(GAP * sr)) / sr
    return np.concatenate(pieces), begins


def swapped(now: np.ndarray, new: np.ndarray, sr: int, block: Block, begin: float) -> np.ndarray:
    """now の block の所を、new の begin 秒からの同じ長さに替えたもの。大きさは、前の声にそろえる (変換は、大きさも毎回すこし変える)。"""
    i, j, k = round(block.start * sr), min(len(now), round(block.end * sr)), round(begin * sr)
    piece, was = new[k:k + j - i], now[i:j]
    piece = np.pad(piece, (0, len(was) - len(piece)))
    piece = piece * np.float32(np.clip(level(was) / level(piece), 0.5, 2.0))
    blend, n = np.ones(len(was), np.float32), min(int(FADE * sr), len(was) // 2)
    blend[:n], blend[len(was) - n:] = np.linspace(0, 1, n), np.linspace(1, 0, n)
    out = now.copy()
    out[i:j] = was * (1 - blend) + piece * blend
    return out


def before(base: Path, name: str) -> Path:
    """雑音を取る前の声。拍に合わせた曲 (line_up.py) では、合わせたあとのもの。"""
    lined, tuned = base / f"{name}l" / "voice.wav", base / f"{name}t" / "voice.wav"
    return lined if lined.exists() and lined.stat().st_mtime >= tuned.stat().st_mtime else tuned


def errors(heard: dict, lines: Sequence[int]) -> int:
    """2 つの聞き取りモデルの、かなの誤りの合計。"""
    return sum(r["err"] for m in MODELS for r in heard[m]["lines"] if r["line"] in lines)


def said(heard: dict, lines: Sequence[int]) -> str:
    return " ".join(r["heard"] for r in heard[MODELS[0]]["lines"] if r["line"] in lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--rule", required=True)
    ap.add_argument("--tries", type=int, default=2, help="歌い直したものを、何回変換して比べるか")
    ap.add_argument("--steps", type=int, default=50)
    a = ap.parse_args()
    from flash_words import wrong_lines
    read = lambda p: json.loads(p.read_text(encoding="utf-8"))  # noqa: E731
    base, log = V3 / f"fs_{a.task}", []
    note = base / f"{a.rule}_mend.json"
    blurred: Dict[str, Set[int]] = {v: wrong_lines(read(base / f"{a.rule}_{v}v" / "words.json")) for v in VOICES}
    if not any(blurred.values()):
        note.write_text("[]", encoding="utf-8")
        print("ぼやけた行は無い", flush=True)
        return

    import librosa
    import soundfile as sf
    import choir_fill
    import resing
    from f0_track import track
    from flash_song import Lease
    from judge import read_words
    from sing_guide import reword
    from tune import off_by
    from voice_swap import only_where_sung
    sr, work, began = resing.MIX_SR, base / f"{a.rule}_mend", time.time()
    names, command = [str(k) for k in range(1, a.tries + 1)], [sys.executable, str(OLD / "voice_batch.py"), "--steps", str(a.steps)]
    shutil.rmtree(work, ignore_errors=True)
    voice, places = choir_fill.singer(), {}
    for v in (v for v in VOICES if blurred[v]):
        source, into = before(base, f"{a.rule}_{v}"), work / v
        into.mkdir(parents=True)
        rows, score = {}, read(base / f"{GUIDE[v[:-1]]}_{a.rule}" / "score.json")
        for row in off_by(read(source.with_name("score.json")), *track(source)):
            rows.setdefault(row[0]["line"], []).append(row)
        old = librosa.load(str(source), sr=sr, mono=True)[0]
        wanted = lambda y: [b for b in blocks_of(rows, y, sr) if blurred[v] & set(b.lines)]  # noqa: E731,B023
        blocks = wanted(old)
        reword(score, voice)
        new = librosa.resample(choir_fill.render(score, sorted(k for b in blocks for k in b.lines), voice), orig_sr=choir_fill.RATE, target_sr=sr)
        new = np.pad(new, (0, max(0, len(old) - len(new))))[:len(old)]
        sung = np.concatenate([np.arange(round(b.start * sr), min(len(old), round(b.end * sr))) for b in blocks])
        new *= np.float32(level(old[sung]) / level(new[sung]))
        blocks = wanted(np.maximum(np.abs(old), np.abs(new)))                 # 歌い直した声が続けて歌っている所では切らないように、選び直す
        clip, begins = clip_of(new, sr, blocks)
        sf.write(str(into / "clip.wav"), clip, sr, subtype="PCM_24")
        shutil.copy(base / f"{a.rule}_{v}v" / "like.wav", into / "like.wav")
        places[v] = (blocks, begins)
        for name in names:
            command += ["--job", str(into / "clip.wav"), str(into / "like.wav"), str(into / name)]
    print(f"{sum(len(b) for b, _ in places.values())} か所。歌い直し {time.time() - began:.0f} 秒", flush=True)

    heard: Dict[str, dict] = {}
    with Lease():
        done = subprocess.run(command, cwd=str(ROOT / "seed-vc"), env={**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONUTF8": "1"}, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode:
            raise SystemExit(done.stderr[-1500:])
        print(f"変換が済んだ ({time.time() - began:.0f} 秒)", flush=True)
        for part in GUIDE:
            files = []
            for v in (v for v in places if v[:-1] == part):
                now, clip = (sf.read(str(f), dtype="float32")[0] for f in (base / f"{a.rule}_{v}v" / "voice.wav", work / v / "clip.wav"))
                for name in names:
                    new = librosa.load(str(next((work / v / name).glob("vc_*.wav"))), sr=sr, mono=True)[0]
                    whole, new = now, only_where_sung(np.pad(new, (0, max(0, len(clip) - len(new))))[:len(clip)], clip, sr)
                    for b, begin in zip(*places[v]):
                        whole = swapped(whole, new, sr, b, begin)
                    sf.write(str(work / v / f"{name}_song.wav"), whole, sr, subtype="PCM_24")
                    files.append((f"{v} {name}", work / v / f"{name}_song.wav"))
            if files:
                heard.update(read_words(files, read(base / f"{a.rule}_{part}Av" / "score.json"), list(MODELS), say=lambda *x, **y: None))

    instrumental = read(V3 / f"cs_{a.task}" / "plan.json")["instrumental"]
    for v, (blocks, _begins) in places.items():
        folder, better = base / f"{a.rule}_{v}v", False
        out, words = sf.read(str(folder / "voice.wav"), dtype="float32")[0], read(folder / "words.json")
        choices = {"": words, **{name: heard[f"{v} {name}"] for name in names}}
        for b in blocks:
            cost = {name: errors(h, b.lines) for name, h in choices.items()}
            best = min(cost, key=cost.get)                   # 同じなら、いまのまま
            log.append({"voice": v, "at": round(b.start, 1), "lines": b.lines, "errors": cost, "chosen": best, "heard": [said(words, b.lines), said(choices[best], b.lines)]})
            print(f"{v} {b.start:6.1f} 秒 行 {','.join(map(str, b.lines))}: 誤り {' / '.join(map(str, cost.values()))} → {best + ' 本目' if best else 'そのまま'}  「{said(words, b.lines)}」" + (
                f" → 「{said(choices[best], b.lines)}」" if best else ""), flush=True)
            if best:
                new, better = sf.read(str(work / v / f"{best}_song.wav"), dtype="float32")[0], True
                i, j = round(b.start * sr), min(len(out), round(b.end * sr))
                out[i:j] = new[i:j]
                for m in MODELS:
                    fresh = {r["line"]: r for r in choices[best][m]["lines"] if r["line"] in b.lines}
                    words[m]["lines"] = [fresh.get(r["line"], r) for r in words[m]["lines"]]
        if better:
            for m in MODELS:
                words[m]["cer"] = round(sum(r["err"] for r in words[m]["lines"]) / max(1, sum(len(r["want"]) for r in words[m]["lines"])), 3)
            mixed = resing.mix_over(out, sr, instrumental, resing.DEFAULT_LEVEL_DB)
            sf.write(str(folder / "voice.wav"), out, sr, subtype="PCM_24")
            sf.write(str(folder / "vocal.wav"), mixed["vocal"].T, sr, subtype="PCM_24")
            sf.write(str(folder / "mix.wav"), mixed["mix"].T, sr, subtype="PCM_24")
            (folder / "words.json").write_text(json.dumps(words, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    note.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"替えた所 {sum(bool(x['chosen']) for x in log)} / {len(log)} ({time.time() - began:.0f} 秒)", flush=True)


if __name__ == "__main__":
    main()
