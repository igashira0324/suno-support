"""フレーズごとに K 回歌わせ、2 つの聞き取りモデルで全部の回を書き起こす (2026-12-14)。

選ぶモデルと測るモデルを分けて、選び直しが本当に効くかを確かめるための材料を作る。
    python retake_xval.py [--melody work/melody_v4b.json] [--takes 4]
出力: work/retake_xval.json (回ごとの誤り数) と work/retake_xval/phrase_XX_take_K.npy (波形)
"""
from __future__ import annotations

import argparse, json, time
from pathlib import Path

import librosa
import numpy as np

from render_svs import phrases_from
from v2lib import WHISPER_DIR, WORK, edit_distance, kana_of, save_json, voice


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--melody", default=str(WORK / "melody_v4b.json"))
    ap.add_argument("--takes", type=int, default=4)
    args = ap.parse_args()
    import whisper
    from lyrics_ja import process_line
    models = {m: whisper.load_model(m, device="cpu", download_root=str(WHISPER_DIR)) for m in ("small", "large-v3-turbo")}
    melody = json.loads(Path(args.melody).read_text(encoding="utf-8"))
    phrases = phrases_from(melody)
    v = voice(); v._load_dictionary()
    out_dir = WORK / "retake_xval"; out_dir.mkdir(exist_ok=True)
    rows, t0 = [], time.time()
    for i, phrase in enumerate(phrases):
        target = kana_of("".join(n.kana for n in phrase if n.kana != "ー"))
        takes = []
        for k in range(args.takes):
            wav, start = v.render_phrase(phrase, expressiveness=0.8)
            np.save(out_dir / f"phrase_{i:02d}_take_{k}.npy", wav.astype(np.float32))
            clip = librosa.resample(wav, orig_sr=v.sample_rate, target_sr=16000).astype(np.float32)
            rec = {"start": float(start)}
            for name, model in models.items():
                res = model.transcribe(clip, language="ja", fp16=False, condition_on_previous_text=False, temperature=0.0)
                heard = kana_of(process_line(res["text"]).kana) if res["text"].strip() else ""
                rec[name] = {"heard": heard, "err": edit_distance(target, heard)}
            takes.append(rec)
        rows.append({"phrase": i, "t": round(phrase[0].start, 2), "target": target, "takes": takes})
        print(i + 1, len(phrases), target, [(t["small"]["err"], t["large-v3-turbo"]["err"]) for t in takes],
              f"{time.time() - t0:.0f}s", flush=True)
        save_json(WORK / "retake_xval.json", {"melody": args.melody, "rows": rows})


if __name__ == "__main__":
    main()
