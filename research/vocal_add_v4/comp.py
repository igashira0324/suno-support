"""同じ元から作った何本かのテイク (rerender.py の voice か mix) を聴き取り、行ごとに良いテイクをつなぐ。

    server/venv comp.py ov_xxxxxxxx テイク [テイク …] --out <名前> [--pick small [large-v3-turbo]]

行ごとの点 = 言葉の誤り (かな 1 文字あたり、--pick のモデルの平均) + 音程の外れ (--pitch 倍) + 雑音が目立つ時間 (--noise 倍) + 言葉の途中ではっきり切れた所 (1 つにつき --cut)
          + 声が裏返った所 (1 つにつき --flip) + 外れた音 (1 つにつき --miss) + 前の行と違うテイクに替える手間 (--stay)。
言葉の数字は、large-v3-turbo でも測り直して出す (選ぶのに使っていなければ、甘くならない数字)。つなぎ目は行と行のあいだの、いちばん静かな所 (50 ms で重ねる)。
出力: work/<ov_…>/<out>/{render.wav, job.json}   (歌だけなら mixdown.py --voice にそのまま渡せる)
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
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


def heard_before(kept: Path, take: Path, spans: dict) -> bool:
    """前に聴き取った結果を使えるか。テイクを歌い直したあとや、聞き取らせる範囲 (楽譜・judge.windows) が変わったあとの結果と、聞き取った文を残していない古い結果は使わない。"""
    if not kept.exists() or kept.stat().st_mtime < take.stat().st_mtime:
        return False
    found = json.loads(kept.read_text(encoding="utf-8"))
    return found.get("spans") == spans and all("text" in r for r in found["lines"])


def origins(takes: list, jobs: dict, chosen: dict) -> tuple:
    """つないだ版どうしをつないだとき、もとのテイクまでたどる → (テイクの名前, {行: 何本目か})。重ねて歌わせるとき (balance.py) に、主役の使っていないテイクが分かるように。"""
    made = {t: jobs[t].get("chosen") for t in takes}
    names = list(dict.fromkeys(x for t in takes for x in (jobs[t]["takes"] if made[t] else [t])))
    return names, {line: names.index(jobs[takes[k]]["takes"][made[takes[k]][line]] if made[takes[k]] else takes[k]) for line, k in chosen.items()}


def join(audio: list, chosen: list, lines: dict, voice: bool = True) -> tuple:
    """行ごとに選んだ音を 1 本につなぐ → (音, [(つないだ所のサンプル, そこから先は何本目か), …])。chosen = 行ごとに、audio の何本目か。
    替わる所だけ、行と行のあいだの、両方がいちばん静かな所でつなぐ。伴奏ごとつなぐとき (voice=False) は、長めに重ねて音色の違いを隠す。"""
    n, ids = min(x.shape[1] for x in audio), list(lines)
    out, now, cuts = audio[chosen[0]][:, :n].copy(), chosen[0], []
    for i, nxt in enumerate(chosen[1:]):
        if nxt == now:
            continue
        a0, b0 = max(x["end"] for x in lines[ids[i]]), min(x["start"] for x in lines[ids[i + 1]])
        fade = int((0.05 if voice else float(np.clip(0.6 * (b0 - a0), 0.05, 0.4))) * SR)
        lo, hi = int((a0 - 0.05) * SR), max(int((b0 + 0.02) * SR), int((a0 - 0.05) * SR) + 3 * fade)
        power = sum((audio[k][:, lo:hi] ** 2).sum(0) for k in (now, nxt))
        smooth = np.convolve(power, np.ones(fade), "same")
        cut = lo + int(np.argmin(smooth[fade // 2: -(fade // 2)])) + fade // 2
        rise = np.sin(np.clip((np.arange(n) - (cut - fade / 2)) / fade, 0, 1) * np.pi / 2).astype(np.float32) ** 2
        out, now = out * (1 - rise) + audio[nxt][:, :n] * rise, nxt
        cuts.append((cut, nxt))
    return out, cuts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("takes", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--between", type=Path, help="歌っていない所に使う、作り直す前の音 (mix のとき)")
    ap.add_argument("--pick", nargs="+", default=["small"])
    ap.add_argument("--pitch", type=float, default=1.0, help="楽譜の高さから外れた割合の重み")
    ap.add_argument("--noise", type=float, default=0.5, help="雑音が目立つ時間 (noise_check.py) の割合の重み")
    ap.add_argument("--cut", type=float, default=0.3, help="言葉の途中ではっきり切れた所 (phrase_check.py) 1 つの減点。かな 12 文字の行で、4 文字を聞き違えられるのと同じ")
    ap.add_argument("--flip", type=float, default=0.3, help="声が裏返った所 (check_song.flips) 1 つの減点。--pitch は音の頭と終わりを見ないので、短い音の裏返りはこちらで数える")
    ap.add_argument("--miss", type=float, default=0.0, help="高さの中央値が半音の半分以上ずれた音 (check_song.off_notes) 1 つの減点。--pitch は時間の割合なので、短い音が丸ごと外れてもほとんど効かない")
    ap.add_argument("--gasp", type=float, default=0.0, help="楽譜では休むのに、息を継がずに次の行へ続けて歌った所 (phrase_check.breathless) 1 つの減点。0 なら測らない")
    ap.add_argument("--buzz", type=float, default=0.0, help="機械っぽい響き (buzz_check.by_line) の重み。0 なら測らない (1 本 6 秒かかる)")
    ap.add_argument("--stay", type=float, default=0.02, help="テイクを替えることへの減点。同じ元の声から作ったテイクは声が似ているので、小さくてよい")
    ap.add_argument("--tight", type=float, default=0.10, help="行のあいだがこれ (秒) より短い所では、なるべくテイクを替えない (--stay の 5 倍)。歌がつながっている所で声が変わると、つなぎ目が聞こえる")
    ap.add_argument("--check", default="large-v3-turbo")
    a = ap.parse_args()
    import librosa  # noqa: F401    下で 2 つのスレッドが使う。初めての読み込みが重なると失敗することがあるので、先に 1 度だけ読む
    import soundfile as sf
    import torch  # noqa: F401
    import whisper  # noqa: F401
    from check_song import flips, notes_in, off_notes
    from f0_track import track
    from flash_song import Lease
    from noise_check import share_by_line
    from phrase_check import breathless, clear_breaks
    base = HERE / "work" / a.task
    jobs = {t: json.loads((base / t / "job.json").read_text(encoding="utf-8")) for t in a.takes}
    voice, mode = next((j["voice"], j["mode"]) for j in jobs.values())
    score = json.loads((V3 / f"fs_{a.task}" / voice / "score.json").read_text(encoding="utf-8"))
    lines = judge.lines_of(score)
    heard = lambda t, model: base / t / f"comp_{model}.json"  # noqa: E731    前に聴き取った結果 (同じテイクを何度も聴かない)
    spans = {str(lid): [round(x, 3) for x in span] for lid, span in judge.windows(lines).items()}
    fresh = {model: [t for t in a.takes if not heard_before(heard(t, model), base / t / "render.wav", spans)] for model in a.pick}
    with Lease() if any(fresh.values()) else nullcontext(), ThreadPoolExecutor(4) as pool:
        # 言葉を聞き取っているあいだに、声の高さ (GPU) を読み、そのあと雑音 (CPU で 1 本 1.5 秒) を 3 本ずつ調べる
        pitched = pool.submit(lambda: [track(base / t / "render.wav")[1] for t in a.takes])
        noisy = {t: pool.submit(lambda t=t: pitched.result() and share_by_line(base / t / "render.wav", lines)) for t in a.takes} if mode == "voice" else {}
        for model, takes in fresh.items():
            found = judge.read_words([(t, base / t / "render.wav") for t in takes], score, [model], say=lambda *_a, **_k: None) if takes else {}
            for t, got in found.items():
                heard(t, model).write_text(json.dumps({**got[model], "spans": spans}, ensure_ascii=False), encoding="utf-8")
        pitched.result()
    rough = {t: {} for t in a.takes}
    if a.buzz:
        from buzz_check import by_line
        with ThreadPoolExecutor(3) as pool:
            rough = dict(zip(a.takes, pool.map(lambda t: by_line(base / t / "render.wav", lines), a.takes)))
    first = V3 / f"fs_{a.task}" / voice / "vocal.wav"
    before = track(first)[0] if first.exists() else None
    read = {}
    for t in a.takes:
        f0, rate = track(base / t / "render.wav")
        words = [judge.recount(json.loads(heard(t, model).read_text(encoding="utf-8"))) for model in a.pick]
        length = {r["line"]: max(1, len(r["want"])) for r in words[0]["lines"]}
        wrong = [{r["line"]: r["err"] / length[r["line"]] for r in found["lines"]} for found in words]
        read[t] = {"cer": np.mean([found["cer"] for found in words]), "wrong": {lid: np.mean([w[lid] for w in wrong]) for lid in lines},
                   "off": {str(i): off_pitch(f0, rate, ns, before) for i, ns in lines.items()},
                   "noise": noisy[t].result() if mode == "voice" else dict.fromkeys(lines, 0.0),
                   "cut": clear_breaks(base / t / "render.wav", score) if mode == "voice" else {},
                   "gasp": breathless(base / t / "render.wav", score) if a.gasp else {},
                   "flip": Counter(line for line, *_ in flips(f0, rate, notes_in(score))) if mode == "voice" else {},
                   "miss": Counter(line for line, *_ in off_notes(f0, rate, notes_in(score))[0]) if mode == "voice" else {}}
    ids, pick = list(lines), "・".join(a.pick)
    cost = np.zeros((len(ids), len(a.takes)))
    for j, t in enumerate(a.takes):
        for i, lid in enumerate(ids):
            cost[i, j] = read[t]["wrong"][lid] + a.pitch * read[t]["off"][str(lid)] + a.noise * read[t]["noise"][lid] \
                + a.cut * read[t]["cut"].get(lid, 0) + a.flip * read[t]["flip"].get(lid, 0) + a.miss * read[t]["miss"].get(lid, 0) + a.buzz * rough[t].get(lid, 0) + a.gasp * read[t]["gasp"].get(lid, 0)
        print(f"{t}: {pick} の誤り {100 * read[t]['cer']:.1f}%  音程の外れ {100 * np.mean(list(read[t]['off'].values())):.1f}%  雑音 {100 * np.mean(list(read[t]['noise'].values())):.0f}%  切れ {sum(read[t]['cut'].values())}  裏返り {sum(read[t]['flip'].values())}  点の平均 {cost[:, j].mean():.3f}", flush=True)
    best = cost[0] + 0.0
    back = []
    for i in range(1, len(ids)):
        gap = min(x["start"] for x in lines[ids[i]]) - max(x["end"] for x in lines[ids[i - 1]])
        step = best[:, None] + a.stay * (5 if gap < a.tight else 1) * (1 - np.eye(len(a.takes)))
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
    out, _ = join(audio, chosen, lines, mode == "voice")
    n = out.shape[1]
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
    names, origin = origins(a.takes, jobs, dict(zip(map(str, ids), chosen)))
    (into / "job.json").write_text(json.dumps({"mode": mode, "voice": voice, "takes": names, "chosen": origin},
                                              ensure_ascii=False, indent=1), encoding="utf-8")
    picked = [a.takes[c] for c in chosen]
    print(f"つないだ版: {pick} の誤り {100 * np.average([read[t]['wrong'][lid] for t, lid in zip(picked, ids)], weights=[length[lid] for lid in ids]):.1f}%  "
          f"音程の外れ {100 * np.mean([read[t]['off'][str(lid)] for t, lid in zip(picked, ids)]):.1f}%")
    print("選んだテイク:", " ".join(str(c) for c in chosen), f" 点 {np.mean([cost[i, c] for i, c in enumerate(chosen)]):.3f} (1 本だけなら最良 {cost.mean(0).min():.3f})")
    with Lease():
        got = judge.read_words([(a.out, into / "render.wav")], score, list(dict.fromkeys([*a.pick, a.check])))
        f0, rate = track(into / "render.wav")
    judge.update(into / "judge.json", {"words_mix": got[a.out]})
    print(f"音程の外れ {100 * np.mean([off_pitch(f0, rate, lines[lid], before) for lid in ids]):.1f}%")


if __name__ == "__main__":
    main()
