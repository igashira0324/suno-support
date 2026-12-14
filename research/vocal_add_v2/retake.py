"""フレーズごとに何回か歌わせ、Whisper が歌詞どおりに聞き取れた回を選ぶ (リテイク選択)。

DiffSinger のピッチ・歌唱パラメータ予測は拡散モデルで、実行のたびに歌い回しが変わる。
曲全体の誤り率が同じでも、区間ごとには ±0.07 ほど揺れた (2026-12-10)。そこでフレーズ単位で選ぶ。

    python retake.py [--takes 4] [--model large-v3-turbo] [--device cpu] [--out work/vocal_retake.wav]

各フレーズ: 合成 K 回 → 前後 0.15 秒の余白つきで書き起こし → かな誤り率 (編集距離 / 歌詞かな数) が最小の回。
同点なら先の回。結果の一覧は work/retake_log.json。
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

from render_svs import phrases_from
from v2lib import WHISPER_DIR, WORK, edit_distance, kana_of, save_json, voice


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--melody", default=str(WORK / "melody.json"))
    ap.add_argument("--takes", type=int, default=4)
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--expr", type=float, default=0.8)
    ap.add_argument("--out", default=str(WORK / "vocal_retake.wav"))
    args = ap.parse_args()

    import whisper
    from lyrics_ja import process_line

    asr = whisper.load_model(args.model, device=args.device, download_root=str(WHISPER_DIR))
    melody = json.loads(Path(args.melody).read_text(encoding="utf-8"))
    phrases = phrases_from(melody)
    v = voice()
    v._load_dictionary()
    sr = v.sample_rate
    song = np.zeros(int(np.ceil((melody["duration"] + 1) * sr)), dtype=np.float32)
    log, t0 = [], time.time()
    for i, phrase in enumerate(phrases):
        target = kana_of("".join(n.kana for n in phrase if n.kana != "ー"))
        best = None
        for k in range(args.takes):
            wav, start = v.render_phrase(phrase, expressiveness=args.expr)
            clip = librosa.resample(wav, orig_sr=sr, target_sr=16000)
            res = asr.transcribe(clip.astype(np.float32), language="ja", fp16=(args.device == "cuda"),
                                 condition_on_previous_text=False, temperature=0.0)
            heard = kana_of(process_line(res["text"]).kana) if res["text"].strip() else ""
            err = edit_distance(target, heard) / max(1, len(target))
            if best is None or err < best[0]:
                best = (err, k, wav, start, heard)
            if err == 0:
                break
        err, k, wav, start, heard = best
        off = int(round(start * sr))
        if off < 0:
            wav, off = wav[-off:], 0
        end = min(len(song), off + len(wav))
        song[off:end] += wav[: end - off]
        log.append({"phrase": i, "start": round(phrase[0].start, 2), "target": target, "heard": heard,
                    "err": round(err, 3), "take": k})
        print(f"{i + 1}/{len(phrases)} err={err:.2f} take={k} {target} | {heard}  "
              f"({time.time() - t0:.0f}s)", flush=True)
    song = song[: int(np.ceil(melody["duration"] * sr))]
    sf.write(args.out, song, sr, subtype="PCM_24")
    total = sum(len(x["target"]) for x in log)
    wsum = sum(x["err"] * len(x["target"]) for x in log)
    save_json(WORK / "retake_log.json", {"phrase_cer": round(wsum / total, 4), "phrases": log})
    print("phrase-level CER", round(wsum / total, 4), "->", args.out)


if __name__ == "__main__":
    main()
