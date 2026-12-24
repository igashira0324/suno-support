"""聴き比べを作る: 1 曲通しの MP3、A メロ・サビ・3 番の頭を版ごとに続けて並べた短い MP3、切り替えて聴けるページ。CPU だけ、30 秒ほど。

    server/venv compare.py ov_xxxxxxxx --out outputs/listen_v4 --versions versions.json [--by-clip]

versions.json = [{"name": "見出し", "note": "説明", "file": "WAV", "words": [turbo %, small %], "like": 近さ %, "lead": 主旋律との一致 %}, …]
file はリポジトリからの相対か絶対パス。words・like・lead は無くてもよい。
版の前に、番号の数だけ「ピッ」と鳴る。どの版も同じ聞こえの大きさ (-15 LUFS) にそろえる (大きい方が良く聞こえてしまうため)。
--by-clip を付けると、同じ場面を版 1、2、3… と続けて並べる (付けないときは、版ごとに全部の場面を続ける)。
"""
from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = ROOT / "research" / "vocal_add_v3"
sys.path.insert(0, str(V3))
SR, LOUDNESS = 44100, -15.0


def ready(path: Path) -> np.ndarray:
    import librosa
    import pyloudnorm
    y, _ = librosa.load(str(path), sr=SR, mono=False)
    y = np.atleast_2d(y)[:2]
    gain = 10 ** ((LOUDNESS - pyloudnorm.Meter(SR).integrated_loudness(y.T.astype(np.float64))) / 20)
    return (y * min(gain, 0.98 / float(np.abs(y).max()))).astype(np.float32)


def mp3(x: np.ndarray, target: Path, rate: str = "224k") -> None:
    import soundfile as sf
    part = target.with_suffix(".wav")
    sf.write(str(part), x.T, SR, subtype="PCM_16")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(part), "-b:a", rate, str(target)], check=True)
    part.unlink()


def beeps(n: int) -> np.ndarray:
    one = np.concatenate([.12 * np.sin(2 * np.pi * 880 * np.arange(int(.11 * SR)) / SR) * np.hanning(int(.11 * SR)), np.zeros(int(.12 * SR))])
    x = np.concatenate([np.zeros(int(.5 * SR))] + [one] * n + [np.zeros(int(.35 * SR))])
    return np.stack([x, x]).astype(np.float32)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--versions", type=Path, required=True)
    ap.add_argument("--clips", nargs="+", default=["0:4", "2:8", "3:4"], help="区間の番号 : 小節数")
    ap.add_argument("--by-clip", action="store_true")
    a = ap.parse_args()
    from listen import PAGE, clock
    versions = json.loads(a.versions.read_text(encoding="utf-8"))
    plan = json.loads((V3 / "work" / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    out = a.out if a.out.is_absolute() else ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(3) as pool:
        audio = list(pool.map(lambda v: ready(ROOT / v["file"]), versions))
        list(pool.map(lambda kx: mp3(kx[1], out / f"song1_{kx[0]}.mp3"), enumerate(audio, 1)))
    bar, parts, marks = 240 / plan["tempo"], [], []
    clips = [(plan["sections"][int(i)], int(bars)) for i, bars in (c.split(":") for c in a.clips)]
    length = lambda: sum(p.shape[1] for p in parts) / SR  # noqa: E731

    def cut(y: np.ndarray, sec: dict, bars: int) -> np.ndarray:
        n, r = int((bars * bar + 1.4) * SR), int(.25 * SR)
        x = y[:, int((sec["start"] - 1.0) * SR):][:, :n].copy()                 # 区間の 1 秒前から (歌は、小節の頭より前から入ることがある)
        x[:, :r] *= np.linspace(0, 1, r)
        x[:, -r:] *= np.linspace(1, 0, r)
        return np.pad(x, ((0, 0), (0, int(.3 * SR))))

    order = [(k, [c]) for c in clips for k in range(len(audio))] if a.by_clip else [(k, clips) for k in range(len(audio))]
    for k, group in order:
        marks.append((k + 1, length()))
        parts += [beeps(k + 1)] + [cut(audio[k], *c) for c in group]
    x = np.concatenate(parts, 1)
    mp3(x, out / "song1_compare.mp3", "192k")
    melody = any("lead" in v for v in versions)
    rows = "".join(
        f'<tr><td><button class="v" data-song="1" data-id="s1{k}">{k}</button></td><td><b>{html.escape(v["name"])}</b><br><small>{html.escape(v["note"])}</small></td>'
        f'<td class="n">{" / ".join(f"{w:.1f}%" for w in v.get("words", [])) or "–"}</td><td class="n">{v.get("like", "–")}{"%" if "like" in v else ""}</td>'
        + (f'<td class="n">{v.get("lead", "–")}{"%" if "lead" in v else ""}</td>' if melody else "") + "</tr>"
        for k, v in enumerate(versions, 1))
    players = "".join(f'<audio id="s1{k}" preload="metadata" src="song1_{k}.mp3"></audio>' for k in range(1, len(versions) + 1))
    jumps = " ".join(f'<button class="j" data-song="1" data-at="{max(0, s["start"] - 2):.1f}">{html.escape(s["label"])} {clock(s["start"])}</button>'
                     for s in plan["sections"])
    body = (f'<section id="song1"><h2>1 曲目 <small>{clock(plan["duration"])}・{plan["tempo"]:.0f} BPM・{plan["key_name"]}</small></h2>'
            f'<div class="bar"><button class="p" data-song="1">再生</button><input type="range" min="0" max="{plan["duration"]:.0f}" step="0.1" value="0" '
            f'data-song="1" aria-label="再生位置"><output>0:00</output></div><p>{jumps}</p><table><tr><th>版</th><th></th>'
            f'<th>歌詞のかなの誤り率<br><small>伴奏つき（turbo / small）</small></th><th>元のインストとの近さ<br><small>伴奏だけで比較</small></th>'
            + ("<th>主旋律との一致<br><small>歌がインストの旋律と同じ音の時間</small></th>" if melody else "") + f"</tr>{rows}</table>{players}</section>")
    page = PAGE.replace("@SONGS@", body)
    page = page[:page.index("誤り率は、")] + "誤り率は、曲全体を機械に聞き取らせて歌詞と比べたもので、0% に近いほど歌詞どおりです。</p>" + page[page.index("</p>", page.index("誤り率は、")) + 4:]
    (out / "index.html").write_text(page, encoding="utf-8")
    print(f"{len(versions)} 版、比べる MP3 {x.shape[1] / SR:.0f} 秒 (始まり: {', '.join(f'版 {k} {clock(t)}' for k, t in marks)})", out)


if __name__ == "__main__":
    main()
