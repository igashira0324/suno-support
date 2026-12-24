"""実際の歌 (採譜) と、こちらで書いた旋律の動き方を比べる。compose_song.rate の目安を決めるため。

    acemusic/.venv melody_stats.py            採譜・Flash の自作曲・compose_song の候補 (先頭) を並べる
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE)]

import numpy as np  # noqa: E402


def phrases(notes, rest=4):
    """1/16 で rest 以上の休みで分ける。"""
    out = []
    for n in notes:
        if out and n[0] - (out[-1][-1][0] + out[-1][-1][1]) < rest:
            out[-1].append(n)
        else:
            out.append([n])
    return [p for p in out if len(p) >= 4]


def stats(notes) -> dict:
    lines = phrases(notes)
    p = [n[2] for q in lines for n in q]
    zig = sum(q[i][2] == q[i + 2][2] != q[i + 1][2] and (i + 3 >= len(q) or q[i + 1][2] == q[i + 3][2]) for q in lines for i in range(len(q) - 2))
    total = sum(len(q) - 2 for q in lines)
    heads = [tuple(b[2] - a[2] for a, b in zip(q, q[1:4])) + tuple(b[0] - a[0] for a, b in zip(q, q[1:4])) for q in lines]
    moves = [b[2] - a[2] for q in lines for a, b in zip(q, q[1:])]
    return {"notes": len(p), "phrases": len(lines), "zigzag": round(zig / max(1, total), 3),
            "same_head": round(1 - len(set(heads)) / max(1, len(heads)), 2),
            "span": round(float(np.mean([max(n[2] for n in q) - min(n[2] for n in q) for q in lines])), 1),
            "same": round(np.mean([m == 0 for m in moves]), 2), "steps": round(np.mean([0 < abs(m) <= 2 for m in moves]), 2),
            "thirds": round(np.mean([3 <= abs(m) <= 4 for m in moves]), 2), "leaps": round(np.mean([abs(m) >= 5 for m in moves]), 2),
            "lengths": round(len({n[1] for q in lines for n in q}), 1),
            "eighths": round(np.mean([b[0] - a[0] == 2 for q in lines for a, b in zip(q, q[1:])]), 2)}


def main() -> None:
    from flash_lm import read_voice
    for path in sorted((ROOT / "outputs/yue2").glob("yue2tr_*/transcription/score.abc")):
        text = path.read_text(encoding="utf-8")
        try:
            notes = read_voice(text, "Vocal")
        except Exception as e:  # noqa: BLE001
            print(path.parts[-3], "読めない", repr(e)[:80]); continue
        if len(notes) > 60:
            print("採譜", path.parts[-3][-8:], stats(notes))
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "acemusic/models/lm-int8", extra_special_tokens={})
    for path in sorted((ROOT / "outputs/acemusic").glob("*/state.npz")):
        stack = [json.loads(str(np.load(path, allow_pickle=False)["metadata"]))]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                stack += x.values()
            elif isinstance(x, list) and len(x) > 200 and isinstance(x[0], int):
                x = tokenizer.decode([i for i in x if i < 160000])
            elif isinstance(x, list):
                stack += x
            if isinstance(x, str) and "X:1" in x and "V: Vocal" in x:
                abc = x[x.index("X:1"):].split("</abc>")[0]
                print("自作", path.parts[-2][:8], stats(read_voice(abc, "Vocal")))
                (HERE / "work" / f"own_{path.parts[-2][:8]}.abc").write_text(abc, encoding="utf-8")
                break
    for path in sorted((HERE / "work").glob("cs_*/drafts.json")):
        d = json.loads(path.read_text(encoding="utf-8"))
        notes, at = [], 0
        for w in d["written"].values():
            one = w["drafts"][0]["notes"]
            notes += [(at + n[0], n[1], n[2]) for n in one]
            at += (max(n[0] + n[1] for n in one) // 16 + 2) * 16
        print("候補", path.parts[-2], stats(notes))


if __name__ == "__main__":
    main()
