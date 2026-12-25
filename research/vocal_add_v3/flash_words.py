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
from typing import Dict, List

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "vocal_add_v4"), str(HERE.parent / "vocal_add_v2"), str(HERE.parents[1] / "server"), str(HERE)]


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
        by_score.setdefault((base / name / "score.json").read_text(encoding="utf-8"), []).append(name)
    with Lease():
        for score, names in by_score.items():
            for name, found in read_words([(name, base / name / args.file) for name in names], json.loads(score), args.models).items():
                (base / name / f"words{'' if args.file == 'vocal.wav' else '_' + Path(args.file).stem}.json").write_text(
                    json.dumps({"file": args.file, **found}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
