"""楽譜の高さから外れて歌われた音だけを、声の質 (フォルマント) を保ったまま、楽譜の高さへ直す。CPU だけ。

    server/venv tune.py ov_xxxxxxxx fl7low_a --out fl7low_at [--least 0.4]

音の真ん中の高さが --least 半音より外れた音だけを、外れた分だけ動かす。揺れ・しゃくり・音の移り方は、動かしたまま残る。
外れた音のある行だけを処理し、ほかの行の音には触らない。処理した音と元の音をつなぐのは、行と行のあいだの、声がいちばん小さい所 (stillest)。ハモリは音の飛びが大きく、歌い手が 1〜2 割の音を外すので、そのために作った。
出力: ../vocal_add_v3/work/fs_<ov_…>/<out>/{voice.wav, vocal.wav, mix.wav, score.json, tune.json}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
V3 = HERE.parent / "vocal_add_v3" / "work"
STEP = 0.005                                     # 秒。高さの直しを決める細かさ
MARGIN, FADE = 0.12, 0.02
EARLY = 0.2                                      # 秒。道具は、量を変えながら直すと、出だしの 0.02 秒が無音で、0.05 秒まで小さい。この分だけ手前から渡して、捨てる
NEAR, STILL = 0.5, 0.2                           # 行のあいだがこれ (秒) より短いときは、声が鳴り続けていないかを見る。まわりの音の大きさの STILL 倍より小さくなる所が無ければ、続きの行もいっしょに処理する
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


def stillest(y: np.ndarray, sr: int, left: tuple, right: tuple) -> Optional[float]:
    """行の最後の音 left と、次の行のはじめの音 right のあいだで、声がいちばん小さい時刻。声が鳴り続けていて、つなげる所が無ければ None。"""
    n = sr // 100
    loud = lambda a, b: np.sqrt(np.convolve(y[max(0, int(a * sr)):int(b * sr)].astype(np.float64) ** 2, np.ones(n) / n, "same"))  # noqa: E731
    start = max(left[1], left[2] - 0.08)
    between = loud(start, min(right[2], right[1] + 0.04))[n // 2:-n // 2]
    if not len(between):
        return None
    k = int(np.argmin(between))
    return start + (k + n // 2) / sr if between[k] < STILL * min(np.median(loud(*left[1:3])), np.median(loud(*right[1:3]))) else None


def tune(y: np.ndarray, sr: int, score: dict, f0: np.ndarray, rate: float, least: float = 0.4) -> Tuple[np.ndarray, List[dict]]:
    """外れた音を直した歌 (モノラル) と、直した音の一覧。長さと時刻は変えない。"""
    import pedalboard
    from scipy.ndimage import gaussian_filter1d
    y, out, fixed = np.asarray(y, np.float32), np.array(y, np.float32), []
    lines: Dict[int, list] = {}
    for n, a, b, d in off_by(score, f0, rate):
        lines.setdefault(n["line"], []).append((n, a, b, d if abs(d) >= least else 0.0))
    order = sorted(lines.values(), key=lambda rows: rows[0][1])
    cuts: List[Optional[Tuple[float, float]]] = []                               # 行と次の行のあいだの、(前の行の処理の終わり, 次の行の処理の始まり)
    for left, right in zip(order, order[1:]):
        if right[0][1] - left[-1][2] > NEAR:
            cuts.append((left[-1][2] + MARGIN, right[0][1] - MARGIN))
        else:
            at = stillest(y, sr, left[-1], right[0])
            cuts.append(None if at is None else (at, at))
    edges = [(None, max(0.0, order[0][0][1] - MARGIN)), *cuts, (min(len(y) / sr, order[-1][-1][2] + MARGIN), None)] if order else []
    blocks: List[Tuple[float, float, list]] = []                                 # まとめて処理する範囲。切れ目の無い行は、まとめて 1 つ
    rows: list = []
    for k, more in enumerate(order):
        rows = rows + more
        if edges[k + 1] is not None:
            if any(d for *_, d in rows):
                first = k
                while edges[first] is None:
                    first -= 1
                blocks.append((edges[first][1], edges[k + 1][0], rows))
            rows = []
    early = int(EARLY * sr)
    for t0, t1, rows in blocks:
        t = np.arange(t0, t1, STEP)
        shift = np.zeros(len(t))
        for n, a, b, d in rows:
            if d:
                shift[(t >= a - 0.01) & (t < b)] = -d
                fixed.append({"line": n["line"], "at": round(n["start"], 2), "kana": n["kana"], "off": round(d, 2)})
        shift = gaussian_filter1d(shift, 0.012 / STEP)
        i, j = int(t0 * sr), int(t1 * sr)
        given = np.pad(y[max(0, i - early):j], (max(0, early - i), 0))
        block = sr // 200                                                        # 5 ms ごとに同じ値にする (細かく変えるほど遅くなる)
        at = (np.arange(-early, j - i) // block) * block / sr
        part = pedalboard.time_stretch(given[None], sr, stretch_factor=1.0, pitch_shift_in_semitones=np.interp(at, t - t0, shift, left=0.0).astype(np.float64), high_quality=True,
                                       transient_mode="smooth", retain_phase_continuity=True, preserve_formants=True)[0][early:]
        part = np.pad(part, (0, max(0, j - i - len(part))))[: j - i]
        blend = np.clip(np.minimum(np.arange(j - i), np.arange(j - i)[::-1]) / (FADE * sr), 0, 1)
        out[i:j] = part * blend + y[i:j] * (1 - blend)
    return out, fixed


def holes(before: np.ndarray, after: np.ndarray, sr: int) -> List[float]:
    """鳴っていた声が、直したあとに 10 dB 以上小さくなった時刻 (秒)。できあがりの検査は 0.05 秒の途切れを見つけられないので、ここで数えて記録に残す。"""
    hop, n = sr // 200, min(len(before), len(after))
    was, now = (10 * np.log10(np.convolve(np.asarray(x[:n], np.float64) ** 2, np.ones(2 * hop) / (2 * hop), "same")[::hop] + 1e-12) for x in (before, after))
    drop = np.where(was > np.percentile(was, 95) - 22, now - was, 0.0)
    return [round(k * hop / sr, 2) for k in range(len(drop)) if drop[k] < -10 and k == max(0, k - 20) + int(np.argmin(drop[max(0, k - 20):k + 21]))]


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
    gone = holes(voice.mean(1), out, sr)
    print(f"{a.out}: {len(fixed)} 音を直した (残り {len(left)})、直したために声が途切れた所 {len(gone)}" + (f" ({'、'.join(f'{t:.2f}' for t in gone[:8])} 秒)" if gone else ""))


if __name__ == "__main__":
    main()
