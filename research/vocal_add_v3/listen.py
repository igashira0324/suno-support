"""聴き比べページを作る (outputs/listen_flash/index.html と MP3)。版を切り替えても、同じ位置から続けて聴ける。

    server/venv listen.py ov_xxxxxxxx [ov_yyyyyyyy …]     → http://localhost:8100/outputs/listen_flash/index.html

同じ曲で歌付与をやり直したときは ov_xxxxxxxx:ov_新しい方 と書く。C と D がやり直した方、F が前の方になる。
どの版も同じ聞こえの大きさ (-15 LUFS) にそろえる。大きい方が良く聞こえてしまうのを避けるため。
"""
from __future__ import annotations

import html
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "outputs" / "listen_flash"
LOUDNESS = -15.0
# (印, 名前, 説明, ファイル, 数字のあるフォルダ)
VERSIONS = [
    ("A", "新しい方式: ACE Music Flash が歌う", "伴奏の和音の上に作った旋律を、楽譜どおりに歌わせて重ねたもの", "fs/pick/mix.wav", "fs/pick"),
    ("B", "同じ旋律を DiffSinger（コシラズ）が歌う", "旋律は A と同じ。声は歌声合成", "fs/ds_compose/mix.wav", "fs/ds_compose"),
    ("G", "B の声を A の声質に変えたもの", "歌い方と言葉は B のまま。声だけを Seed-VC で変換", "fs/vc_compose/mix.wav", "fs/vc_compose"),
    ("C", "今のアプリの「歌い直し」", "旋律は D のテイクから。声は歌声合成", "new/resing/mix.wav", "fs/ds_resing"),
    ("D", "今のアプリの歌付与", "ACE-Step が歌ったテイクをつないだもの", "new/merged_output.wav", "fs/lego"),
    ("F", "前の歌付与", "曲の構成を読まずに置き、歌も小さかった頃のもの", "run/merged_output.wav", None),
    ("E", "元の伴奏だけ", "加工なし", None, None),
]


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def clock(seconds: float) -> str:
    return f"{int(seconds // 60)}:{int(seconds % 60):02d}"


def export(source: Path, target: Path) -> None:
    """大きさをそろえた MP3 にする。全体を一律に上げ下げするだけ。"""
    if target.exists() and target.stat().st_mtime > source.stat().st_mtime:
        return
    import librosa
    import numpy as np
    import pyloudnorm
    import soundfile as sf
    y, sr = librosa.load(str(source), sr=None, mono=False)
    y = np.atleast_2d(y)[:2]
    gain = 10 ** ((LOUDNESS - pyloudnorm.Meter(sr).integrated_loudness(y.T)) / 20)
    gain = min(gain, 0.98 / float(np.abs(y).max()))
    part = target.with_suffix(".wav")
    sf.write(str(part), (y * gain).T, sr, subtype="PCM_24")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(part), "-b:a", "224k", str(target)], check=True)
    part.unlink()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    songs = []
    for number, given in enumerate(sys.argv[1:], 1):
        task, _, again = given.partition(":")
        run, fs = ROOT / "outputs/vocal_overlay" / task, HERE / "work" / f"fs_{task}"
        homes = {"fs": fs, "run": run, "new": run.with_name(again or task)}
        plan = read(HERE / "work" / f"cs_{task}" / "plan.json")
        where = lambda p: homes[p.split("/", 1)[0]] / p.split("/", 1)[1]  # noqa: E731
        rows, players = [], []
        for mark, name, note, file, numbers in VERSIONS:
            source = where(file) if file else Path(plan["instrumental"])
            if not source.exists() or (mark == "F" and not again):
                continue
            target = OUT / f"song{number}_{mark}.mp3"
            export(source, target)
            words = read(where(numbers) / "words.json") if numbers else {}
            rate = " / ".join(f"{words[m]['cer'] * 100:.1f}%" for m in ("large-v3-turbo", "small") if m in words) or "–"
            players.append(f'<audio id="s{number}{mark}" preload="metadata" src="{target.name}"></audio>')
            rows.append(f'<tr><td><button class="v" data-song="{number}" data-id="s{number}{mark}">{mark}</button></td>'
                        f'<td><b>{html.escape(name)}</b><br><small>{html.escape(note)}</small></td><td class="n">{rate}</td></tr>')
        jumps = " ".join(f'<button class="j" data-song="{number}" data-at="{max(0, s["start"] - 2):.1f}">{html.escape(s["label"])} {clock(s["start"])}</button>'
                         for s in plan["sections"])
        songs.append(f'<section id="song{number}"><h2>{number} 曲目 <small>{clock(plan["duration"])}・{plan["tempo"]:.0f} BPM・{plan["key_name"]}</small></h2>'
                     f'<div class="bar"><button class="p" data-song="{number}">再生</button><input type="range" min="0" max="{plan["duration"]:.0f}" step="0.1" value="0" '
                     f'data-song="{number}" aria-label="再生位置"><output>0:00</output></div><p>{jumps}</p>'
                     f'<table><tr><th>版</th><th></th><th>歌詞のかなの誤り率<br><small>聞き取り 2 種（turbo / small）</small></th></tr>{"".join(rows)}</table>{"".join(players)}</section>')
        print(task, len(rows), "版")
    (OUT / "index.html").write_text(PAGE.replace("@SONGS@", "\n".join(songs)), encoding="utf-8")
    print(OUT / "index.html")


