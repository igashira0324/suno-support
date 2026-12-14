"""歌付与の評価ハーネス (CPU で動く。GPU が空いていれば --device cuda)。

測るもの:
    cer        厳しいかな誤り率 = 編集距離 (置換・挿入・削除すべて 1) / 歌詞のかな数。
               歌詞に無い音を歌った「挿入」も誤りに数える (従来の lyric_coverage は数えなかった)
    cer_sec    区間ごとの同じ値 (区間の時刻で書き起こしを切り分ける)
    onset_ms   歌の立ち上がりと 16 分グリッドのずれ (中央値, ms)
    lufs / tp  統合ラウドネスと true peak (dBTP)

使い方:
    python evaluate.py name=path.wav [name2=path2.wav ...] [--model large-v3-turbo] [--device cpu]
書き起こしは work/asr_cache/ に保存し、同じファイルは書き起こし直さない。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import librosa
import numpy as np
import pyloudnorm
import soundfile as sf

from v2lib import WHISPER_DIR, WORK, edit_distance, kana_of, load_run, save_json, section_sources

ASR_CACHE = WORK / "asr_cache"


def transcribe(path: Path, model_name: str, device: str) -> list:
    digest = hashlib.sha1(path.read_bytes()).hexdigest()[:16]
    cache = ASR_CACHE / f"{digest}_{model_name}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    import whisper
    model = whisper.load_model(model_name, device=device, download_root=str(WHISPER_DIR))
    audio = whisper.load_audio(str(path))
    res = model.transcribe(audio, language="ja", word_timestamps=True, fp16=(device == "cuda"),
                           condition_on_previous_text=False, temperature=0.0)
    words = [{"text": w["word"], "start": w["start"], "end": w["end"]}
             for seg in res["segments"] for w in seg.get("words", [])]
    save_json(cache, words)
    return words


# Whisper が無音や伴奏だけの部分で出す決まり文句 (歌詞には現れない)
HALLUCINATION = re.compile(r"ご視聴ありがとうございました|ご清聴ありがとうございました|次回予告|"
                           r"チャンネル登録[^。]*|お疲れ様でした|最後までご視聴[^。]*")
CHUNK_MAX = 28.0   # 秒。Whisper の窓 (30 秒) を超えると後半を飛ばすことがあった


def _chunks(audio: np.ndarray, a: int, b: int, sr: int = 16000):
    """a〜b を CHUNK_MAX 秒以下に切る。切れ目は中央付近 ±40% で最も静かな 0.2 秒。"""
    if (b - a) / sr <= CHUNK_MAX:
        return [(a, b)]
    hop = int(0.05 * sr)
    seg = audio[a:b]
    frames = np.array([np.sqrt(np.mean(seg[i:i + hop * 4] ** 2) + 1e-12)
                       for i in range(0, len(seg) - hop * 4, hop)])
    n = len(frames)
    lo, hi = int(n * 0.1), int(n * 0.9)
    cut = a + (lo + int(np.argmin(frames[lo:hi]))) * hop + hop * 2
    return _chunks(audio, a, cut, sr) + _chunks(audio, cut, b, sr)


def transcribe_sections(path: Path, sections, model_name: str, device: str) -> dict:
    """区間ごとに切り出して書き起こす (区間 index → かな)。1 曲通しで書き起こすと、Whisper が
    無音部で「ご視聴ありがとうございました」と幻聴し、その後の歌詞を飛ばすことがあった (2026-12-10)。"""
    digest = hashlib.sha1(path.read_bytes()).hexdigest()[:16]
    cache = ASR_CACHE / f"{digest}_{model_name}_sections2.json"
    if cache.exists():
        return {int(k): v for k, v in json.loads(cache.read_text(encoding="utf-8")).items()}
    import whisper
    from lyrics_ja import process_line
    model = whisper.load_model(model_name, device=device, download_root=str(WHISPER_DIR))
    audio = whisper.load_audio(str(path))
    out = {}
    for s in sections:
        a, b = int(max(0, s.start - 0.3) * 16000), int((s.end + 0.3) * 16000)
        texts = []
        for lo, hi in _chunks(audio, a, b):
            res = model.transcribe(audio[lo:hi], language="ja", fp16=(device == "cuda"),
                                   condition_on_previous_text=False, temperature=0.0,
                                   no_speech_threshold=0.6, compression_ratio_threshold=2.2)
            texts.append("".join(seg["text"] for seg in res["segments"]
                                 if seg.get("no_speech_prob", 0) < 0.6))
        text = HALLUCINATION.sub("", "".join(texts))
        out[s.index] = kana_of(process_line(text).kana) if text.strip() else ""
    save_json(cache, out)
    return out


def lyric_kana(lyrics: str) -> str:
    from lyrics_ja import SECTION_TAG, process_line
    return "".join(kana_of(process_line(ln).kana) for ln in lyrics.replace("\r\n", "\n").split("\n")
                   if ln.strip() and not SECTION_TAG.match(ln))


def heard_kana(words: list, start: float = -1e9, end: float = 1e9) -> str:
    from lyrics_ja import process_line
    text = "".join(w["text"] for w in words if start <= (w["start"] + w["end"]) / 2 < end)
    return kana_of(process_line(text).kana) if text.strip() else ""


def onset_offset_ms(y: np.ndarray, sr: int, grid: np.ndarray) -> float:
    on = librosa.onset.onset_detect(y=y, sr=sr, units="time", backtrack=False)
    if len(on) == 0:
        return float("nan")
    return float(np.median([np.min(np.abs(grid - t)) for t in on]) * 1000)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("items", nargs="+", help="name=path.wav")
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--out", default=str(WORK / "eval.json"))
    args = ap.parse_args()

    from melody_from_take import SR as GSR, sixteenth_grid
    run = load_run()
    sections = section_sources(run)
    target_all = "".join(lyric_kana(s.lyrics) for s in sections)
    y_inst, _ = librosa.load(run["instrumental_path"], sr=GSR, mono=True)
    _, beats = librosa.beat.beat_track(y=y_inst, sr=GSR, units="time")
    grid = sixteenth_grid(beats, float(run["duration"]))

    prev = json.loads(Path(args.out).read_text(encoding="utf-8")) if Path(args.out).exists() else {}
    for item in args.items:
        name, path = item.split("=", 1)
        path = Path(path)
        got_by = transcribe_sections(path, sections, args.model, args.device)
        heard = "".join(got_by[s.index] for s in sections)
        per = []
        for s in sections:
            tgt = lyric_kana(s.lyrics)
            got = got_by[s.index]
            per.append({"section": s.index, "label": s.label,
                        "cer": round(edit_distance(tgt, got) / max(1, len(tgt)), 3)})
        y, sr = sf.read(str(path), always_2d=True)
        mono = y.mean(1).astype(np.float32)
        ys, _ = librosa.load(str(path), sr=GSR, mono=True)
        from mix_utils import true_peak
        rec = {
            "path": str(path),
            "cer": round(edit_distance(target_all, heard) / len(target_all), 3),
            "cer_sec": per,
            "onset_ms": round(onset_offset_ms(ys, GSR, grid), 1),
            "lufs": round(float(pyloudnorm.Meter(sr).integrated_loudness(y)), 1),
            "tp_dbtp": round(20 * np.log10(true_peak(y.T.astype(np.float32), sr) + 1e-12), 2),
            "heard_head": heard[:120],
            "model": args.model, "asr": "per-section",
        }
        prev[name] = rec
        print(name, json.dumps({k: rec[k] for k in ("cer", "onset_ms", "lufs", "tp_dbtp")}),
              " ".join(f"{p['section']}:{p['cer']}" for p in per))
    save_json(Path(args.out), prev)


if __name__ == "__main__":
    main()
