"""新しい伴奏に載せた歌 (band_join.py) を確かめる。GPU、1 曲 40 秒ほど。

    server/venv band_check.py <曲> song_v6_rock --score lead_flow

歌だけで分かること (旋律・雑音・裏返り・息継ぎなど) は、元の伴奏の版と同じ歌なので、check_song.py と同じ測り方で、元の曲の時刻のまま測る。ここで足すのは、伴奏を替えたことで変わる 4 つ
  言葉    新しい伴奏が鳴っているまま聞き取った、文字の誤り
  拍      載せた歌と、新しい演奏の中でもともと歌われていた声 (抜いた歌) の時刻のずれ。同じ旋律なので、10 秒ごとに前後へずらして、いちばん合う所を探す
  主役    コーラスの鳴る区間で、主役の旋律が聞こえる時間
  音量
出力: work/<曲>/<版>/check.json (check_song.py と同じ形)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import warnings
from pathlib import Path
from typing import List, Tuple

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "vocal_add_v3"
V3 = OLD / "work"
sys.path[:0] = [str(HERE), str(OLD), str(HERE.parent / "vocal_add_v2"), str(HERE.parents[1] / "server")]

WORDS = {"large-v3-turbo": 0.05, "small": 0.08}  # 伴奏が鳴っているままなので、歌だけの線 (2・3 %) よりゆるい。元の伴奏の 3 曲は 2.4〜3.3・1.1〜7.3 %、新しい伴奏の 3 曲は 0.7〜4.7・2.6〜5.6 %
BEAT = 100                                       # 歌の位置のずれの中央 (ミリ秒)。Flash の歌手は、拍よりすこし遅れて歌うので、0 にはならない (これまでの 3 曲で −50〜+10)
BLOCK, REACH = 10.0, 0.35                        # 何秒ごとに、前後何秒まで探すか
ASTRAY = 0.15                                    # ずらすと、同じ高さになる割合がこれより増える所は、位置が違う。長くのばす音の続く所は、ずらしてもあまり変わらない (これまでの最大は 0.11)
LOOSE = 0.02                                     # 拍から離れて置いた音 (band_join.py の astray) が、これより多ければ知らせる
CLEAR = 0.40                                     # いちばん合うところでも、同じ高さがこれより少ない 10 秒は、歌がほとんど無いので見ない


def semitones(f0: np.ndarray) -> np.ndarray:
    return np.where(f0 > 0, 69 + 12 * np.log2(np.maximum(f0, 1) / 440), np.nan)


def lags(mine: np.ndarray, theirs: np.ndarray, rate: float) -> List[Tuple[float, int, float, float]]:
    """[(秒, ずれ ミリ秒。+ は載せた歌のほうが遅い, ずらしたときに同じ高さになる割合, いまの割合)]"""
    n = min(len(mine), len(theirs))
    a, b, out, reach, size = semitones(mine[:n]), semitones(theirs[:n]), [], int(REACH * rate), int(BLOCK * rate)
    for lo in range(0, n - size // 2, size):
        hi, best = min(n, lo + size), []
        for lag in range(-reach, reach + 1):
            begin, end = max(0, lo, -lag), min(n, hi, n - lag)
            gap = np.abs((a[begin + lag:end + lag] - b[begin:end] + 6) % 12 - 6)
            both = np.isfinite(gap)
            best.append(float((gap[both] <= 0.6).sum() / max(1, np.isfinite(b[begin:end]).sum())) if both.sum() > 50 else 0.0)
        best = np.convolve(best, np.ones(5) / 5, "same")
        k = int(np.argmax(best))
        out.append((lo / rate, round((k - reach) / rate * 1000), round(float(best[k]), 2), round(float(best[reach]), 2)))
    return out


def check(task: str, name: str, score_name: str) -> dict:
    import pyloudnorm
    import soundfile as sf
    from band_join import crowded, in_front, load
    from band_song import read
    from check_song import LEAD_HEARD, LOUD, LOUD_ROOM, PEAK, check_voice, misheard, row
    from f0_track import track
    from follow_lead import clock
    from judge import read_words
    folder = HERE / "work" / task / name
    made, score, plan = read(folder / "mix.json"), read(folder / "score.json"), read(V3 / f"cs_{task}" / "plan.json")
    notes = [n for s in score["sections"] for n in s["notes"]]
    out = [r for r in check_voice(task, made["voice"], score_name) if r["key"] != "words"]

    words = read_words([(name, folder / "render.wav")], score, list(WORDS), say=lambda *a, **k: None)[name]
    wrong = {m: words[m]["cer"] for m in WORDS}
    out.insert(1, row("words", "歌詞どおりに聞こえる", all(wrong[m] <= line for m, line in WORDS.items()), max(wrong.values()), WORDS["small"],
                      f"新しい伴奏が鳴ったままの、書き起こしの誤り {'、'.join(f'{v:.1%}' for v in wrong.values())} (聞き取りのモデル {len(wrong)} つ)",
                      "示した行を聴いて、聞き取れれば、そのままでよい。多ければ、同じ編成の別の演奏で作り直すか、その行を歌いやすい言葉に替える", misheard(words, notes)))

    lead, rate = track(folder / "lead.wav")
    theirs, _ = track(V3 / f"fs_{task}" / made["band"] / "vocals.wav")
    found = [r for r in lags(lead, theirs, rate) if r[2] >= CLEAR]
    middle = float(np.median([r[1] for r in found])) if found else 0.0
    astray = [r for r in found if r[2] - r[3] > ASTRAY]
    loose = made.get("astray") or []                                                      # 拍から 80 ミリ秒より離れて置いた音 (band_join.py)
    out.append(row("beat", "新しい伴奏の拍に合っている", bool(found) and abs(middle) <= BEAT and not astray and len(loose) <= LOOSE * len(notes), len(astray), 0,
                   f"もとの演奏で歌われていた位置とのずれ {abs(middle):.0f} ミリ秒 ({'遅い' if middle > 0 else '早い'}ほう)、伴奏からはずれている所 {len(astray)} / {len(found)}、拍から離れて歌う音 {len(loose)} / {len(notes)}",
                   "同じ編成の別の演奏で作り直す。拍から離れて歌う音が多いのは、元の曲で拍が余る小節をまたいで歌っているとき",
                   [f"{clock(t)} から 10 秒、{abs(lag)} ミリ秒{'遅い' if lag > 0 else '早い'}" for t, lag, _, _ in astray] + [clock(t) for t in loose[:5]]))

    if made["harmony"]:
        found = in_front(load(folder / "vocals.wav"), load(folder / "lead.wav"), crowded(made["harmony"], score["sections"], plan))
        rows = [(plan["sections"][k - 1]["label"], share) for k, (share, _) in found.items()]
        if rows:
            low = min(share for _, share in rows)
            out.append(row("lead", "コーラスに主役が埋もれない", low >= LEAD_HEARD, low, LEAD_HEARD, "主役の旋律が聞こえる時間 " + "、".join(f"{label} {share:.0%}" for label, share in rows),
                           "元の伴奏の版で合格していれば、そのまま聴いて決める", [label for label, share in rows if share < LEAD_HEARD]))

    mix, sr = sf.read(str(folder / "render.wav"), dtype="float32", always_2d=True)
    lufs = pyloudnorm.Meter(sr).integrated_loudness(mix.astype(np.float64))
    top = 20 * np.log10(float(np.abs(mix).max()) + 1e-9)
    out.append(row("loud", "音量がそろい、音割れがない", abs(lufs - LOUD) <= LOUD_ROOM and top <= PEAK, lufs, LOUD, f"{lufs:.1f} LUFS、いちばん大きい所 {top:.1f} dB", "仕上げの音量を合わせ直す"))
    return {"task": task, "name": name, "voice": made["voice"], "band": made["band"], "ok": all(r["ok"] for r in out), "checks": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("name")
    ap.add_argument("--score", default="lead_flow", help="歌の楽譜 (v3 の版の名前)")
    a = ap.parse_args()
    from gpu_turn import HELD, Lease
    with Lease(patience=1800):
        os.environ[HELD] = "1"
        r = check(a.task, a.name, a.score)
    (HERE / "work" / a.task / a.name / "check.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{a.name} ({r['voice']}): {'すべて合格' if r['ok'] else '確かめてほしい所があります'}")
    for x in r["checks"]:
        print(f"  {'合格' if x['ok'] else '不合格'}  {x['title']}: {x['said']}" + ("" if x["ok"] else "".join(f"\n         {place}" for place in x["where"]) + f"\n         直し方: {x['fix']}"))


if __name__ == "__main__":
    main()
