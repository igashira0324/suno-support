"""歌い回しを加えて (ornament.py) 言葉が聞き取りにくくなった行だけを、加える前の歌に戻す。CPU だけ。

    server/venv keep_clear.py ov_xxxxxxxx 加えたあと 加える前 --out 名前 [--worse 2]

先に、両方の版を flash_words.py で書き起こしておく。すべてのモデルのかなの誤りを足して、--worse 文字以上ふえた行を戻す。
深いしゃくりや、音量を大きく落とす終わり方は、短い音の続く行では言葉をぼかすことがある。どの行がそうなるかは、聞き取ってみないと分からない。
出力: ../vocal_add_v3/work/fs_<ov_…>/<out>/{voice.wav, vocal.wav, mix.wav, score.json, clear.json}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
V3 = HERE.parent / "vocal_add_v3" / "work"
FADE = 0.03


def errors(words: dict) -> Dict[int, int]:
    """words.json → {行: かなの誤りの数 (全モデルの和)}。

    歌詞を聞き取り終えたあとに続く余分は、数えない。行のあとの休みで、歌っていない言葉を書き足すことがあり、歌の不明瞭さとは関係がない。
    """
    from judge import kana_errors
    out: Dict[int, int] = {}
    for found in words.values():
        if isinstance(found, dict):
            for r in found["lines"]:
                out[r["line"]] = out.get(r["line"], 0) + min(kana_errors(r["want"], r["heard"][:k]) for k in range(len(r["heard"]) + 1))
    return out


def worse_lines(after: dict, before: dict, least: int = 2) -> List[int]:
    a, b = errors(after), errors(before)
    return sorted(k for k in a if a[k] - b.get(k, 0) >= least)


def swap(after: np.ndarray, before: np.ndarray, sr: int, score: dict, lines: List[int]) -> np.ndarray:
    """lines の行だけ before の音にする。行のあいだの休みの真ん中で入れ替える。"""
    n = min(len(after), len(before))
    use = np.zeros(n, np.float32)
    rows: Dict[int, list] = {}
    for s in score["sections"]:
        for x in s["notes"]:
            rows.setdefault(x["line"], []).append(x)
    spans = sorted((min(x["start"] for x in v), max(x["end"] for x in v), k) for k, v in rows.items())
    for i, (a, b, k) in enumerate(spans):
        if k in lines:
            left = (spans[i - 1][1] + a) / 2 if i else 0.0
            right = (b + spans[i + 1][0]) / 2 if i + 1 < len(spans) else n / sr
            use[int(left * sr):int(right * sr)] = 1.0
    size = int(FADE * sr)
    use = np.convolve(np.pad(use, size, mode="edge"), np.ones(size) / size, "same")[size:size + n].astype(np.float32)
    return after[:n] * (1 - use) + before[:n] * use


def main() -> None:
    import soundfile as sf
    from ornament import save
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("after")
    ap.add_argument("before")
    ap.add_argument("--out", required=True)
    ap.add_argument("--worse", type=int, default=2)
    a = ap.parse_args()
    base = V3 / f"fs_{a.task}"
    read = lambda name, file: json.loads((base / name / file).read_text(encoding="utf-8"))  # noqa: E731
    lines = worse_lines(read(a.after, "words.json"), read(a.before, "words.json"), a.worse)
    (x, sr), (y, _) = (sf.read(str(base / n / "voice.wav"), dtype="float32", always_2d=True) for n in (a.after, a.before))
    score = read(a.after, "score.json")
    into = save(a.task, a.out, swap(x.mean(1), y.mean(1), sr, score, lines), sr, score)
    (into / "clear.json").write_text(json.dumps({"after": a.after, "before": a.before, "lines": lines}), encoding="utf-8")
    print(f"{a.out}: 加える前に戻した行 {lines or 'なし'}")


if __name__ == "__main__":
    main()
