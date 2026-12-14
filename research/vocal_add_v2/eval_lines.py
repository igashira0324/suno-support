"""歌詞の 1 行ごとに切り出して書き起こす評価 (v2 以降の DiffSinger 版どうしの比較用)。

行の時刻は melody.json の音符 (line 番号) から取る。1 行は数秒なので Whisper の 30 秒窓を超えず、
長い区間で起きた「後半の読み飛ばし」「ご視聴ありがとうございました」の幻聴が起きにくい。
    python eval_lines.py name=path.wav [...] [--melody work/melody.json]
注意: retake.py もほぼ同じ切り方で選んでいるので、retake 版の数字は選択の分だけ甘く出る。
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from v2lib import WHISPER_DIR, WORK, edit_distance, kana_of, save_json


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("items", nargs="+")
    ap.add_argument("--melody", default=str(WORK / "melody.json"))
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--device", default="cpu")
    args = ap.parse_args()
    import whisper
    from lyrics_ja import process_line
    model = whisper.load_model(args.model, device=args.device, download_root=str(WHISPER_DIR))
    mel = json.loads(Path(args.melody).read_text(encoding="utf-8"))
    lines = defaultdict(list)
    for sec in mel["sections"]:
        for n in sec["notes"]:
            lines[n["line"]].append(n)
    spans = []
    for lid in sorted(lines):
        ns = lines[lid]
        spans.append((lid, min(n["start"] for n in ns), max(n["end"] for n in ns),
                      kana_of("".join(n["kana"] for n in ns if n["kana"] != "ー"))))
    out_path = WORK / "eval_lines.json"
    results = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    for item in args.items:
        name, path = item.split("=", 1)
        audio = whisper.load_audio(path)
        digest = hashlib.sha1(Path(path).read_bytes()).hexdigest()[:12]
        per_sec = defaultdict(lambda: [0, 0])
        rows = []
        for lid, a, b, target in spans:
            clip = audio[int(max(0, a - 0.3) * 16000): int((b + 0.3) * 16000)]
            res = model.transcribe(clip, language="ja", fp16=False, condition_on_previous_text=False,
                                   temperature=0.0)
            heard = kana_of(process_line(res["text"]).kana) if res["text"].strip() else ""
            e = edit_distance(target, heard)
            per_sec[lid // 100][0] += e
            per_sec[lid // 100][1] += len(target)
            rows.append({"line": lid, "target": target, "heard": heard, "err": e})
        tot_e = sum(v[0] for v in per_sec.values())
        tot_n = sum(v[1] for v in per_sec.values())
        results[name] = {"path": path, "sha": digest, "cer": round(tot_e / tot_n, 3),
                         "cer_sec": {k: round(v[0] / v[1], 3) for k, v in sorted(per_sec.items())},
                         "lines": rows}
        print(name, results[name]["cer"], results[name]["cer_sec"], flush=True)
    save_json(out_path, results)


if __name__ == "__main__":
    main()
