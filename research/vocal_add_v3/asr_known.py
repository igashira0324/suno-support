"""歌詞が分かっている曲を書き起こして、かなの誤り率 (挿入も数える) を出す。CPU・低優先度。

    python asr_known.py --model small|large-v3-turbo wav [wav ...]
歌詞は同じフォルダの events.jsonl (ACE Music の metadata) から取る。--lyrics FILE でも渡せる。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "server"), str(HERE.parent / "vocal_add_v2")]


def low_priority() -> None:
    """ほかの作業 (GPU ジョブの CPU 側など) を邪魔しない。"""
    if os.name == "nt":
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)


def lyrics_for(wav: Path) -> str:
    for line in open(wav.parent / "events.jsonl", encoding="utf-8"):
        e = json.loads(line)
        if e.get("event") == "metadata":
            return e["condition"]["lyrics"]
    return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("wavs", nargs="+")
    ap.add_argument("--model", default="small")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--lyrics")
    args = ap.parse_args()
    low_priority()
    import torch
    torch.set_num_threads(args.threads)
    import whisper
    from lyrics_ja import process_line
    from v2lib import WHISPER_DIR, edit_distance, kana_of
    model = whisper.load_model(args.model, device="cpu", download_root=str(WHISPER_DIR))
    for w in map(Path, args.wavs):
        text = Path(args.lyrics).read_text(encoding="utf-8") if args.lyrics else lyrics_for(w)
        lines = [s for s in text.splitlines() if s.strip() and not re.fullmatch(r"\s*\[.*\]\s*", s)]
        target = kana_of("".join(process_line(s).kana for s in lines))
        res = model.transcribe(str(w), language="ja", fp16=False, condition_on_previous_text=False, temperature=0.0)
        heard = kana_of("".join(process_line(s["text"]).kana for s in res["segments"] if s["text"].strip()))
        print(json.dumps({"wav": str(w), "model": args.model, "target_len": len(target),
                          "cer": round(edit_distance(target, heard) / max(1, len(target)), 3),
                          "target": target, "heard": heard,
                          "segments": [[round(s["start"], 1), round(s["end"], 1), s["text"]] for s in res["segments"]]},
                         ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
