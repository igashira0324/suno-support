"""同じ元から作った何本かのテイク (rerender.py の voice か mix) を聴き取り、行ごとに良いテイクをつなぐ。

    server/venv comp.py ov_xxxxxxxx テイク [テイク …] --out <名前> [--pick small]

行ごとの点 = 言葉の誤り (かな 1 文字あたり、--pick のモデル) + 音程の外れ (--pitch 倍) + 前の行と違うテイクに替える手間 (--stay)。
言葉の数字は、選ぶのに使っていないモデル (large-v3-turbo) で測り直して出す。つなぎ目は行と行のあいだの、いちばん静かな所 (50 ms で重ねる)。
出力: work/<ov_…>/<out>/{render.wav, job.json}   (歌だけなら mixdown.py --voice にそのまま渡せる)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
sys.path.insert(0, str(HERE))
import judge  # noqa: E402

SR = 48000


def off_pitch(f0: np.ndarray, rate: int, notes: list, before: np.ndarray = None) -> float:
    """楽譜の音から 50 セントより外れているフレームの割合 (音の頭と終わりは除く)。
    before = 元の歌の f0。渡すと、元の歌では声が出ていたのに声が消えたフレームも、外れに数える。"""
    bad = total = 0
    for n in notes:
        at = slice(int((n["start"] + 0.06) * rate), int((n["end"] - 0.06) * rate))
        x = f0[at]
        lost = 0
        if before is not None:
            y = before[at][:len(x)]
            lost = int(((x[:len(y)] == 0) & (y > 0)).sum())
        x = x[x > 0]
        total += len(x) + lost
        bad += lost + int((np.abs(1200 * np.log2(x / (440 * 2 ** ((n["pitch"] - 69) / 12)))) > 50).sum())
    return bad / max(1, total)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("takes", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--between", type=Path, help="歌っていない所に使う、作り直す前の音 (mix のとき)")
    ap.add_argument("--pick", default="small")
    ap.add_argument("--pitch", type=float, default=1.0, help="楽譜の高さから外れた割合の重み")
    ap.add_argument("--stay", type=float, default=0.02, help="テイクを替えることへの減点。同じ元の声から作ったテイクは声が似ているので、小さくてよい")
    ap.add_argument("--check", default="large-v3-turbo")
    a = ap.parse_args()
    import soundfile as sf
    from f0_track import track
    from flash_song import Lease
    base = HERE / "work" / a.task
    jobs = {t: json.loads((base / t / "job.json").read_text(encoding="utf-8")) for t in a.takes}
    voice, mode = next((j["voice"], j["mode"]) for j in jobs.values())
    score = json.loads((V3 / f"fs_{a.task}" / voice / "score.json").read_text(encoding="utf-8"))
    lines = judge.lines_of(score)
    heard = lambda t: base / t / f"comp_{a.pick}.json"  # noqa: E731    前に聴き取った結果 (同じテイクを何度も聴かない)
    fresh = [t for t in a.takes if not heard(t).exists()]
    if fresh:
        with Lease():
            for t, got in judge.read_words([(t, base / t / "render.wav") for t in fresh], score, [a.pick], say=lambda *_a, **_k: None).items():
                track(base / t / "render.wav")
                heard(t).write_text(json.dumps(got[a.pick], ensure_ascii=False), encoding="utf-8")
    first = V3 / f"fs_{a.task}" / voice / "vocal.wav"
    before = track(first)[0] if first.exists() else None
    read = {}
    for t in a.takes:
        f0, rate = track(base / t / "render.wav")
        read[t] = {**json.loads(heard(t).read_text(encoding="utf-8")), "off": {str(i): off_pitch(f0, rate, ns, before) for i, ns in lines.items()}}
    ids = list(lines)
    cost = np.zeros((len(ids), len(a.takes)))
    for j, t in enumerate(a.takes):
        rows = {r["line"]: r for r in read[t]["lines"]}
        for i, lid in enumerate(ids):
            cost[i, j] = rows[lid]["err"] / max(1, len(rows[lid]["want"])) + a.pitch * read[t]["off"][str(lid)]
        print(f"{t}: {a.pick} の誤り {100 * read[t]['cer']:.1f}%  音程の外れ {100 * np.mean(list(read[t]['off'].values())):.1f}%  点の平均 {cost[:, j].mean():.3f}", flush=True)
    best = cost[0] + 0.0
    back = []
    for i in range(1, len(ids)):
        step = best[:, None] + a.stay * (1 - np.eye(len(a.takes)))
        back.append(step.argmin(0))
        best = step.min(0) + cost[i]
    at = int(best.argmin())
    chosen = [at]
    for row in reversed(back):
        at = int(row[at])
        chosen.append(at)
    chosen = chosen[::-1]
    audio = [sf.read(base / t / "render.wav", dtype="float32", always_2d=True)[0].T for t in a.takes]
    if mode != "voice":                                         # 書き出すときに山を収めて下げたぶんを戻す。戻さないと、つなぎ目で音量が変わる
        audio = [x * max(1.0, jobs[t].get("peak", 0) / 0.98) for x, t in zip(audio, a.takes)]
    n = min(x.shape[1] for x in audio)
    # テイクが替わる所だけ、行と行のあいだの、両方のテイクがいちばん静かな所でつなぐ。伴奏ごとつなぐときは、長めに重ねて音色の違いを隠す
    out, now = audio[chosen[0]][:, :n].copy(), chosen[0]
    for i, lid in enumerate(ids[:-1]):
        nxt = chosen[i + 1]
        if nxt == now:
            continue
        a0, b0 = max(x["end"] for x in lines[lid]), min(x["start"] for x in lines[ids[i + 1]])
        fade = int((0.05 if mode == "voice" else float(np.clip(0.6 * (b0 - a0), 0.05, 0.4))) * SR)
        lo, hi = int((a0 - 0.05) * SR), max(int((b0 + 0.02) * SR), int((a0 - 0.05) * SR) + 3 * fade)
        power = sum((audio[k][:, lo:hi] ** 2).sum(0) for k in (now, nxt))
        smooth = np.convolve(power, np.ones(fade), "same")
        cut = lo + int(np.argmin(smooth[fade // 2: -(fade // 2)])) + fade // 2
        rise = np.sin(np.clip((np.arange(n) - (cut - fade / 2)) / fade, 0, 1) * np.pi / 2).astype(np.float32) ** 2
        out = out * (1 - rise) + audio[nxt][:, :n] * rise
        now = nxt
    if a.between:                                               # 歌っていない所 (1.6 秒以上) は、作り直す前の音に戻す
        plain = sf.read(a.between, dtype="float32", always_2d=True)[0].T[:, :n]
        at, weight = np.arange(n) / SR, np.zeros(n, np.float32)
        spans = [(min(x["start"] for x in ns), max(x["end"] for x in ns)) for ns in lines.values()]
        for k, (b0, e0) in enumerate(spans):
            stop = spans[k + 1][0] if k + 1 < len(spans) and spans[k + 1][0] - e0 < 1.6 else e0 + 0.7
            weight = np.maximum(weight, np.clip(np.minimum((at - (b0 - 0.55)) / 0.25, (stop + 0.1 - at) / 0.35), 0, 1))
        out = out * np.sin(weight * np.pi / 2) ** 2 + plain * np.cos(weight * np.pi / 2) ** 2
        print(f"作り直しを使う時間 {100 * weight.mean():.0f}%")
    if mode != "voice":
        from mixdown import finish
        out, _, lufs = finish(out, [])
        print(f"仕上げ {lufs:.1f} LUFS")
    into = base / a.out
    into.mkdir(exist_ok=True)
    sf.write(into / "render.wav", out.T, SR, subtype="PCM_24")
    (into / "job.json").write_text(json.dumps({"mode": mode, "voice": voice, "takes": a.takes, "chosen": dict(zip(map(str, ids), chosen))},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
    picked = [a.takes[c] for c in chosen]
    print(f"つないだ版: {a.pick} の誤り {100 * sum(next(r['err'] for r in read[t]['lines'] if r['line'] == lid) for t, lid in zip(picked, ids)) / sum(len(next(r['want'] for r in read[picked[0]]['lines'] if r['line'] == lid)) for lid in ids):.1f}%  "
          f"音程の外れ {100 * np.mean([read[t]['off'][str(lid)] for t, lid in zip(picked, ids)]):.1f}%")
    print("選んだテイク:", " ".join(str(c) for c in chosen), f" 点 {np.mean([cost[i, c] for i, c in enumerate(chosen)]):.3f} (1 本だけなら最良 {cost.mean(0).min():.3f})")
    with Lease():
        got = judge.read_words([(a.out, into / "render.wav")], score, [a.pick, a.check])
        f0, rate = track(into / "render.wav")
    judge.update(into / "judge.json", {"words_mix": got[a.out]})
    print(f"音程の外れ {100 * np.mean([off_pitch(f0, rate, lines[lid], before) for lid in ids]):.1f}%")


if __name__ == "__main__":
    main()
