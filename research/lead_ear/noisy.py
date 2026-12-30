"""本物の曲に、まぎらわしい音を足した教材を作る。答えは「足す前の曲を、元の AI が読んだとおり」。

  noisy.py read [--of played]                compose.py --played が作った曲を、元の AI に、もとの速さと半音上で 2 回読ませ、読みがそろった曲だけを残す (yue2/.venv-sheetsage2、GPU)
  noisy.py find [--of played]                本物の曲 (答え合わせに使わない曲だけ) の、拍・旋律・和音と、速さを変えた答えを用意する (yue2/.venv-sheetsage2、CPU)
  noisy.py mix <組> <曲の数> [--share i/n] [--of played]    刻み・和音の短い刻み・引っ込み・残響などを足す (server/venv、CPU)

自作の練習曲だけで学習させると、本物の曲での読み方 (とくに、どのオクターブで書くか) まで変わってしまった。
本物の音のまま「まぎらわしい音が増えても、同じ旋律を書く」ことだけを覚えさせる。元の AI より良い答えは教えられないので、ほかの教材と混ぜて使う。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]
STORE = Path("F:/AItool-cache/lead_ear")
PLACES = {"real": ("real", "real_wave", "noisy_src"), "played": ("played_read", "played", "played_src"), "unseen": ("unseen_read", "unseen", "unseen_src")}      # もとの曲の (読み, 波形, 用意した答え)。unseen は、学習に使わず、確かめるだけの曲
AGREE = 70.0                                                       # 2 回の読みがこれ (%) より違う曲は、答えに自信が持てないので使わない


def read(of: str) -> None:
    import ear
    from gpu_turn import Lease
    from turn import SPEED, turned
    todo, out = [f for f in sorted((STORE / PLACES[of][1]).glob("?????.npy"))], STORE / PLACES[of][0]
    out.mkdir(exist_ok=True)
    todo = [f for f in todo if not (out / f"{f.stem}.txt").exists()]
    with Lease(purpose="採譜の学習 (lead_ear)"):
        model, good = ear.load(), 0
        for k in range(0, len(todo), 4):
            t, group = time.time(), todo[k:k + 4]
            waves = [np.load(f) / 32768 for f in group]
            memory = ear.listen(model, waves + [turned(y, 1) for y in waves])
            wrote, rate = ear.write(model, memory, 299.0), SPEED[1][1] / SPEED[1][0]
            said = [ear.notes(model, tokens)[0] for tokens in wrote]
            for n, f in enumerate(group):
                again = [(a * rate, b * rate, p - 1) for a, b, p in said[n + len(group)]]
                same = ear.score(again, said[n])["octave"]
                if same >= AGREE and len(said[n]) >= 80:
                    good += 1
                    np.save(out / f"{f.stem}.mem.npy", memory[n].cpu().numpy())
                    np.save(out / f"{f.stem}.tokens.npy", np.asarray(wrote[n]))
                (out / f"{f.stem}.txt").write_text(f"{same:.1f} {len(said[n])}", encoding="utf-8")
            print(f"{k + len(group)}/{len(todo)} {time.time() - t:.0f} 秒、使える曲 {good}", flush=True)


def find(of: str) -> None:
    from test_answers import READER
    from turn import turned_tokens
    KEPT, count = STORE / PLACES[of][2], 0
    KEPT.mkdir(exist_ok=True)
    for f in sorted((STORE / PLACES[of][0]).glob("*.tokens.npy")):
        h, tokens = f.name.split(".")[0], np.load(f).tolist()
        decoded, _ = READER.gen.decode_generated_tokens(READER.tokenizer, tokens, "audio")
        rows = [(e["subbeat"], e["values"]) for e in decoded["events"]]
        beats = sorted({u: v["timestamp"] for u, v in rows if "timestamp" in v}.items())
        if len(beats) < 40 or any(b[1] <= a[1] for a, b in zip(beats, beats[1:])):
            print(h[:8], "拍の並びが使えない")
            continue
        clock = np.interp(np.arange(beats[0][0], beats[-1][0] + 1), [u for u, _ in beats], [t for _, t in beats])
        first = beats[0][0]
        song = {"clock": clock.tolist(), "tune": [(u - first, int(n["duration_steps"]), int(n["pitch"])) for u, v in rows for n in v.get("melody") or [] if u >= first],
                "chords": [(max(0, u - first), v["chord"]) for u, v in rows if "chord" in v]}
        (KEPT / f"{h}.json").write_text(json.dumps(song, ensure_ascii=False), encoding="utf-8")
        for k in (-2, -1, 0, 1, 2):
            np.save(KEPT / f"{h}_{k:+d}.tokens.npy", np.asarray(turned_tokens(READER.tokenizer, tokens, k) if k else tokens))
        count += 1
    print(f"{count} 曲")


def one(rng, y: np.ndarray, song: dict) -> tuple[np.ndarray, dict]:
    """y = もとの曲の波形。(足したあとの波形, 何を足したか)"""
    import band
    clock, tune, flags = np.array(song["clock"]), song["tune"], {}
    end, count = len(clock) - 1, len(y)
    bpm = 60 * (end / 4) / (clock[-1] - clock[0])
    when = lambda u: float(np.interp(u, np.arange(len(clock)), clock))  # noqa: E731
    names = [n for _, n in song["chords"]]
    starts = np.array([u for u, _ in song["chords"]])
    chord_at = lambda u: names[max(0, int(np.searchsorted(starts, u, "right")) - 1)] if names else "N"  # noqa: E731
    style = str(rng.choice(("dance", "game", "rock", "ballad"), p=(.5, .25, .1, .15)))
    spans = []
    for u, d, _ in tune:
        if spans and u - spans[-1][1] <= 8:
            spans[-1][1] = min(end, u + d)
        else:
            spans.append([u, min(end, u + d)])
    volume = lambda a, b: 10 ** (float(rng.uniform(a, b)) / 20)  # noqa: E731
    y = y / (band.level(y) + 1e-9)
    extra = np.zeros(count, np.float32)

    def play(notes: list, kind: str, programs: dict, loud: tuple, name: str) -> None:
        """notes = [(始まり, 長さ, 高さ, 音の長さの割合)]"""
        nonlocal extra
        t = band.Track(band.pick(rng, style, kind, programs), rng)
        for u, d, p, part in notes:
            if u < end:
                t.add(when(u), p, (when(min(u + d, end)) - when(u)) * part, 90 if u % 4 == 0 else 80)
        if t.notes:
            z = t.render(count)
            extra = extra + z / (band.level(z) + 1e-9) * volume(*loud)
            flags[name] = True

    some = lambda share: [s for s in spans if rng.random() < share]  # noqa: E731
    if rng.random() < 0.45:
        kind, notes = band.figure(rng, tune, chord_at, some(0.8))
        play([(*n, 0.85) for n in notes], "pluck", band.PLUCKS, (-17, -5), f"figure {kind}")
    if rng.random() < 0.35:
        play([(*n, 0.7) for n in band.stabs(rng, tune, chord_at, some(0.8))], "pluck", band.PLUCKS, (-16, -4), "stab")
    if rng.random() < 0.3 and names and names[0] != "N":
        root = names[0].split(":")[0]
        play([(*x, 0.9) for x in band.ostinato(rng, tune, chord_at, f"{root}:{'minor' if ':min' in names[0] else 'major'}", some(0.8))], "pluck", band.PLUCKS, (-16, -4), "loop")
    if rng.random() < 0.3:
        held = [(u, (int(starts[k + 1]) if k + 1 < len(starts) else end) - int(u), q) for k, u in enumerate(starts) for q in band.voicing(names[k], 50, 74, 4)]
        play([(int(u), min(d, 64), q, 0.98) for u, d, q in held if d > 0], "pad", band.PADS, (-18, -7), "pad")
    if rng.random() < 0.5 or not flags:
        duck, depth = band.pump(rng, [when(u) for u in range(int(rng.integers(4)) if rng.random() < 0.15 else 0, end, 4)], bpm, count)
        y, flags["duck"] = y * duck, round(depth, 1)
        extra = extra * (duck if rng.random() < 0.7 else 1)
    out = y + extra
    out = band.finish(out, rng, style) if rng.random() < 0.7 else out / (np.abs(out).max() + 1e-9) * float(rng.uniform(0.5, 0.98))
    return out.astype(np.float32), {"style": style, "flags": flags}


def mix(name: str, total: int, share: str, of: str) -> None:
    import band
    from make import SOUNDFONT
    from sf2 import Font
    from turn import SPEED, turned
    band.FONT = Font(SOUNDFONT)
    KEPT = STORE / PLACES[of][2]
    songs, (part, n) = sorted(KEPT.glob("*.json")), map(int, share.split("/"))
    out, began = STORE / name, time.time()
    out.mkdir(parents=True, exist_ok=True)
    for number in range(total):
        if number % n != part or (out / f"{number:05d}.tokens.npy").exists():
            continue
        rng, f = np.random.default_rng(sum(map(ord, name)) * 10 ** 7 + number), songs[number % len(songs)]
        y = np.load(STORE / PLACES[of][1] / f"{f.stem}.npy").astype(np.float32) / 32768
        z, info = one(rng, y, json.loads(f.read_text(encoding="utf-8")))
        k = int(rng.choice((-2, -1, 0, 1, 2)))
        k = 0 if len(z) / 24000 * SPEED[k][0] / SPEED[k][1] > 298 else k
        np.save(out / f"{number:05d}.npy", (np.clip(turned(z, k), -1, 1) * 32767).astype(np.int16))
        (out / f"{number:05d}.txt").write_text(json.dumps({"song": f.stem, "turn": k, **info}, ensure_ascii=False), encoding="utf-8")
        np.save(out / f"{number:05d}.tokens.npy", np.load(KEPT / f"{f.stem}_{k:+d}.tokens.npy"))
    print(f"{name}: {total} 曲 ({time.time() - began:.0f} 秒)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("read", "find", "mix"))
    ap.add_argument("name", nargs="?", default="noisy")
    ap.add_argument("count", nargs="?", type=int, default=240)
    ap.add_argument("--share", default="0/1")
    ap.add_argument("--of", choices=tuple(PLACES), default="real")
    args = ap.parse_args()
    {"read": lambda: read(args.of if args.of != "real" else "played"), "find": lambda: find(args.of), "mix": lambda: mix(args.name, args.count, args.share, args.of)}[args.what]()


if __name__ == "__main__":
    main()
