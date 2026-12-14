"""melody.json を DiffSinger (コシラズ) で歌わせる。CPU だけで動く。

    python render_svs.py [--melody work/melody.json] [--out work/vocal_dry.wav] [--expr 0.8] [--seed 0]

フレーズは PHRASE_GAP 以上の空きで区切る。出力は曲の長さぶんのモノラル WAV (曲頭 = 0 秒)。
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from v2lib import WORK, voice

PHRASE_GAP = 0.25
# 歌詞の同じ行の中の空きは息継ぎにしない (前の音符を次の音符の頭まで伸ばす)。
# 仮歌の切れ目をそのまま使うと「てこ|う」「にみゃ|く」のように語の途中で息継ぎしていた (2026-12-10)。
LEGATO_MAX_GAP = 1.6
WORD_BREATH = 0.35     # 文節の切れ目でこれ以上あいていれば、伸ばさずに息継ぎにする


def phrases_from(melody: dict, legato: bool = True):
    from diffsinger_engine import SungNote
    notes = [n for sec in melody["sections"] for n in sec["notes"]]
    notes.sort(key=lambda n: n["start"])
    phrases, cur, cur_line, prev_word_end = [], [], None, False
    for n in notes:
        gap = n["start"] - cur[-1].end if cur else 0.0
        same_line = legato and n.get("line") is not None and n.get("line") == cur_line
        # v4 の楽譜は文節の終わり (word_end) を持つ。文節の切れ目の休みは息継ぎとして残し、語の途中だけつなぐ
        breath_ok = prev_word_end and gap >= WORD_BREATH
        if cur and same_line and 0 < gap < LEGATO_MAX_GAP and not breath_ok:
            cur[-1].end = n["start"]
            gap = 0.0
        cur_line = n.get("line")
        prev_word_end = bool(n.get("word_end", False))
        if cur and gap >= PHRASE_GAP:
            phrases.append(cur)
            cur = []
        cur.append(SungNote(start=n["start"], end=n["end"], pitch=int(n["pitch"]),
                            kana=n["kana"], phonemes=list(n["phonemes"])))
    if cur:
        phrases.append(cur)
    return phrases


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--melody", default=str(WORK / "melody.json"))
    ap.add_argument("--out", default=str(WORK / "vocal_dry.wav"))
    ap.add_argument("--expr", type=float, default=0.8)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    np.random.seed(args.seed)
    melody = json.loads(Path(args.melody).read_text(encoding="utf-8"))
    phrases = phrases_from(melody)
    v = voice()
    t0 = time.time()
    song = v.render_song(phrases, melody["duration"], expressiveness=args.expr,
                         on_phrase=lambda i, n: print(f"\r phrase {i + 1}/{n}", end="", flush=True))
    print()
    sf.write(args.out, song, v.sample_rate, subtype="PCM_24")
    print(json.dumps({"out": args.out, "phrases": len(phrases),
                      "notes": sum(len(p) for p in phrases), "sr": v.sample_rate,
                      "seconds": round(time.time() - t0, 1)}))


if __name__ == "__main__":
    main()
