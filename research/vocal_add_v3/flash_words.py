"""flash_fit.py で伴奏に合わせた歌を 1 行ずつ書き起こし、歌詞とのかなの誤り率を 2 つのモデルで測る。GPU を使う。

    server/venv flash_words.py ov_xxxxxxxx band_1 [piano_1 …] [--file vocal.wav]

片方のモデルで候補を選んだら、数字はもう片方で読むこと (同じモデルで選んで測ると、甘い数字になる)。
聴き取り方は vocal_add_v4/judge.py と同じ (行をまとめて GPU に渡すので、1 本 5 秒ほど)。
出力: work/fs_<ov_…>/<名前>/words.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Set

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "vocal_add_v4"), str(HERE.parent / "vocal_add_v2"), str(HERE.parents[1] / "server"), str(HERE)]


WRONG = 0.34                                      # 仮名の誤りが、どのモデルでもこれを超える行は、違う言葉に聞こえる (片方だけなら、聞き取りの癖)。テイクを選ぶときの線


def wrong_lines(words: dict, over: float = WRONG) -> Set[int]:
    """words.json から、違う言葉に聞こえる行の番号。"""
    heard = [{r["line"]: r["err"] / max(1, len(r["want"])) for r in found["lines"]} for found in words.values() if isinstance(found, dict)]
    return {k for k in heard[0] if min(h[k] for h in heard) > over} if heard else set()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--file", default="vocal.wav")
    ap.add_argument("--models", nargs="+", default=["large-v3-turbo", "small"])
    args = ap.parse_args()
    from flash_song import Lease
    from judge import read_words
    base = HERE / "work" / f"fs_{args.task}"
    by_score: Dict[str, List[str]] = {}                                        # 同じ楽譜を歌ったものは、まとめて聴き取る
    for name in args.names:
        score = (base / name / "score.json").read_text(encoding="utf-8")
        if any(sec["notes"] for sec in json.loads(score)["sections"]):         # choir_fill.py の、歌い直す行が無かったものは飛ばす
            by_score.setdefault(score, []).append(name)
    if not by_score:
        return
    with Lease():
        for score, names in by_score.items():
            for name, found in read_words([(name, base / name / args.file) for name in names], json.loads(score), args.models).items():
                (base / name / f"words{'' if args.file == 'vocal.wav' else '_' + Path(args.file).stem}.json").write_text(
                    json.dumps({"file": args.file, **found}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
