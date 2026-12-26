"""声の変換 (voice_swap.py --like) に渡す声の見本を、出来の良い歌から 13 秒ほど切り出す。CPU だけ、10 秒ほど。

    server/venv voice_sample.py <曲> <歌> --out diffsinger/voices/lead.wav [--from high | --from soft]

雑音の少ない行 (3〜6 kHz の倍音のあいだが −11 dB より静か) で、言葉も正しく聞き取れた行だけを、低いほうから順につなぐ。
見本に雑音があると、その雑音ごと声をまねる (雑音が目立つ時間 39 % の見本 → 変換した声 34 %)。低い音ほど変換が苦手なので、低い行を多く入れておく。
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
SECONDS, QUIET = 12.0, -11.0
BREATHY = -5.0                    # 合成の歌から作るとき (--from soft) の線。認められた標準の見本 (lead.wav) が -5.2。QUIET のままだと、息の多い自然な行を捨て、機械っぽい行が残る


def pick(rows: List[Tuple[float, float, float, float, int]], high: bool = False, seconds: float = SECONDS, quiet: float = QUIET) -> List[int]:
    """rows = [(高さの平均, 始まり, 終わり, 雑音 dB, 言葉の誤り)] → 使う行の番号。きれいな行が足りなければ、雑音の少ない順に足す。"""
    order = sorted(range(len(rows)), key=lambda i: rows[i][0], reverse=high)
    clean = [i for i in order if rows[i][3] <= quiet and not rows[i][4]]
    rest = sorted((i for i in order if i not in clean), key=lambda i: (rows[i][4], rows[i][3]))
    out, total = [], 0.0
    for i in clean + rest:
        if total >= seconds:
            break
        out.append(i)
        total += rows[i][2] - rows[i][1]
    return out


def main() -> None:
    import soundfile as sf
    from f0_track import track
    from follow_check import voice_path
    from judge import lines_of, score_of
    from noise_check import HOP, between
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("voice")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--from", dest="side", choices=["low", "high", "soft"], default="low",
                    help="low・high = 低い (高い) 行から。soft = 機械っぽい響き (buzz_check.py) の少ない行から。合成の歌から作るときに使う")
    a = ap.parse_args()
    path = voice_path(a.task, a.voice)
    lines: Dict[int, list] = lines_of(json.loads(score_of(a.task, a.voice).read_text(encoding="utf-8")))
    judged, wrong = path.parent / "judge.json", dict.fromkeys(lines, 0)
    if judged.exists():
        for model in json.loads(judged.read_text(encoding="utf-8")).get("words_mix", {}).values():
            for r in model["lines"]:
                wrong[r["line"]] += r["err"]
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    y = y.mean(1)
    f0, rate = track(path)
    ratio = between(y, sr, f0, rate)[:, 1]
    rows = []
    for line, ns in lines.items():
        s, e = ns[0]["start"], ns[-1]["end"]
        rows.append((float(np.average([n["pitch"] for n in ns], weights=[n["end"] - n["start"] for n in ns])), s, e, float(np.nanmedian(ratio[int(s / HOP):int(e / HOP)])), wrong[line]))
    if a.side == "soft":                                                # 雑音の少なさだけで選ぶと、倍音だけの、機械っぽい行にかたよる
        from buzz_check import frames
        when, _, gap = frames(path)
        inside = [gap[(6000, 9000)][(when >= r[1]) & (when <= r[2])] for r in rows]
        rows = [(float(np.median(g)) if len(g) >= 5 else 99.0, *r[1:]) for r, g in zip(rows, inside)]
    chosen, pieces, fade = pick(rows, a.side == "high", quiet=BREATHY if a.side == "soft" else QUIET), [], int(0.02 * sr)
    for i in chosen:
        _, s, e, noise, _ = rows[i]
        x = y[int(max(0, s - 0.05) * sr):int((e + 0.1) * sr)].copy()
        x[:fade] *= np.linspace(0, 1, fade)
        x[-fade:] *= np.linspace(1, 0, fade)
        pieces += [x, np.zeros(int(0.15 * sr), np.float32)]
        print(f"行 {list(lines)[i]}  {s:.1f}〜{e:.1f} 秒  {'響き' if a.side == 'soft' else '高さ'} {rows[i][0]:.1f}  雑音 {noise:.1f} dB")
    out = np.concatenate(pieces)[:int((SECONDS + 1) * sr)]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(a.out), out * (0.7 / np.abs(out).max()), sr, subtype="PCM_16")
    print(f"{a.out}  {len(out) / sr:.1f} 秒")


if __name__ == "__main__":
    main()
