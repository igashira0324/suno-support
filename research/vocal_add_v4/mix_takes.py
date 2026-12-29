"""歌い直しの候補 (テイク) から、気になる行だけを、別の歌に替える。アプリの「ミキサー」と mix_engineer.py が使う。

1 曲につき、同じ楽譜で 8 回か 16 回歌わせてあり、comp.py が、言葉・音程・雑音などの点数で、行ごとに 1 つを選んでいる。点数は耳の代わりにはならないので、
聴いて気に入らない行は、残りの候補から選べるようにした (録音の現場の「テイク選び」)。歌わせ直さないので、GPU は使わない。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np

HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
if str(HERE) not in sys.path:
    sys.path.append(str(HERE))
SR = 48000
AROUND = 1.0                                      # 1 行だけを取り出して音作りをするときに、前後に付ける長さ (秒)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def lines_in(job: dict, task: str) -> Dict[int, List[dict]]:
    from judge import lines_of
    return lines_of(read(V3 / f"fs_{task}" / job["voice"] / "score.json"))


def heard_in(folder: Path) -> Dict[str, Dict[int, dict]]:
    """{聞き取りのモデル: {行: 結果}}"""
    return {p.stem.removeprefix("comp_"): {r["line"]: r for r in read(p)["lines"]} for p in sorted(folder.glob("comp_*.json"))}


def choices(task: str, voice: str) -> Dict[str, List[dict]]:
    """行ごとの候補 {行: [{number, name, wrong, heard, off, used}, …]}。voice = 仕上げに使う歌 (best_…)。候補の残っていない曲や、キャラクターの声は、空。
    wrong = 聞き違えられた文字の数、heard = そのときに聞こえた言葉、off = 楽譜の高さから外れている時間の割合、used = 点数で選ばれているもの。"""
    from comp import off_pitch
    base = HERE / "work" / task
    job = read(base / voice / "job.json") if (base / voice / "job.json").exists() else {}
    if not job.get("chosen"):
        return {}
    lines, out = lines_in(job, task), {}
    for k, name in enumerate(job["takes"]):
        folder = base / name
        if not all((folder / x).exists() for x in ("render.wav", "render.f0.npy")):
            continue
        heard, f0 = heard_in(folder), np.load(folder / "render.f0.npy")
        for line, notes in lines.items():
            rows = [r[line] for r in heard.values() if line in r]
            worst = max(rows, key=lambda r: r["err"], default={"err": 0})
            out.setdefault(str(line), []).append({"number": k + 1, "name": name, "wrong": int(worst["err"]), "heard": worst.get("text", worst.get("heard", "")) if worst["err"] else "",
                                                  "off": round(off_pitch(f0, 100, notes), 3), "used": job["chosen"].get(str(line)) == k})
    return {line: rows for line, rows in out.items() if any(r["used"] for r in rows) and len(rows) > 1}


def build(task: str, voice: str, picks: Dict[str, str], name: str) -> str:
    """picks = {行: 候補の名前} の行だけを差しかえた歌を、work/<曲>/<name>/ に作って、その名前を返す。差しかえる行が無ければ、もとの歌 (voice) のまま。ほかの行は、つなぎ目の 0.05 秒を除いて、1 サンプルも変わらない。
    言葉と高さの読み取りは、候補ごとに済んでいるものを並べ直すので、聞き取りをやり直さない。"""
    import soundfile as sf
    from comp import join
    base = HERE / "work" / task
    job = read(base / voice / "job.json")
    lines = lines_in(job, task)
    picks = {line: take for line, take in picks.items() if line in {str(x) for x in lines} and take in job["takes"] and job["takes"][job["chosen"][line]] != take}
    if not picks:
        return voice
    names = [voice, *dict.fromkeys(picks.values())]
    which = [names.index(picks[str(x)]) if str(x) in picks else 0 for x in lines]
    sound = lambda x: sf.read(str(base / x / "render.wav"), dtype="float32", always_2d=True)[0].T  # noqa: E731
    out, cuts = join([sound(x) for x in names], which, lines)
    pitch = [np.load(base / x / "render.f0.npy") if (base / x / "render.f0.npy").exists() else None for x in names]
    into = base / name
    into.mkdir(exist_ok=True)
    sf.write(str(into / "render.wav"), out.T, SR, subtype="PCM_24")
    if all(x is not None for x in pitch):
        f0, marks = pitch[0].copy(), [(0, which[0]), *cuts, (out.shape[1], 0)]
        for (at, k), (end, _) in zip(marks, marks[1:]):
            span = slice(int(at / SR * 100), int(end / SR * 100))
            got = pitch[k][span]
            f0[span][:len(got)] = got
        np.save(into / "render.f0.npy", f0)                                               # 音より新しければ、f0_track はこれを使う
    else:
        (into / "render.f0.npy").unlink(missing_ok=True)
    was, new = read(base / voice / "judge.json")["words_mix"], {}
    heard = {take: heard_in(base / take) for take in names[1:]}
    for model, found in was.items():
        rows = [heard[picks[str(r["line"])]].get(model, {}).get(r["line"]) if str(r["line"]) in picks else r for r in found["lines"]]
        rows = [r for r in rows if r]                                                     # その候補を、このモデルで聞き取っていなければ、数えない
        new[model] = {**found, "lines": rows, "cer": round(sum(r["err"] for r in rows) / max(1, sum(len(r["want"]) for r in rows)), 3)}
    put = lambda file, what: (into / file).write_text(json.dumps(what, ensure_ascii=False, indent=1), encoding="utf-8")  # noqa: E731
    put("judge.json", {"words_mix": new})
    put("job.json", {**job, "chosen": {**job["chosen"], **{line: job["takes"].index(take) for line, take in picks.items()}}, "of": voice, "picks": picks})
    return name


def line_sound(task: str, name: str, start: float, end: float, mixed: dict, tempo: float, chorus: bool, like: np.ndarray) -> np.ndarray:
    """候補 name の、start〜end 秒。仕上げの歌と同じ音作りをして、like (いまの仕上げの、同じ所の歌) と同じ大きさにそろえる。mixed = AI ミックスの mix.json。響きは含まない。"""
    import soundfile as sf
    from mix_engineer import times, treble
    from produce import widen
    from vocal_chain import chain
    path = HERE / "work" / task / name / "render.wav"
    a, b = round(start * SR), round(end * SR)
    lead = min(a, round(AROUND * SR))
    with sf.SoundFile(str(path)) as f:
        f.seek(a - lead)
        x = f.read(b - a + lead + round(AROUND * SR), dtype="float32", always_2d=True).T
    x = np.repeat(x, 2, 0) if len(x) == 1 else x[:2]
    shade, wide = mixed["note"]["shade"] + mixed["faders"]["shade"], mixed["faders"]["wide"] + (1.5 if chorus else -1.5)
    x = x + treble(x) * (times(shade) - 1)
    x, _, _ = chain(x, tempo, density=0.6, echo=0.0, bright=0.0)
    x = (x + widen(x, 0.0) * times(wide))[:, lead:lead + b - a]
    x = np.pad(x, ((0, 0), (0, max(0, like.shape[1] - x.shape[1]))))[:, :like.shape[1]]
    loud = lambda y: np.sqrt(np.mean(y[:, (e := np.abs(y).max(0)) > 0.05 * max(1e-9, e.max())] ** 2)) if y.size else 1.0  # noqa: E731
    return x * np.float32(loud(like) / max(1e-9, loud(x)))
