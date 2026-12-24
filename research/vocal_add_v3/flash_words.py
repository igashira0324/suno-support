"""flash_fit.py で伴奏に合わせた歌を 1 行ずつ書き起こし、歌詞とのかなの誤り率を 2 つのモデルで測る。GPU を使う。

    server/venv flash_words.py ov_xxxxxxxx band_1 [piano_1 …] [--file vocal.wav]

片方のモデルで候補を選んだら、数字はもう片方で読むこと (同じモデルで選んで測ると、甘い数字になる)。
出力: work/fs_<ov_…>/<名前>/words.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "vocal_add_v2"), str(HERE.parents[1] / "server"), str(HERE)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--file", default="vocal.wav")
    ap.add_argument("--models", nargs="+", default=["large-v3-turbo", "small"])
    args = ap.parse_args()
    import whisper
    from flash_song import Lease
    from lyrics_ja import process_line
    from v2lib import WHISPER_DIR, edit_distance, kana_of

    base = HERE / "work" / f"fs_{args.task}"
    results = {name: {"file": args.file} for name in args.names}
    with Lease():
        for model_name in args.models:
            model = whisper.load_model(model_name, device="cuda", download_root=str(WHISPER_DIR))
            for name in args.names:
                score = json.loads((base / name / "score.json").read_text(encoding="utf-8"))
                lines = defaultdict(list)
                for sec in score["sections"]:
                    for n in sec["notes"]:
                        lines[n["line"]].append(n)
                audio = whisper.load_audio(str(base / name / args.file))
                rows = []
                for lid in sorted(lines):
                    ns = lines[lid]
                    a, b = min(n["start"] for n in ns), max(n["end"] for n in ns)
                    want = kana_of("".join(n["kana"] for n in ns if n["kana"] != "ー"))
                    clip = audio[int(max(0, a - 0.3) * 16000):int((b + 0.3) * 16000)]
                    text = model.transcribe(clip, language="ja", fp16=False, condition_on_previous_text=False, temperature=0.0)["text"]
                    heard = kana_of(process_line(text).kana) if text.strip() else ""
                    # 歌になっていない行で同じ言葉をくり返し「聞き取る」ことがある。1 行の誤りは、その行の長さまで
                    rows.append({"line": lid, "want": want, "heard": heard, "err": min(len(want), edit_distance(want, heard))})
                rate = sum(r["err"] for r in rows) / sum(len(r["want"]) for r in rows)
                results[name][model_name] = {"cer": round(rate, 3), "lines": rows}
                print(f"{name} {model_name}: {rate:.3f}  " + " / ".join(f"{r['want']}→{r['heard']}" for r in rows if r["err"]), flush=True)
            del model
    for name, found in results.items():
        (base / name / f"words{'' if args.file == 'vocal.wav' else '_' + Path(args.file).stem}.json").write_text(
            json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
