"""楽譜の高さから外れて歌われた音だけを、声の質 (フォルマント) を保ったまま、楽譜の高さへ直す。CPU だけ。

    server/venv tune.py ov_xxxxxxxx fl7low_a --out fl7low_at [--least 0.4]

音の真ん中の高さが --least 半音より外れた音だけを、外れた分だけ動かす。揺れ・しゃくり・音の移り方は、動かしたまま残る。
外れた音のある行だけを処理し、ほかの行の音には触らない。ハモリは音の飛びが大きく、歌い手が 1〜2 割の音を外すので、そのために作った。
出力: ../vocal_add_v3/work/fs_<ov_…>/<out>/{voice.wav, vocal.wav, mix.wav, score.json, tune.json}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
V3 = HERE.parent / "vocal_add_v3" / "work"
STEP = 0.005                                     # 秒。高さの直しを決める細かさ
MARGIN, FADE = 0.12, 0.02
MOST = 5.0                                       # これより大きく外れた音は、高さの測りまちがいとみなして触らない (半音)


def off_by(score: dict, f0: np.ndarray, rate: float) -> List[Tuple[dict, float, float, float]]:
    """[(音, 実際に歌われた始まり, 終わり, 楽譜からのずれ (半音))]。声の無い音は、ずれ 0。"""
    from ornament import as_sung
    out = []
    for a, b in zip((n for s in score["sections"] for n in s["notes"]), (n for s in as_sung(score, f0, rate)["sections"] for n in s["notes"])):
        size = b["end"] - b["start"]
        x = f0[int((b["start"] + 0.25 * size) * rate):int((b["end"] - 0.15 * size) * rate) + 1]
        x = x[x > 0]
        d = float(np.median(69 + 12 * np.log2(x / 440)) - a["pitch"]) if len(x) >= 5 and a["kana"] != "っ" else 0.0
        out.append((a, b["start"], b["end"], d if abs(d) <= MOST else 0.0))
    return out


def tune(y: np.ndarray, sr: int, score: dict, f0: np.ndarray, rate: float, least: float = 0.4) -> Tuple[np.ndarray, List[dict]]:
    """外れた音を直した歌 (モノラル) と、直した音の一覧。長さと時刻は変えない。"""
    import pedalboard
    from scipy.ndimage import gaussian_filter1d
    y, out, fixed = np.asarray(y, np.float32), np.array(y, np.float32), []
    lines: Dict[int, list] = {}
    for n, a, b, d in off_by(score, f0, rate):
        lines.setdefault(n["line"], []).append((n, a, b, d if abs(d) >= least else 0.0))
    for line, rows in lines.items():
        if not any(d for *_, d in rows):
            continue
        t0, t1 = max(0.0, rows[0][1] - MARGIN), min(len(y) / sr, rows[-1][2] + MARGIN)
        t = np.arange(t0, t1, STEP)
        shift = np.zeros(len(t))
        for n, a, b, d in rows:
            if d:
                shift[(t >= a - 0.01) & (t < b)] = -d
                fixed.append({"line": line, "at": round(n["start"], 2), "kana": n["kana"], "off": round(d, 2)})
        shift = gaussian_filter1d(shift, 0.012 / STEP)
        i, j = int(t0 * sr), int(t1 * sr)
        block = sr // 200                                                        # 5 ms ごとに同じ値にする (細かく変えるほど遅くなる)
        at = (np.arange(j - i) // block) * block / sr
        part = pedalboard.time_stretch(y[None, i:j], sr, stretch_factor=1.0, pitch_shift_in_semitones=np.interp(at, t - t0, shift).astype(np.float64), high_quality=True,
                                       transient_mode="smooth", retain_phase_continuity=True, preserve_formants=True)[0]
        part = np.pad(part, (0, max(0, j - i - len(part))))[: j - i]
        blend = np.clip(np.minimum(np.arange(j - i), np.arange(j - i)[::-1]) / (FADE * sr), 0, 1)
        out[i:j] = part * blend + y[i:j] * (1 - blend)
    return out, fixed


def main() -> None:
    import soundfile as sf
    from f0_track import track
    from ornament import save
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("name")
    ap.add_argument("--out", required=True)
    ap.add_argument("--least", type=float, default=0.4)
    a = ap.parse_args()
    folder = V3 / f"fs_{a.task}" / a.name
    score = json.loads((folder / "score.json").read_text(encoding="utf-8"))
    voice, sr = sf.read(str(folder / "voice.wav"), dtype="float32", always_2d=True)
    out, fixed = tune(voice.mean(1), sr, score, *track(folder / "voice.wav"), least=a.least)
    into = save(a.task, a.out, out, sr, score)
    (into / "tune.json").write_text(json.dumps(fixed, ensure_ascii=False, indent=1), encoding="utf-8")
    left = [d for *_, d in off_by(score, *track(into / "voice.wav")) if abs(d) >= a.least]
    print(f"{a.out}: {len(fixed)} 音を直した (残り {len(left)})")


if __name__ == "__main__":
    main()
