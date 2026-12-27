"""band_song.py が作った演奏から、いちばん良い 1 本を選び、歌の声を抜いて伴奏にする。GPU、4 分の曲で 3 分ほど。

    server/venv band_pick.py <曲> --score lead_flow --band rock

1. 1 本ずつ、曲のまま測る (15 秒ずつ)。楽譜どおりに歌えているほど、伴奏も楽譜どおりで、歌を載せる位置も正しく読める
   良いものが 1 本も無ければ、1 度だけ 3 本作り足して、全部から選び直す (5 分ほど)
2. 選んだ 1 本の歌の声を取り出し、楽譜の 1 音ずつが、実際には何秒に歌われたかを読む (band_join.py が、ここに歌を載せる)
3. 伴奏は、歌の影が残りにくい別のモデル (CLEAN) で取り直す。モデルが無ければ、2 で分けた伴奏をそのまま使う
出力: ../vocal_add_v3/work/fs_<曲>/band_<楽譜>_<編成>/{chosen.json, layout.json, real.json, vocals.wav, backing.wav}
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import warnings
from pathlib import Path
from typing import Dict, List, Tuple

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "vocal_add_v3"
V3 = OLD / "work"
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(OLD), str(HERE.parent / "vocal_add_v2"), str(ROOT / "server")]
import numpy as np  # noqa: E402
from band_song import home, read, title_of  # noqa: E402

FLASH = ROOT / "acemusic" / ".venv" / "Scripts" / "python.exe"
CLEAN = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"             # 伴奏に残る歌の影が少ない。1 曲で比べると、いつもの分離器 (歌に伴奏が混じりにくいもの) の −51 dB に対して −79 dB
POOR = 0.45                                                     # 順位の点 (badness) がこれより悪いものしか無ければ、作り足す。これまでの 13 本は 0.11〜0.41
FOLLOWED, SUNG = 0.60, 0.60                                     # 楽譜と同じ高さで歌っている割合と、歌えている時間。これに届かないと、歌を載せる位置を読めない


# ── 測る ───────────────────────────────────────────────────────────────
def aligned(audio: Path, lay: dict) -> tuple:
    """楽譜の時刻 → 実際に歌われた時刻。(対応を返す関数, [(始まり, 終わり, 高さ)] 楽譜の秒, 対応のようす)"""
    from flash_fit import FT, follow, pitch_track
    from flash_lead import quick_pitch
    quick_pitch(audio)
    midi, _ = pitch_track(audio)
    unit = 60.0 / lay["tempo"] / 4
    spans = [(n["score"] * unit, (n["score"] + n["end"] - n["at"]) * unit, n["pitch"]) for n in lay["notes"]]
    at, found = follow(spans, midi, lay["seconds"])
    return (lambda x: float(at[min(int(round(x / FT)), len(at) - 1)])), spans, found


def real_score(lay: dict, when, spans: list) -> dict:
    """実際に歌われた時刻の楽譜。"""
    notes = []
    for n, (a, b, p) in zip(lay["notes"], spans):
        x, y = when(a), when(b)
        notes.append({"start": round(x, 3), "end": round(max(y, x + 0.05), 3), "pitch": p, "kana": n["kana"], "line": n["line"], "section": n["section"]})
    return {"sections": [{"section": k + 1, "notes": [n for n in notes if n["section"] == k]} for k in sorted({n["section"] for n in notes})]}


def agreement(f0: np.ndarray, rate: float, notes: List[dict]) -> Tuple[float, float]:
    """(歌っている時間のうち、楽譜と同じ高さの割合。オクターブ違いは同じとみる, 楽譜で歌う時間のうち、声が出ている割合)"""
    sung = np.where(f0 > 0, 69 + 12 * np.log2(np.maximum(f0, 1) / 440), np.nan)
    want = np.full(len(f0), np.nan)
    for n in notes:
        want[int(n["start"] * rate):int(n["end"] * rate) + 1] = n["pitch"]
    both = np.isfinite(sung) & np.isfinite(want)
    return float((np.abs((sung - want + 6) % 12 - 6) <= 0.5)[both].mean()) if both.any() else 0.0, float(both.sum() / max(1, np.isfinite(want).sum()))


def study(folder: Path) -> dict:
    """歌を取り出さずに、曲のまま測る。"""
    from check_song import off_notes
    from f0_track import track
    from judge import read_words
    audio, lay = folder / "music.wav", read(folder / "layout.json")
    when, spans, found = aligned(audio, lay)
    score = real_score(lay, when, spans)
    notes = [n for s in score["sections"] for n in s["notes"]]
    words = read_words([("", audio)], score, ["large-v3-turbo", "small"], say=lambda *a, **k: None)[""]
    f0, rate = track(audio)
    same, live = agreement(f0, rate, notes)
    off, mute = off_notes(f0, rate, notes)
    return {"words": {m: v["cer"] for m, v in words.items()}, "melody": round(same, 3), "sung": round(live, 3), "off": len(off), "mute": len(mute), "notes": len(notes), "speed": found}


# ── 選ぶ ───────────────────────────────────────────────────────────────
def usable(q: dict) -> bool:
    return q["melody"] >= FOLLOWED and q["sung"] >= SUNG


def badness(q: dict) -> float:
    """小さいほど良い。ほとんどは言葉の誤りで決まり、同じくらいなら、旋律と、外れた音の少ないほう。使えないものは後ろへ。"""
    return sum(q["words"].values()) + 0.3 * (1 - q["melody"]) + 0.5 * (q["off"] + q["mute"]) / max(1, q["notes"]) + (0 if usable(q) else 10)


def said(q: dict) -> str:
    return (f"言葉の誤り {'・'.join(f'{v:.1%}' for v in q['words'].values())}、旋律 {q['melody']:.0%}、歌えている時間 {q['sung']:.0%}、外れた音 {q['off']}・声の無い音 {q['mute']} / {q['notes']}、点 {badness(q):.2f}")


def give_back() -> None:
    """読み込んだモデルを片づけて、GPU のメモリーを空ける。"""
    import gc
    import torch
    import f0_track
    import judge
    judge._listeners.clear()
    f0_track._model.cache_clear()
    gc.collect()
    torch.cuda.empty_cache()


# ── 伴奏にする ─────────────────────────────────────────────────────────
def clean_model() -> Tuple[str, bool]:
    """(分離器のモデルの置き場所, CLEAN がそこにあるか)。無くても、ここからはダウンロードしない。"""
    from core.config import settings
    folder = Path(settings.separator_model_dir or "/tmp/audio-separator-models")
    return str(folder), (folder / CLEAN).is_file() and (folder / CLEAN).with_suffix(".yaml").is_file()


def take_backing(audio: Path, into: Path) -> str:
    """into に backing.wav を置く。返すのは、使ったモデルの名前。"""
    folder, there = clean_model()
    if not there:
        shutil.copyfile(into / "instrumental.wav", into / "backing.wav")
        return "いつもの分離器"
    from audio_separator.separator import Separator
    from roformer_speed import speed_up
    s = Separator(output_dir=str(into), output_format="wav", use_autocast=True, model_file_dir=folder, output_single_stem="Instrumental", log_level=30)
    s.load_model(model_filename=CLEAN)
    speed_up(s)
    made = into / Path(s.separate(str(audio))[0]).name
    made.replace(into / "backing.wav")
    return CLEAN


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--score", default="lead_flow")
    ap.add_argument("--band", required=True)
    a = ap.parse_args()
    from gpu_turn import HELD, Lease, make_room
    from separation import split_song
    began, base = time.time(), V3 / f"fs_{a.task}"
    into = base / home(a.score, a.band)
    found: Dict[str, dict] = {}

    def measure() -> None:
        for name in read(into / "takes.json")["names"]:
            if name not in found:
                found[name] = study(base / name)
                print(f"{name}: {said(found[name])} ({time.time() - began:.0f} 秒)", flush=True)

    with Lease(patience=1800):
        os.environ[HELD] = "1"
        measure()
        if min(map(badness, found.values())) > POOR:
            print("良い演奏が無いので、3 本作り足します", flush=True)
            give_back()
            make_room(9500)
            subprocess.run([str(FLASH), "-X", "utf8", str(HERE / "band_song.py"), a.task, "--score", a.score, "--band", a.band, "--more"], check=True)
            measure()
        name = min(found, key=lambda x: badness(found[x]))
        if not usable(found[name]):
            raise SystemExit(f"「{title_of(a.band)}」では、楽譜どおりの演奏ができませんでした。別の編成か、同じ編成の別の演奏で、もう一度作ってください")
        audio, lay = base / name / "music.wav", read(base / name / "layout.json")
        give_back()
        split_song(audio, into)
        when, spans, speed = aligned(into / "vocals.wav", lay)
        (into / "real.json").write_text(json.dumps(real_score(lay, when, spans), ensure_ascii=False), encoding="utf-8")
        shutil.copyfile(base / name / "layout.json", into / "layout.json")
        give_back()
        model = take_backing(audio, into)
    (into / "chosen.json").write_text(json.dumps({"from": name, "takes": found, "speed": speed, "backing": model}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{name} を使います。伴奏の取り出し: {model} ({time.time() - began:.0f} 秒)", flush=True)


if __name__ == "__main__":
    main()
