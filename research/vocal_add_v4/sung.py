"""歌だけの WAV を楽譜と比べる: 音程・歌い回し・声と伴奏の大きさの差。GPU は RMVPE に少しだけ使う。

    server/venv sung.py ov_xxxxxxxx 名前 [名前 …]        名前は v4 の版 (vocals.wav) か、v3 の版 (fs_…/<名前>/vocal.wav)

  音程       楽譜の音から 50 セント以内のフレームの割合。( ) はオクターブ違いも合っていると数えたとき
  ビブラート  0.35 秒以上の音の後ろ半分で、4〜8 Hz の揺れの幅 (セント、片側) の中央値と、10 セント以上揺れている音の割合
  しゃくり   音の頭 80 ms の、楽譜との差 (セント) の中央値の絶対値。人の歌は下から入ることが多い
  抑揚       行の中の音量の幅 (dB、10〜90%)。サビ − A メロ = サビでどれだけ大きく歌うか
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
sys.path.insert(0, str(HERE))


def notes_of(score: dict) -> list:
    return [(n["start"], n["end"], n["pitch"], n["line"], k) for k, sec in enumerate(score["sections"]) for n in sec["notes"]]


def study(path: Path, score: dict) -> dict:
    import librosa
    from f0_track import track
    f0, rate = track(path)
    y, sr = librosa.load(str(path), sr=24000, mono=True)                       # 1 コマをちょうど 10 ms にする
    loud = 20 * np.log10(librosa.feature.rms(y=y, frame_length=1024, hop_length=sr // 100)[0] + 1e-6)
    good = octave = total = 0
    wobble, scoop, levels = [], [], {}
    for start, end, pitch, line, sec in notes_of(score):
        a, b = int(start * rate), int(end * rate)
        cents = np.full(b - a, np.nan)
        seg = f0[a:b]
        cents[: len(seg)][seg > 0] = 1200 * np.log2(seg[seg > 0] / (440 * 2 ** ((pitch - 69) / 12)))
        core = cents[6:-6] if b - a > 16 else cents
        core = core[~np.isnan(core)]
        total += len(core)
        good += int((np.abs(core) <= 50).sum())
        octave += int((np.abs((core + 600) % 1200 - 600) <= 50).sum())
        head = cents[:8][~np.isnan(cents[:8])]
        if len(head) >= 3:
            scoop.append(abs(float(np.median(head))))
        if end - start >= 0.35:
            tail = cents[(b - a) // 2:]
            if np.isfinite(tail).mean() > 0.9 and len(tail) >= 16:
                tail = np.interp(np.arange(len(tail)), np.flatnonzero(np.isfinite(tail)), tail[np.isfinite(tail)])
                t = np.arange(len(tail))
                tail = tail - np.polyval(np.polyfit(t, tail, 1), t)
                n = 256
                spectrum = np.abs(np.fft.rfft(tail * np.hanning(len(tail)), n)) * 4 / len(tail)
                f = np.fft.rfftfreq(n, 1 / rate)
                wobble.append(float(spectrum[(f >= 4) & (f <= 8)].max()))
        levels.setdefault((sec, line), []).append(loud[a:b])
    lines = {k: np.concatenate(v) for k, v in levels.items() if v}
    inner = [np.percentile(v, 90) - np.percentile(v, 10) for v in lines.values()]
    kinds = [str(s.get("label", "")).split()[0] for s in score["sections"]]
    mean = lambda want: np.mean([np.percentile(v, 75) for (s, _), v in lines.items() if kinds[s] in want] or [np.nan])  # noqa: E731
    return {"pitch": round(100 * good / max(1, total), 1), "pitch_any_octave": round(100 * octave / max(1, total), 1),
            "vibrato_cents": round(float(np.median(wobble)), 1), "vibrato_share": round(float(np.mean(np.array(wobble) >= 10)), 2),
            "scoop_cents": round(float(np.median(scoop)), 1), "inner_db": round(float(np.median(inner)), 1),
            "chorus_minus_verse_db": round(float(mean(["Chorus"]) - mean(["Verse"])), 1), "voiced": round(float((f0 > 0).mean()), 3)}


def main() -> None:
    task, names = sys.argv[1], sys.argv[2:]
    labels = [s["label"] for s in json.loads((V3 / f"cs_{task}" / "plan.json").read_text(encoding="utf-8"))["sections"]]
    for name in names:
        new, old = HERE / "work" / task / name, V3 / f"fs_{task}" / name
        path = next(p for p in (new / "vocals.wav", new / "render.wav", old / "voice.wav", old / "vocal.wav") if p.exists())
        job = json.loads((new / "job.json").read_text(encoding="utf-8")) if (new / "job.json").exists() else {}
        score = json.loads((V3 / f"fs_{task}" / (name if old.exists() else job.get("voice", "vc_compose")) / "score.json").read_text(encoding="utf-8"))
        for s, label in zip(score["sections"], labels):
            s["label"] = s.get("label") or label
        r = study(path, score)
        print(f"{name:42s} 音程 {r['pitch']}% ({r['pitch_any_octave']}) ビブラート {r['vibrato_cents']} セント・{r['vibrato_share']:.0%} "
              f"しゃくり {r['scoop_cents']} 行の中の抑揚 {r['inner_db']} dB サビ−Aメロ {r['chorus_minus_verse_db']} dB", flush=True)


if __name__ == "__main__":
    main()
