"""伴奏の小節・和音に合わせて書いた楽譜 (compose_song.py) を、ACE Music v1 Flash に通しで歌わせる。GPU を使う。

    acemusic/.venv flash_song.py ov_xxxxxxxx --styles band solo --seeds 1 [--sections 0 1 2]

曲をそのまま再現するのではなく、歌の無い所を詰めた短い版 (前奏 2 小節、間奏 2 小節まで) を作らせる。
歌は後で行ごとに元の伴奏へ合わせ直す (flash_fit.py)。モデルは読み込んだまま、続けて何本も作る。
何本も作るときは、全部の曲の「書く」段を横に並べて一度に進め、そのあと 1 本ずつ音にする (74 秒の歌 6 本で 402 → 188 秒。2026-12-25、RTX 3060)。
並べる仕組みは acemusic に足した部品 (research/acemusic_speed)。部品が無いときや失敗したときは、1 本ずつ作る。FLASH_TOGETHER=0 でも同じ。
出力: work/fs_<ov_…>/<style>_<seed>/{score.abc, layout.json, music.wav}
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Sequence, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ACE = ROOT / "acemusic"
sys.path[:0] = [str(ACE), str(ROOT / "server"), str(HERE)]
os.environ.update(FLASH_LM_GPU="1", ACEMUSIC_LOW_VRAM="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
from gpu_turn import Lease  # noqa: E402

VOICE = "a clear, expressive young female lead vocal singing in Japanese, close and dry in the mix"
STYLES = {
    "band": f"An emotional J-pop song with {VOICE}, over soft piano, clean electric guitar, bass and a steady pop drum beat. "
            "No backing vocals, no harmonies.",
    "piano": f"An intimate J-pop piano ballad: {VOICE}, accompanied only by a quiet, sparse felt piano. "
             "No drums, no bass, no guitar, no strings, no backing vocals, no harmonies.",
    "solo": "An a cappella recording of a single young female J-pop singer. Only one dry, close-miked, expressive lead vocal in Japanese, "
            "completely unaccompanied: no instruments, no drums, no backing vocals, no harmonies, no reverb. Studio vocal stem.",
}
HEAD = ('X:1\nT:\nM:4/4\nL:1/16\nQ:1/4=%d\nV: Vocal clef=treble name="Vocal Melody" snm="Vocal"\n'
        'V: Ins clef=treble name="Ins Melody" snm="Inst."\nK:%s\n')
LABEL = {"verse": "verse", "pre": "pre-chorus", "chorus": "chorus", "bridge": "bridge", "outro": "outro"}
LENGTHS = (16, 12, 8, 6, 4, 3, 2, 1)                     # 採譜の書式で 1 個の音符に許される長さ
SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
NAMES = {"sharp": [("C", ""), ("C", "^"), ("D", ""), ("D", "^"), ("E", ""), ("F", ""), ("F", "^"), ("G", ""), ("G", "^"),
                   ("A", ""), ("A", "^"), ("B", "")],
         "flat": [("C", ""), ("D", "_"), ("D", ""), ("E", "_"), ("E", ""), ("F", ""), ("G", "_"), ("G", ""), ("A", "_"),
                  ("A", ""), ("B", "_"), ("B", "")]}
Note = Tuple[int, int, int]                              # (始まり, 長さ, MIDI)  1/16 単位
AT_ONCE = 8                                              # 横に並べて書く曲の数の上限 (GPU のメモリーは 1 本 130 MB ほど)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# ── 楽譜を書く ───────────────────────────────────────────────────────────
def moved(chord: str, steps: int) -> str:
    if not steps:
        return chord
    minor = chord.endswith("m")
    root = chord[:-1] if minor else chord
    at = (SHARP.index(root) if root in SHARP else FLAT.index(root)) + steps
    return FLAT[at % 12] + ("m" if minor else "")


def pitch_text(midi: int, signature: dict, marks: dict, flats: bool) -> str:
    """調号とその小節の臨時記号を踏まえた ABC の音名。marks は書き換える。"""
    letter, sign = NAMES["flat" if flats else "sharp"][midi % 12]
    want = {"^": 1, "_": -1, "": 0}[sign]
    now = marks.get(letter, signature.get(letter, 0))
    text = "" if want == now else {1: "^", -1: "_", 0: "="}[want]
    if text:
        marks[letter] = want
    octave = (midi - want) // 12 - 1                    # 音名の属するオクターブ (C4 = 60 → 4)
    return text + (letter + "," * (4 - octave) if octave <= 4 else letter.lower() + "'" * (octave - 5))


def pieces(units: int) -> List[int]:
    out = []
    while units:
        out.append(next(x for x in LENGTHS if x <= units))
        units -= out[-1]
    return out


def bars_text(notes: Sequence[Note], chords: Sequence[Sequence[str]], key: str, flats: bool, signature: dict) -> List[str]:
    """歌の声部を小節ごとに書く。和音は変わる所だけに付け、音符は小節と和音の境目でタイにして切る。"""
    out = []
    for b, names in enumerate(chords):
        cuts = [0, 16] if names[0] == names[1] else [0, 8, 16]
        marks: dict = {}
        text = ""
        for a, z, name in zip(cuts, cuts[1:], names):
            text += f'"{name}"'
            at = b * 16 + a
            while at < b * 16 + z:
                hit = next((n for n in notes if n[0] <= at < n[0] + n[1]), None)
                if hit is None:
                    until = min([n[0] for n in notes if n[0] > at] + [b * 16 + z])
                    text += "".join("z" + (str(x) if x > 1 else "") for x in pieces(until - at))
                    at = until
                    continue
                until = min(hit[0] + hit[1], b * 16 + z)
                parts = pieces(until - at)
                for k, x in enumerate(parts):
                    tie = k < len(parts) - 1 or until < hit[0] + hit[1]
                    text += pitch_text(hit[2], signature, marks, flats) + (str(x) if x > 1 else "") + ("-" if tie else "")
                at = until
        out.append(text)
    return out


def layout(task: str, wanted: Sequence[int], gap: int, lead: int) -> dict:
    """歌の無い所を詰めた楽譜と、各セクションが楽譜の何小節目に来るか。"""
    from flash_lm import key_signature, read_voice
    source = HERE / "work" / f"cs_{task}"
    p, drafts = read(source / "plan.json"), read(source / "drafts.json")
    tempo, signature = round(p["tempo"]), key_signature(p["key"])
    chosen = [s for k, s in enumerate(p["sections"]) if not wanted or k in wanted]
    ids = [k for k in range(len(p["sections"])) if not wanted or k in wanted]
    body, sections, at, lyrics = "", [], 0, []
    rest = lambda names: "|".join(f'"{n}"z16' for n in names) + "|"  # noqa: E731

    def block(label: str, bars: List[str]) -> str:
        text = f"% {label}\n" if label else ""
        for k in range(0, len(bars), 4):
            part = bars[k:k + 4]
            text += "V: Vocal\n" + "|".join(part) + "|\nV: Ins\nZ" + (str(len(part)) if len(part) > 1 else "") + "|\n"
        return text

    for n, (k, section) in enumerate(zip(ids, chosen)):
        up = section["transpose"]
        chords = [[moved(c, up) for c in bar] for bar in section["chords"]]
        empty = lead if n == 0 else min(gap, max(0, section["bar"] - chosen[n - 1]["bar"] - chosen[n - 1]["bars"]))
        if empty:
            names = [c[0] for c in chords[-empty:]] if n == 0 else [c[0] for c in chords[:empty]]
            body += block("intro" if n == 0 else "interlude", [f'"{c}"z16' for c in names])
            at += empty
        name = "\n".join(ln["text"] for ln in section["lines"]) + f"/{section['per']}"
        notes = [(s, u, m + up) for s, u, m in drafts["written"][name]["drafts"][0]["notes"]]
        label = LABEL.get(section["kind"], "verse")
        body += block(label, bars_text(notes, chords, p["key"], up != 0, signature))
        sections.append({"section": k, "at": at, "bars": section["bars"], "notes": notes})
        lyrics.append(f"[{label.title()}]\n" + "\n".join(g["text"] for g in section["groups"] if g["text"]))
        at += section["bars"]
    body += block("outro" if chosen[-1]["kind"] != "outro" else "", [f'"{moved(p["sections"][ids[-1]]["chords"][-1][-1], chosen[-1]["transpose"])}"z16'])
    at += 1
    score = HEAD % (tempo, p["key"]) + body
    # 書いた楽譜を読み直して、音符が元のままかを確かめる
    back = read_voice(score, "Vocal", p["key"])
    want = [(s["at"] * 16 + a, u, m) for s in sections for a, u, m in s["notes"]]
    if back != want:
        raise SystemExit(f"楽譜の書き出しが合いません: {[x for x in zip(back, want) if x[0] != x[1]][:3]}")
    return {"task": task, "tempo": tempo, "key": p["key"], "key_name": p["key_name"], "bars": at, "seconds": at * 240.0 / tempo,
            "score": score, "lyrics": "\n\n".join(lyrics), "sections": sections}


# ── 歌わせる ────────────────────────────────────────────────────────────
def write_first(Pipeline):
    """全部の曲を書き終えてから、1 曲ずつ音にする。途中を聴く人はいないので、2 つのモデルが GPU を取り合わないほうが早い。"""
    from threading import Lock
    turn = Lock()

    class WriteFirst(Pipeline):
        def render_ready(self, session, closed, **more):
            if closed:
                with turn:
                    super().render_ready(session, closed, **more)

    return WriteFirst


def sing(pipeline, start, count: int):
    """曲を count 本作り、できたものから (番号, session) を返す。start(番号) が、その曲の session を用意する。"""
    pipeline.workers["lm"].wait_ready()
    at_once, waiting = min(count, pipeline.max_batch), list(range(count))
    while at_once > 1 and len(waiting) > 1:
        group, waiting = waiting[:at_once], waiting[at_once:]
        sessions = [start(k) for k in group]
        pipeline.run_group(sessions)
        for k, session in zip(group, sessions):
            if session.status == "complete":
                yield k, session
            else:                                               # まとめて作れなかった曲は、1 本ずつ作り直す
                print(f"{k + 1} 本目: まとめて作れませんでした ({trouble(session)})。1 本だけで作り直します", flush=True)
                forget(session)
                waiting.append(k)
                at_once = 1
    for k in waiting:
        session = start(k)
        pipeline.run(session)
        yield k, session


def trouble(session) -> str:
    return " / ".join(str(e.get("message")) for e in session.events if e["event"] == "error") or session.status


def forget(session) -> None:
    """途中経過を消す。"""
    for f in session.directory.iterdir():
        f.unlink()
    session.directory.rmdir()


def generate(a) -> None:
    import numpy as np
    from transformers import AutoTokenizer
    from acemusic.audio_output import committed_pcm, write_wav
    from acemusic.backend import add_model_arguments, worker_commands
    from acemusic.lm import contract
    from acemusic.options import validate_options
    from acemusic.pipeline import Pipeline
    from acemusic.session import Session

    models = ACE / "models"
    parts = [(f"{a.name}s{k}_", [k]) for k in a.sections] if a.each else [(a.name, a.sections)]
    plans = [(name, layout(a.task, wanted, a.gap, a.lead)) for name, wanted in parts]
    for _, plan in plans:
        print(plan["score"], plan["lyrics"], f"{plan['bars']} bars, {plan['seconds']:.0f} s", sep="\n", flush=True)
    if a.dry:
        return
    tokenizer = AutoTokenizer.from_pretrained(models / "lm-int8", extra_special_tokens={})
    parser = argparse.ArgumentParser()
    add_model_arguments(parser)
    commands = worker_commands(parser.parse_args([f"--models={models}", "--bits=8", "--lm-backend=nanovllm",
                                                  f"--target={models / 'lm-int8'}"]))
    base = HERE / "work" / f"fs_{a.task}"
    base.mkdir(parents=True, exist_ok=True)
    songs = [(name, plan, style, seed) for (name, plan), style in getattr(a, "jobs", None) or [(p, s) for p in plans for s in a.styles] for seed in a.seeds]

    def start(k: int) -> Session:
        _, plan, style, seed = songs[k]
        caption = STYLES[style]
        options = validate_options(dict(caption=caption, lyrics=plan["lyrics"], seed=seed, duration=plan["seconds"] + 4,
                                        abc=True, music=True, sampler="ab3", steps=15, cfg_scale=1, fixed_window=True,
                                        streaming=True))
        fields = {"bpm": plan["tempo"], "caption": caption, "duration": round(plan["seconds"]),
                  "keyscale": plan["key_name"], "language": "ja", "timesignature": "4"}
        written = "<think>\n" + "".join(f"{key}: {v}\n" for key, v in fields.items()) + "</think>"
        chat = contract.build_chat_prompt(contract.prepare_user_prompt(caption, plan["lyrics"])
                                          + "\n\n# Reference\nnone\nuse_abc: true")
        prefix = tokenizer.encode(chat + written + "\n<abc>\n" + plan["score"] + "\n</abc>\n\n", add_special_tokens=False)
        session = Session(base, options)
        session.state = {
            "stage": "music", "prefix": prefix, "ids": [], "music_tokens": [], "plan": written, "metadata": fields,
            "condition": {"caption": caption, "lyrics": plan["lyrics"], "duration_seconds": plan["seconds"],
                          "bpm": plan["tempo"], "timesignature": "4", "keyscale": plan["key_name"],
                          "vocal_language": "ja", "caption_source": "cot"}}
        return session

    def finish(k: int, session: Session) -> None:
        """できた曲の音量をそろえて書き出す (CPU で 3 秒)。途中経過は要らないので消す。"""
        name, plan, style, seed = songs[k]
        out = base / f"{name}{style}_{seed}"
        out.mkdir(exist_ok=True)
        audio = np.array(committed_pcm(session.pcm))            # 開いたままだと途中経過を消せない
        peak = float(np.abs(audio).max())
        audio /= max(1.0, peak)                                 # 1 を超えた波形をそのまま書くと音が割れる
        write_wav(audio, out / "music.wav")
        (out / "score.abc").write_text(plan["score"], encoding="utf-8")
        (out / "layout.json").write_text(json.dumps({**plan, "style": style, "seed": seed, "caption": STYLES[style]}, ensure_ascii=False), encoding="utf-8")
        forget(session)
        print(f"{out.name}: {len(audio) / 48000:.1f} s of music, peak {peak:.2f} ({time.time() - began:.0f}s)\n", end="", flush=True)

    together = len(songs) > 1 and os.environ.get("FLASH_TOGETHER") != "0"
    os.environ["ACEMUSIC_NANOVLLM_LANES"] = str(min(len(songs), AT_ONCE) if together else 1)
    with Lease():
        began = time.time()
        pipeline = (write_first(Pipeline) if together else Pipeline)(commands, base / "logs", quiet=True)
        with ThreadPoolExecutor(3) as pool:                     # 書き出しは 3 本ずつ、裏で行う。GPU はそのあいだに次の曲か片づけに進む
            saved = []
            try:
                for k, session in sing(pipeline, start, len(songs)):
                    if session.status == "complete":
                        saved.append(pool.submit(finish, k, session))
                    else:
                        print(f"{songs[k][2]}_{songs[k][3]}: {session.status} {trouble(session)}", flush=True)
            finally:
                pipeline.close()
            for one in saved:
                one.result()                                    # 書き出しで起きた失敗を、ここで伝える


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--styles", nargs="+", choices=tuple(STYLES), default=["band"])
    ap.add_argument("--seeds", nargs="+", type=int, default=[1])
    ap.add_argument("--sections", nargs="*", type=int, default=[], help="歌わせるセクションの番号 (0 から)。省くと曲全体")
    ap.add_argument("--each", action="store_true", help="--sections を 1 つずつ別々に歌わせる (出力は s<番号>_… )")
    ap.add_argument("--gap", type=int, default=2)
    ap.add_argument("--lead", type=int, default=2)
    ap.add_argument("--name", default="", help="出力フォルダの名前の前に付ける")
    ap.add_argument("--dry", action="store_true", help="楽譜を書くだけ")
    generate(ap.parse_args())
