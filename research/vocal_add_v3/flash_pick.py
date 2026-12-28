"""伴奏に合わせ終えた何本かのテイク (flash_fit.py → flash_words.py) から、行ごとに良いものを選んで 1 本の歌につなぐ。

    server/venv flash_pick.py ov_xxxxxxxx full_piano_1 full_piano_2 … [--by large-v3-turbo] [--out pick]

最初に書くテイクは曲全体を歌ったもの。続くテイクは、一部のセクションだけを歌ったものでもよい。
行の点 = かなの誤り率 + 楽譜と違う音の割合 / 2 + 時刻のずれ。どの聞き取りモデルでも違う言葉に聞こえる行は、ほかに歌えたテイクがあるかぎり選ばない。
テイクが違うと声も少し違うので、つなぎ替えには罰を付け、声が似ていないテイクほど重くする。行のあいだの休みの真ん中でつなぐ。
楽譜に行が 1 つも無いテイク (choir_fill.py の、歌い直しが要らなかったもの) は、無いものとして扱う。
選ぶのに使った Whisper のモデルとは別のモデルで、できた歌を測り直すこと (flash_words.py ov_… pick)。
出力: work/fs_<ov_…>/<out>/{voice.wav, vocal.wav, mix.wav, score.json, pick.json}
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from collections import defaultdict
from pathlib import Path
from typing import List

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]

import numpy as np  # noqa: E402

from flash_words import wrong_lines  # noqa: E402

SWITCH, UNLIKE = 0.04, 0.6                       # つなぎ替えの罰と、声の似ていなさ (1 − 類似度) に掛ける重み
OTHER_WORDS = 3.0                                # 違う言葉を歌っている行の罰。take_cost.py --avoid (前の版と同じテイクを使う罰、1.0) より重い。軽いと、左右で違うテイクを使うために、違う言葉のほうを選ぶ
FADE = 0.03


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def lines_of(score: dict) -> list:
    """[(行, 歌い出し, 歌い終わり)] を時刻順に。"""
    found = defaultdict(list)
    for sec in score["sections"]:
        for n in sec["notes"]:
            found[n["line"]].append(n)
    return sorted(((lid, min(n["start"] for n in ns), max(n["end"] for n in ns)) for lid, ns in found.items()), key=lambda x: x[1])


def way_through(here: np.ndarray, move: np.ndarray) -> List[int]:
    """here = 点 (テイク × 行)、move = テイクからテイクへつなぎ替える罰。合計がいちばん小さくなる、行ごとのテイクの番号。"""
    best, back = here[:, 0].copy(), []
    for k in range(1, here.shape[1]):
        way = best[:, None] + move
        back.append(np.argmin(way, axis=0))
        best = way.min(axis=0) + here[:, k]
    path = [int(np.argmin(best))]
    for step in reversed(back):
        path.append(int(step[path[-1]]))
    return path[::-1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--by", default="large-v3-turbo")
    ap.add_argument("--out", default="pick")
    ap.add_argument("--level", type=float, default=3.0)
    ap.add_argument("--extra", type=Path, help="行の点に足す表 {テイク: {行: 点}} (JSON)。歌い方の良し悪しなど")
    args = ap.parse_args()
    import pyloudnorm
    import soundfile as sf

    import resing
    from overlay_sections import voice_embedding, voice_similarity

    base = HERE / "work" / f"fs_{args.task}"
    plan = read(HERE / "work" / f"cs_{args.task}" / "plan.json")
    args.names = [n for n in args.names if lines_of(read(base / n / "score.json"))]
    takes, lines = [], lines_of(read(base / args.names[0] / "score.json"))
    for name in args.names:
        folder = base / name
        sung = {x[0] for x in lines_of(read(folder / "score.json"))}
        assert sung <= {x[0] for x in lines}, "行の並びが違うテイクです"
        heard, fitted = read(folder / "words.json"), read(folder / "fit.json")
        words, other = {r["line"]: r for r in heard[args.by]["lines"]}, wrong_lines(heard)
        each, cost = fitted["each"], []
        for lid, a, b in lines:
            if lid not in sung:                                    # このテイクは、この行を歌っていない
                cost.append((np.inf, 0.0, 0.0))
                continue
            mine = [e for e in each if a - 0.05 <= e[1] < b]
            wrong = np.mean([e[2] is not None and abs(e[2]) >= 0.6 for e in mine]) if mine else 1.0
            late = np.mean([min(1.0, max(0.0, abs(e[3]) - 40) / 160) for e in mine]) if mine else 1.0
            cost.append((words[lid]["err"] / max(1, len(words[lid]["want"])), float(wrong), float(late)))
        voice, sr = sf.read(str(folder / "voice.wav"), dtype="float32")
        # 大きさは最初のテイクにそろえる。一部だけのテイクもあるので、同じ行どうしの差の中央値で合わせる
        size = lambda x: np.array([10 * np.log10(np.mean(x[int(a * sr):int(b * sr)] ** 2) + 1e-9) for lid, a, b in lines if lid in sung])  # noqa: E731
        gain = float(np.median(size(takes[0]["voice"]) - size(voice))) if takes else -20.0 - pyloudnorm.Meter(sr).integrated_loudness(voice)
        takes.append({"name": name, "cost": cost, "voice": voice * np.float32(10 ** (gain / 20)), "who": voice_embedding(folder / "voice.wav"), "other": other, "synth": fitted.get("synth", False)})
    alike = np.array([[1.0 if a is b or a["synth"] or b["synth"] else (voice_similarity(a["who"], b["who"]) or 0.0) for b in takes] for a in takes])        # 歌い直した行の声は、あとの voice_swap.py でそろえる
    print("声の類似度\n" + "\n".join("  " + " ".join(f"{x:.2f}" for x in row) for row in alike))

    move = np.where(np.eye(len(takes), dtype=bool), 0.0, SWITCH + UNLIKE * (1 - alike))
    here = np.array([[c[0] + 0.5 * c[1] + 0.3 * c[2] for c in t["cost"]] for t in takes])        # テイク × 行
    here += OTHER_WORDS * np.array([[lid in t["other"] for lid, _, _ in lines] for t in takes])
    if args.extra:
        extra = read(args.extra)
        here += np.array([[extra[t["name"]].get(str(lid), 0.0) for lid, _, _ in lines] for t in takes])
    assert np.isfinite(here.min(axis=0)).all(), "どのテイクも歌っていない行があります"
    path = way_through(here, move)

    out = np.zeros(max(len(t["voice"]) for t in takes), np.float32)
    edges = [0.0] + [(b + max(b, a2)) / 2 for (_, _, b), (_, a2, _) in zip(lines, lines[1:])] + [len(out) / sr]
    fade = int(FADE * sr)
    for k, t in enumerate(path):                                   # 同じテイクが続く所はそのままつながる (和が 1 になる重ね方)
        a, b = int(edges[k] * sr), int(edges[k + 1] * sr)
        i, j = max(0, a - fade // 2), min(len(takes[t]["voice"]), b + fade // 2)
        piece = takes[t]["voice"][i:j].copy()
        up, down = min(fade, len(piece)), min(fade, len(piece))
        if k:
            piece[:up] *= np.linspace(0, 1, up)
        if k + 1 < len(path):
            piece[-down:] *= np.linspace(1, 0, down)
        out[i:j] += piece

    folder = base / args.out
    folder.mkdir(exist_ok=True)
    sf.write(str(folder / "voice.wav"), out, sr, subtype="PCM_24")
    mixed = resing.mix_over(out, sr, plan["instrumental"], args.level)
    sf.write(str(folder / "vocal.wav"), mixed["vocal"].T, resing.MIX_SR, subtype="PCM_24")
    sf.write(str(folder / "mix.wav"), mixed["mix"].T, resing.MIX_SR, subtype="PCM_24")
    (folder / "score.json").write_text((base / args.names[0] / "score.json").read_text(encoding="utf-8"), encoding="utf-8")
    rows = [{"line": lid, "at": round(a, 1), "take": takes[t]["name"], "words": round(takes[t]["cost"][k][0], 2), "other": lid in takes[t]["other"],
             "others": [round(x["cost"][k][0], 2) if np.isfinite(x["cost"][k][0]) else None for x in takes]}
            for k, ((lid, a, _), t) in enumerate(zip(lines, path))]
    (folder / "pick.json").write_text(json.dumps({"by": args.by, "lines": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("行ごとのテイク:", " ".join(str(t + 1) for t in path), " つなぎ替え", sum(a != b for a, b in zip(path, path[1:])), "回")
    for t, take in enumerate(takes):
        sung = [c for c in take["cost"] if np.isfinite(c[0])]
        print(f"  {take['name']}: 選ばれた行 {path.count(t)}, 語 {np.mean([c[0] for c in sung]):.3f}, 違う音 {np.mean([c[1] for c in sung]):.3f}")


if __name__ == "__main__":
    main()
