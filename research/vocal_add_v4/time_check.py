"""歌の時刻が、楽譜どおりに合成した歌 (ds_…) から、曲の後ろへ行くほどずれていないかを測る。CPU だけ、1 本 10 秒ほど。

    server/venv time_check.py <曲> best_pro_flow_e [名前 …] [--first ds_flow_e]

40 の帯の大きさの動きを 1 ミリ秒ずつずらして比べ、20 秒ごとに、いちばんよく重なるずれを出す (+ は遅い、− は早い)。
**平均だけを見ない。** はじめの遅れと終わりの早まりが打ち消し合って、0 に見える (声の変換のずれは、これで 11 曲のあいだ気づかなかった)。
声の変換 (voice_batch.py) や歌い直し (rerender.py) を直したら、直す前の歌と一緒に測る。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import List, Optional

import numpy as np

HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
SR, MS = 16000, 16                               # 1 ミリ秒 = 16 サンプル
BLOCK, REACH, STEP = 20, 60, 8                   # 測る区切り (秒)、探す幅 (ミリ秒)、大きさの動きをとる間隔 (ミリ秒)
CLEAR = 0.08                                     # 似かた (−1〜1) の山が、まわりよりこれだけ高ければ信じる。歌い直した声で 0.11〜0.23、違う所どうしは 0.01


def moves(y: np.ndarray) -> np.ndarray:
    """1 ミリ秒ごとの、40 帯の大きさの変わり方。音の頭と終わり、子音で大きくなる。"""
    import librosa
    m = librosa.feature.melspectrogram(y=y, sr=SR, n_fft=400, hop_length=MS, n_mels=40, fmin=80)
    m = np.log(m + 1e-6 * max(1e-9, float(m.max())))
    return m[:, STEP:] - m[:, :-STEP]


def lags(first: np.ndarray, voice: np.ndarray) -> List[Optional[int]]:
    """20 秒ごとの、voice の遅れ (ミリ秒)。歌の少ない所と、似ていなくて決められない所は None。"""
    out, size, reach = [], BLOCK * SR, REACH * MS
    loud = float(np.abs(first).max()) * 0.03
    for at in range(0, min(len(first), len(voice)) - size + 1, size):
        x = first[at + reach:at + size - reach]
        if (np.abs(x).reshape(-1, MS).max(1) > loud).mean() < 0.25:
            out.append(None)
            continue
        p, q = moves(x), moves(voice[at:at + size])
        got = np.array([float((p * q[:, k:k + p.shape[1]]).sum()) for k in range(2 * REACH + 1)]) / np.sqrt((p ** 2).sum() * (q ** 2).sum() + 1e-9)
        best = int(got.argmax())
        out.append(best - REACH if got[best] - np.median(got) > CLEAR else None)
    return out


def ends(found: List[Optional[int]]) -> tuple:
    """(はじめ, 終わり) のずれ。直線を当てはめて読む。"""
    at = [(k, v) for k, v in enumerate(found) if v is not None]
    if len(at) < 3:
        return (float("nan"),) * 2
    line = np.polyfit([k for k, _ in at], [v for _, v in at], 1)
    return float(np.polyval(line, at[0][0])), float(np.polyval(line, at[-1][0]))


def main() -> None:
    import librosa
    from follow_check import voice_path
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--first", help="比べる元の歌。省くと、その声を作った合成の歌 (ds_…)")
    a = ap.parse_args()
    for name in a.names:
        job = HERE / "work" / a.task / name / "job.json"
        sung = json.loads(job.read_text(encoding="utf-8")).get("voice", name) if job.exists() else name
        first = a.first or max((p.name for p in (V3 / f"fs_{a.task}").glob("ds_*") if sung.endswith(p.name[3:])), key=len, default="")
        if not first:
            raise SystemExit(f"{name} の元の歌が分かりません。--first で書いてください (コーラスなら、変換する前の flow_altoAt など)")
        x, y = (librosa.load(str(voice_path(a.task, n)), sr=SR, mono=True)[0] for n in (first, name))
        found = lags(x, y)
        begin, end = ends(found)
        print(f"{name}: はじめ {begin:+.0f} → 終わり {end:+.0f} ミリ秒  ({first} と比べて、20 秒ごとに " + " ".join("–" if v is None else f"{v:+d}" for v in found) + ")", flush=True)


if __name__ == "__main__":
    main()