PAGE = """<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>歌付与の聴き比べ</title><style>
:root{color-scheme:light dark;--line:#8884;--on:#2563eb}
body{font-family:system-ui,'Yu Gothic UI',sans-serif;max-width:860px;margin:20px auto;padding:0 16px;line-height:1.6}
section{border-top:1px solid var(--line);padding:12px 0 24px} h2 small,td small,th small{font-weight:400;opacity:.75}
table{border-collapse:collapse;width:100%} td,th{border-bottom:1px solid var(--line);padding:8px 6px;text-align:left} .n{white-space:nowrap}
button{font:inherit;padding:6px 12px;margin:2px;border:1px solid var(--line);border-radius:8px;background:transparent;cursor:pointer}
.v{min-width:44px;font-weight:700}.on{background:var(--on);color:#fff;border-color:var(--on)}.bar{display:flex;gap:10px;align-items:center}
.bar input{flex:1}output{min-width:4em;text-align:right}</style>
<h1>歌付与の聴き比べ</h1>
<p>版のボタンを押すと、同じ位置のまま切り替わります。大きさはすべてそろえてあります。<br>
誤り率は、歌だけを機械に聞き取らせて歌詞と比べたもので、0% に近いほど歌詞どおりです。A はテイクを選ぶのに turbo を使ったので、比べるときは small の数字を見てください。</p>
@SONGS@
<script>
const now = {}, songs = [...document.querySelectorAll('section')].map((s, i) => String(i + 1));
const el = n => document.getElementById('song' + n), clock = t => Math.floor(t / 60) + ':' + String(Math.floor(t % 60)).padStart(2, '0');
function show(n) { const a = now[n], s = el(n);
  s.querySelectorAll('.v').forEach(b => b.classList.toggle('on', b.dataset.id === a.id));
  s.querySelector('.p').textContent = a.paused ? '再生' : '止める';
  s.querySelector('input').value = a.currentTime; s.querySelector('output').textContent = clock(a.currentTime); }
function choose(n, id) { const old = now[n], next = document.getElementById(id); if (old === next) return;
  const going = old && !old.paused, at = old ? old.currentTime : 0; old?.pause(); now[n] = next; next.currentTime = at; if (going) next.play(); show(n); }
for (const n of songs) { now[n] = el(n).querySelector('audio');
  el(n).querySelectorAll('audio').forEach(a => ['timeupdate', 'play', 'pause'].forEach(e => a.addEventListener(e, () => now[n] === a && show(n)))); show(n); }
document.addEventListener('click', e => { const b = e.target.closest('button'), n = b?.dataset.song; if (!b) return;
  if (b.matches('.v')) { choose(n, b.dataset.id); if (now[n].paused) play(n); }
  if (b.matches('.p')) now[n].paused ? play(n) : now[n].pause();
  if (b.matches('.j')) { now[n].currentTime = +b.dataset.at; play(n); } });
function play(n) { songs.forEach(m => m !== n && now[m].pause()); now[n].play(); }
document.addEventListener('input', e => { if (e.target.type === 'range') now[e.target.dataset.song].currentTime = +e.target.value; });
</script></html>"""

if __name__ == "__main__":
    main()
