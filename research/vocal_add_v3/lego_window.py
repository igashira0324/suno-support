"""短い区間の歌付与 (lego) が歌えないときの実験: 前後の伴奏をどれだけ聞かせるとよいか。

    server/venv lego_window.py ov_xxxxxxxx --sections 3 5 6 [--ways alone range open lead] [--takes 4]

区間は、その歌付与が使った区間 (overlay.json) をそのまま使う。やり方は 3 つ:
  alone  区間の長さだけ切り出して歌わせる (今までの方法)
  range  前後も含めて WIDE 秒ぶん聞かせ、歌を入れる範囲 (repainting_start / end) を区間に限る
  open   前後も含めて WIDE 秒ぶん聞かせ、範囲は指定しない (歌詞はその区間のものだけ)
  lead   直前の区間の頭から、2 区間ぶんの歌詞で続けて歌わせ、この区間だけを取り出す
採点は、できたテイクから歌を分離し、区間の範囲だけを切り出して、アプリと同じ take_scoring で行う。
結果 (2026-12-24, 1 区間 4 テイクの平均点。alone はアプリの 8 テイク):
  サビ 17 秒・4 行     alone 0.03  range 0.12  open 0.16  lead 0.28
  Outro 12 秒・2 行    alone 0.12  range 0.14  open 0.15  lead 0.57
  Bridge+サビ 28 秒・6 行  alone 0.30  range 0.24  open 0.33  lead 0.29
伴奏を広く聞かせるだけでは足りず、直前の歌から続けて歌わせると歌えるようになる。アプリは 24 秒未満の区間を最初から lead で作る。
曲 2 をアプリで通した結果 (各区間 8 テイクまで・同じ seed、1 回ずつ): 歌えた行は 13/24 → 19/24 (44 テイクは同じ、時間は 1354 → 1813 秒)。
ACE-Step に渡す説明の書式 (6 区間 × 4 テイクの平均点): 公式の 4 行 0.49、「genres / instruments: N/A」を足したもの 0.47 で差なし。
拍子 (--meter) を伝えても良くならない (5 区間で 0.46、伝えないと 0.53)。どちらも揺れの範囲なので、公式の書式のまま、拍子は送らない。
ACE-Step の API (8101) が起動していること。結果は work/lego_window/<ov_…>.jsonl に足していく。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "server"))

import soundfile as sf  # noqa: E402
from gpu_lease_holder import BackendGpuLease, lease_paths  # noqa: E402
from lyrics_ja import normalize_lyrics  # noqa: E402
from music_key import region_between  # noqa: E402
from overlay_sections import cut_window  # noqa: E402
from routers import acestep  # noqa: E402
from take_scoring import score_take  # noqa: E402
import song_map  # noqa: E402

PROMPT = "J-pop, emotional female vocal, clear Japanese pronunciation, expressive singing"


def crop(path: Path, start: float, end: float) -> None:
    audio, sr = sf.read(str(path), always_2d=True)
    sf.write(str(path), audio[int(start * sr):int(end * sr)], sr)


def window(start: float, end: float, total: float, wide: float) -> tuple:
    """区間を真ん中に置いた wide 秒の窓。曲の端では、反対側へ寄せる。"""
    size = min(total, max(wide, end - start))
    a = min(max(0.0, (start + end - size) / 2), total - size)
    return a, a + size


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--sections", nargs="+", type=int, required=True)
    ap.add_argument("--ways", nargs="+", default=["alone", "lead"], choices=["alone", "range", "open", "lead"])
    ap.add_argument("--takes", type=int, default=4)
    ap.add_argument("--seed", type=int, default=101)
    ap.add_argument("--wide", type=float, default=40.0)
    ap.add_argument("--voice", type=Path, help="声の見本にする歌 (WAV)")
    ap.add_argument("--meter", action="store_true", help="拍子 (4) も伝える")
    ap.add_argument("--note", default="", help="結果に付ける名前 (サーバー側の設定を変えて比べるとき)")
    a = ap.parse_args()
    meta = json.loads((ROOT / "outputs/vocal_overlay" / a.task / "overlay.json").read_text(encoding="utf-8"))
    source = Path(meta["instrumental_path"])
    song = song_map.analyze_file(source)
    out = HERE / "work" / "lego_window" / a.task
    out.mkdir(parents=True, exist_ok=True)
    log = out.with_suffix(".jsonl")

    lease = BackendGpuLease(*lease_paths())
    if not lease.acquire("歌付与の実験 (lego_window)"):
        raise SystemExit(f"GPU はほかの作業が使用中です: {lease.other_holder()}")
    try:
        for number in a.sections:
            part = meta["result"]["sections"][number - 1]
            start, end = part["start"], part["end"]
            for way in a.ways:
                w0, w1 = (start, end) if way == "alone" else window(start, end, song.duration, a.wide)
                words = part["lyrics"]
                if way == "lead":
                    before = meta["result"]["sections"][number - 2]
                    w0, w1, words = before["start"], end, f"{before['lyrics']}\n{part['lyrics']}"
                lyrics = normalize_lyrics(words, particles=True, numbers=True, kana=True, romaji=False).text
                clip = cut_window(source, w0, w1, out / f"s{number}_{way}.wav")
                kwargs = dict(audio_cover_strength=1.0, vocal_language="ja", inference_steps=32, guidance_scale=7.0, shift=3.0,
                              infer_method="ode", bpm=round(song.tempo), key_scale=region_between(song.keys, start, end).name,
                              thinking=False, audio_duration=round(w1 - w0, 2))
                if way == "range":
                    kwargs.update(repainting_start=round(start - w0, 2), repainting_end=round(end - w0, 2))
                if a.voice:
                    kwargs["reference_audio_path"] = str(a.voice.resolve())
                if a.meter:
                    kwargs["time_signature"] = "4"
                made = []
                for k in range(a.takes):
                    t = time.time()
                    raw = acestep._generate_lego_take("lego_window", clip, PROMPT, lyrics, a.seed + k, kwargs, 900, lambda _p: None)
                    made.append((a.seed + k, raw, time.time() - t))
                    lease.refresh()
                for seed, raw, seconds in made:
                    stem = acestep.separate_vocals_stem(raw, out / f"s{number}_{way}_{seed}").vocal_path
                    for path in (raw, stem):
                        crop(path, start - w0, end - w0)
                    score = score_take(raw, stem, part["lyrics"], "ja").to_dict()
                    keep = out / f"s{number}_{way}_{seed}{a.note and '_' + a.note}.wav"
                    shutil.move(str(stem), keep)
                    shutil.rmtree(out / f"s{number}_{way}_{seed}", ignore_errors=True)
                    raw.unlink(missing_ok=True)
                    row = {"section": number, "label": part["label"], "way": way, "seed": seed, "window": [round(w0, 2), round(w1, 2)],
                           "voice": bool(a.voice), "note": a.note, "seconds": round(seconds, 1), **score}
                    with open(log, "a", encoding="utf-8") as f:
                        f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    print(f"{part['label']:16s} {way:6s} seed {seed} {seconds:5.1f}s 点 {score['score']:.2f} 行 {score['matched_lines']}/{score['total_lines']} "
                          f"歌の割合 {score['sung_fraction']:.2f} {score['flags']} {(score.get('heard') or '')[:50]}", flush=True)
                acestep._unload_whisper()
    finally:
        lease.release()


if __name__ == "__main__":
    main()
