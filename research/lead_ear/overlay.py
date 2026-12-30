"""本物らしい伴奏に、答えの分かっている旋律を重ねた教材を作る。

伴奏は、この PC の ACE-Step 1.5 (MIT) で作った歌入りの曲から、歌を抜いたもの。歌が歌っていた旋律を、いろいろな楽器で弾いて重ねるので、弾いた音がそのまま答えになる。
歌の無い所には、伴奏の楽器の旋律が残っていることがある。そこは答えを決めつけず、元の AI の読みに合わせるだけにする (info["sure"])。

  overlay.py split                    歌と伴奏に分ける (server/venv、GPU)
  overlay.py read                     拍・和音・歌の旋律を、元の AI に読ませる (yue2/.venv-sheetsage2、GPU)
  overlay.py mix <組> <曲の数> [--share i/n] [--exam]      楽器で弾いて重ねる (server/venv、CPU)。--exam = 教材に使わない伴奏 (HELD) だけで、答え合わせ用に作る"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STORE = Path("F:/AItool-cache/lead_ear")
BACKING = STORE / "backing"
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]
SOURCES = (("outputs/ACE-STEP", "*.mp3"), ("outputs/merged", "rp_*.wav"), ("ace-step/gradio_outputs", "*/*.mp3"), ("ace-step/acestep_output", "*.mp3"), ("F:/AItool-cache/lead_ear/songs", "?????.flac"))      # 最後は compose.py が作ったもの
HELD = {"bd12268bb24f", "be3fabdd8e97", "bb1175be2dd9", "9ac785280b33", "971703e449b7", "86f8497ff283"}      # 答え合わせだけに使う伴奏 (compose.py の曲は、番号を 10 で割って 7 余るもの)
held = lambda name: name in HELD or name[0] == "s" and int(name[1:]) % 10 == 7  # noqa: E731
STEMS = ("drums", "bass", "guitar", "piano", "other")


def split() -> None:
    import librosa
    import soundfile as sf
    sys.path.insert(0, str(ROOT / "server"))
    from audio_separator.separator import Separator
    from core.config import settings
    from gpu_turn import Lease
    todo = [f for folder, form in SOURCES for f in sorted((ROOT / folder).glob(form)) if not (BACKING / f"s{f.stem}" / "mix.npy").exists() and 75 <= sf.info(str(f)).duration <= 290]
    seen, part = set(), BACKING / "part"
    with Lease(purpose="採譜の学習 (lead_ear)"):
        where = {"model_file_dir": str(settings.separator_model_dir)} if settings.separator_model_dir else {}
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        tool, began = Separator(output_dir=str(part), output_format="wav", use_autocast=True, log_level=40, **where), time.time()
        tool.load_model(model_filename="htdemucs_6s.yaml")
        for n, f in enumerate(todo):
            name = f"s{f.stem}" if f.parent.name == "songs" else hashlib.sha1(f.read_bytes()).hexdigest()[:12]
            out = BACKING / name
            if name in seen or (out / "mix.npy").exists():
                continue
            seen.add(name)
            tool.separate(str(f))
            out.mkdir(exist_ok=True)
            small = lambda path: (np.clip(librosa.load(str(path), sr=24000, mono=True)[0], -1, 1) * 32767).astype(np.int16)  # noqa: E731
            for path in part.glob("*.wav"):
                np.save(out / (path.name.rsplit("_(", 1)[1].split(")")[0].lower() + ".npy"), small(path))
                path.unlink()
            np.save(out / "mix.npy", small(f))
            print(f"{n + 1}/{len(todo)} {name} {time.time() - began:.0f} 秒", flush=True)
    shutil.rmtree(part, ignore_errors=True)


def read() -> None:
    import ear
    from gpu_turn import Lease
    todo = [d for d in sorted(BACKING.iterdir()) if (d / "mix.npy").exists() and not (d / "events.json").exists()]
    with Lease(purpose="採譜の学習 (lead_ear)"):
        model = ear.load()
        gen = ear.part(model, "generation_sheetsage2")
        for k in range(0, len(todo), 6):
            t = time.time()
            memory = ear.listen(model, [np.load(d / "mix.npy") / 32768 for d in todo[k:k + 6]])
            for d, tokens in zip(todo[k:k + 6], ear.write(model, memory, 299.0)):
                decoded, _ = gen.decode_generated_tokens(model.tokenizer, tokens, "audio")
                rows = [{"at": e["subbeat"], **{n: v for n, v in e["values"].items()}} for e in decoded["events"]]
                (d / "events.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
                sung = sum(n["track"] == 0 for r in rows for n in r.get("melody") or [])
                print(d.name, len(rows), "拍の目盛り、歌の音", sung, "、楽器の音", sum(len(r.get("melody") or []) for r in rows) - sung, flush=True)
            print(f"{k + 6}/{len(todo)} {time.time() - t:.0f} 秒", flush=True)


def song_of(folder: Path) -> dict | None:
    """元の AI の読み → 4 拍子が続くいちばん長い所の {clock, bars, sung, played, chords, sections, key}。歌がほとんど無い曲は None。"""
    rows = json.loads((folder / "events.json").read_text(encoding="utf-8"))
    beats = {r["at"]: r["timestamp"] for r in rows if "timestamp" in r}
    heads = [r["at"] for r in rows if (r.get("rhythm") or {}).get("eighth_position") == 0]
    runs, run = [], heads[:1]
    for a, b in zip(heads, heads[1:]):
        if b - a == 16:
            run.append(b)
        else:
            runs.append(run)
            run = [b]
    run = max(runs + [run], key=len)
    if len(run) < 20:
        return None
    first, bars = run[0], len(run) - 1
    known = sorted(u for u in beats if first <= u <= run[-1])
    clock = np.interp(np.arange(first, run[-1] + 1), known, [beats[u] for u in known])
    if np.any(np.diff(clock) <= 0):
        return None
    inside = lambda track: [(r["at"] - first, int(n["duration_steps"]), int(n["pitch"])) for r in rows for n in r.get("melody") or [] if n["track"] == track and first <= r["at"] < run[-1]]  # noqa: E731
    names = lambda key: [(max(0, r["at"] - first), r[key]) for r in rows if key in r and r["at"] < run[-1]]  # noqa: E731
    late = lambda pairs: sorted({u: v for u, v in pairs}.items())  # noqa: E731
    keys = [r["key"] for r in rows if "key" in r]
    song = {"clock": clock.tolist(), "bars": bars, "sung": inside(0), "played": inside(1), "chords": late(names("chord")), "sections": late(names("structure")), "key": keys[0] if keys else "C:major"}
    return song if len(song["sung"]) >= 60 else None


def spans_of(notes: list, end: int) -> list:
    """旋律が鳴っている所 [(始まり, 終わり)]。4 目盛りまでの切れ目はつなぐ。"""
    out = []
    for u, d, _ in notes:
        if out and u - out[-1][1] <= 4:
            out[-1][1] = u + d
        else:
            out.append([u, u + d])
    return [[a, min(b + 2, end)] for a, b in out]


def mix_one(rng, folder: Path, song: dict) -> tuple[np.ndarray, dict]:
    import band
    import tunes
    from pedalboard import Pedalboard, Reverb
    from turn import SPEED, turned
    end, clock, flags = 16 * song["bars"], np.array(song["clock"]), {"real": folder.name}
    spans = spans_of(song["sung"], end)
    in_song = lambda u: any(a <= u < b for a, b in spans)  # noqa: E731
    kind = rng.random()
    if kind < 0.45:                                                # 歌の旋律のまま / 割り方だけ変える / 和音に合う別の旋律
        tune = song["sung"]
    elif kind < 0.7:
        tune = tunes.vary(rng, song["sung"], calm=True)
    else:
        tune = tunes.over(rng, song["key"], song["chords"], song["bars"])
        tune = [(u, d, p) for u, d, p in tune if in_song(u)]
    middle = np.mean([p for *_, p in tune])
    up = 12 * round((float(rng.uniform(64, 80)) - middle) / 12)
    tune = tunes.tidy({"bars": song["bars"], "tune": [(u, d, p + up) for u, d, p in tune]})["tune"]
    start = max(0.0, clock[0] - 0.03)
    clock = clock - start
    count = int((clock[-1] + 0.3) * band.SR)
    bpm = 60 * (end / 4) / (clock[-1] - clock[0])
    when = lambda u: float(np.interp(u, np.arange(len(clock)), clock))  # noqa: E731
    style = str(rng.choice(("dance", "game", "rock", "ballad"), p=(.45, .25, .12, .18)))
    named = [(u, (song["chords"][k + 1][0] if k + 1 < len(song["chords"]) else end), n) for k, (u, n) in enumerate(song["chords"])]
    chord_at = lambda u: next((n for a, _, n in reversed(named) if a <= u), "N")  # noqa: E731
    label = lambda u: next((n for a, n in reversed(song["sections"]) if a <= u), "")  # noqa: E731
    lead = band.Lead(rng, style, tune, when, lambda u: label(u) == "chorus", chord_at, lambda: 0.0, flags, calm=True).render(count, bpm)
    under = np.zeros(count, np.float32)
    for s in STEMS:
        y = np.load(folder / f"{s}.npy")[int(start * band.SR):][:count].astype(np.float32) / 32768
        under[:len(y)] += y * 10 ** (float(rng.uniform(-5, 3)) / 20)
    if rng.random() < 0.3:                                         # 同じ形をくり返す伴奏。旋律の少し前から始まることもある
        loop = band.Track(band.pick(rng, style, "pluck", band.PLUCKS), rng)
        for u, d, p in band.ostinato(rng, tune, chord_at, song["key"], [(max(0, a - int(rng.choice((0, 0, 8, 16)))), b) for a, b in spans_of(tune, end) if rng.random() < 0.8]):
            loop.add(when(u), p, (when(min(u + d, end)) - when(u)) * 0.9, 90 if u % 4 == 0 else 80)
        if loop.notes:
            y = loop.render(count)
            lead = lead / (band.level(lead) + 1e-9) + y / (band.level(y) + 1e-9) * 10 ** (float(rng.uniform(-12, 4)) / 20)
            flags["loop"] = True
    if "weave" not in flags and rng.random() < 0.35:               # 旋律のまわりで細かく刻む飾り。答えには入れない
        flags["figure"], extra = band.figure(rng, tune, chord_at, [s for s in spans_of(tune, end) if rng.random() < 0.8])
        frill = band.Track(band.pick(rng, style, "pluck", band.PLUCKS), rng)
        for u, d, p in extra:
            frill.add(when(u), p, (when(min(u + d, end)) - when(u)) * 0.85, 92 if u % 4 == 0 else 82)
        y = frill.render(count)
        lead = lead / (band.level(lead) + 1e-9) + y / (band.level(y) + 1e-9) * 10 ** (float(rng.uniform(-13, 1)) / 20)
    if rng.random() < 0.3:                                         # 和音の短い刻み。これも答えには入れない
        chop = band.Track(band.pick(rng, style, "pluck", band.PLUCKS), rng)
        for u, d, p in band.stabs(rng, tune, chord_at, [s for s in spans_of(tune, end) if rng.random() < 0.8]):
            chop.add(when(u), p, (when(min(u + d, end)) - when(u)) * 0.75, 90)
        if chop.notes:
            y = chop.render(count)
            lead = lead / (band.level(lead) + 1e-9) + y / (band.level(y) + 1e-9) * 10 ** (float(rng.uniform(-12, 1)) / 20)
            flags["stab"] = True
    if rng.random() < {"dance": 0.45}.get(style, 0.1):
        duck, depth = band.pump(rng, [when(u) for u in range(0, end, 4)], bpm, count)
        lead = lead * duck
        flags["duck"], flags["duck_lead"] = round(depth, 1), True
        under = under * (duck if rng.random() < 0.6 else 1)
    if rng.random() < 0.7:
        lead = Pedalboard([Reverb(room_size=float(rng.uniform(0.2, 0.85)), damping=float(rng.uniform(0.2, 0.9)), wet_level=float(rng.uniform(0.08, 0.4)), dry_level=0.8, width=0.0)])(lead, band.SR)
    loud = float(rng.uniform(-6, 6))
    out = lead / (band.level(lead) + 1e-9) * 10 ** (loud / 20) + under / (band.level(under) + 1e-9)
    out = band.finish(out, rng, style) if rng.random() < 0.5 else (out / (np.abs(out).max() + 1e-9) * float(rng.uniform(0.5, 0.98))).astype(np.float32)
    k = int(rng.choice((-2, -1, 0, 1, 2)))
    if len(out) / band.SR * SPEED[k][0] / SPEED[k][1] > 298:
        k = 0
    rate = SPEED[k][0] / SPEED[k][1]
    fill = [(u, d, p + k) for u, d, p in song["played"] if not in_song(u)]
    return turned(out, k), {"style": style, "bpm": bpm / rate, "bars": song["bars"], "clock": (clock * rate).tolist(), "flags": {**flags, "loud": round(loud, 1)},
                            "tune": [(u, d, p + k) for u, d, p in tune], "fill": fill, "sure": spans_of(tune, end), "chords": [(u, tunes.moved(n, k)) for u, n in song["chords"]],
                            "sections": song["sections"], "key": tunes.moved(song["key"], k)}


def mix(name: str, total: int, share: str, first: int, exam: bool, only: str) -> None:
    import band
    from make import SOUNDFONT
    from sf2 import Font
    band.FONT = Font(SOUNDFONT)
    songs = [(d, s) for d in sorted(BACKING.iterdir()) if (d / "events.json").exists() and held(d.name) == exam and (not only or d.name[0] == only) and (s := song_of(d))]
    out, began, (k, n) = STORE / name, time.time(), map(int, share.split("/"))
    out.mkdir(parents=True, exist_ok=True)
    print(f"使える伴奏 {len(songs)} 曲", flush=True)
    for number in range(first, first + total):
        if number % n == k and not (out / f"{number:05d}.json").exists():
            folder, song = songs[number % len(songs)]
            y, info = mix_one(np.random.default_rng((sum(map(ord, name)) * 10 ** 7) + number), folder, song)
            np.save(out / f"{number:05d}.npy", (np.clip(y, -1, 1) * 32767).astype(np.int16))
            (out / f"{number:05d}.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    print(f"{name}: {total} 曲 ({time.time() - began:.0f} 秒)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("split", "read", "mix"))
    ap.add_argument("name", nargs="?", default="backed")
    ap.add_argument("count", nargs="?", type=int, default=0)
    ap.add_argument("--from", dest="first", type=int, default=0)
    ap.add_argument("--share", default="0/1")
    ap.add_argument("--exam", action="store_true")
    ap.add_argument("--only", default="", help="s = compose.py が作った伴奏だけを使う")
    args = ap.parse_args()
    {"split": split, "read": read, "mix": lambda: mix(args.name, args.count, args.share, args.first, args.exam, args.only)}[args.what]()


if __name__ == "__main__":
    main()
