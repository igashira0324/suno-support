"""聴き比べページを作る (work/listen/index.html と MP3)。

    python listen_page.py

区間を選ぶと、すべての音源がその時刻から再生される (同じ箇所を切り替えて比べられる)。
数値は work/eval.json (evaluate.py) と mix_*/variants.json から読む。
"""
from __future__ import annotations

import html
import json
import shutil
import subprocess
from pathlib import Path

from v2lib import ROOT, WORK, load_run, section_sources

OUT = WORK / "listen"
RUN = ROOT / "outputs" / "vocal_overlay" / "ov_91ccaa64"

ITEMS = [
    # (key, label, source wav, note)
    (None, "元のインスト", None, "加工なし"),
    ("v4_mix1", "v4 推奨: 語の途中で伸ばさない・休まない割り当て + 和音への寄せ", WORK / "mix_v4" / "v4_mix1.wav",
     "音作りは v3 推奨と同じ (ディエッサー・リバーブ少なめ・歌 +3 dB)"),
    ("v3_mix1", "v3 (12-10 の推奨)", WORK / "mix_v3" / "v3_mix1.wav", "比較用"),
    ("lego_mix", "従来: ACE-Step lego (11-15 の実曲)", RUN / "merged_output.wav",
     "生成モデルが歌った声を分離して重ねたもの。誤り率はサビ 2 を除く"),
    ("v4_plain", "v4 の歌だけ (音作り前)", WORK / "vocal_v4.wav", "ドライの歌声"),
    ("v3_plain", "v3 の歌だけ (音作り前)", WORK / "vocal_v3_plain.wav", "比較用"),
]


def to_mp3(src: Path, dst: Path) -> None:
    if dst.exists() and dst.stat().st_mtime > src.stat().st_mtime:
        return
    ffmpeg = shutil.which("ffmpeg")
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(src), "-b:a", "256k", str(dst)], check=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    run = load_run()
    lines_ev = json.loads((WORK / "eval_lines.json").read_text(encoding="utf-8"))
    second = json.loads((WORK / "fable_check" / "asr_second.json").read_text(encoding="utf-8"))
    ev = {}
    for key in [i[0] for i in ITEMS if i[0]]:
        t = lines_ev.get(key, {}).get("cer")
        sm = lines_ev.get(key + "_small", {}).get("cer")
        if t is None and f"large-v3-turbo:{key}" in second:
            t = second[f"large-v3-turbo:{key}"]["cer_without_sec7"]
        if sm is None and f"small:{key}" in second:
            sm = second[f"small:{key}"]["cer_without_sec7" if key.startswith("lego") else "cer"]
        sec = lines_ev.get(key, {}).get("cer_sec", {})
        ev[key] = {"cer": t if t is not None else "-", "small": sm if sm is not None else "-",
                   "cer_sec": [{"section": int(a_), "cer": c} for a_, c in sec.items()]}
    sections = section_sources(run)
    rows = []
    for idx, (key, label, src, note) in enumerate(ITEMS):
        src = Path(run["instrumental_path"]) if src is None else src
        if not src.exists():
            continue
        mp3 = OUT / f"{key or 'inst'}.mp3"
        to_mp3(src, mp3)
        e = ev.get(key, {}) if key else {}
        per = " ".join(f"{p['section']}:{p['cer']:.2f}" for p in e.get("cer_sec", []))
        rows.append(f"""<tr><td><b>{html.escape(label)}</b><br><small>{html.escape(note)}</small></td>
<td><audio controls preload="none" src="{mp3.name}"></audio></td>
<td class=n>{e.get('cer', '-') if e else '-'}</td><td class=n><small>{per}</small></td>
<td class=n>{e.get('small', '-') if e else '-'}</td></tr>""")
    secbtn = " ".join(f'<button onclick="seek({s.start:.2f})">{s.index}. {html.escape(s.label)} '
                      f'({int(s.start // 60)}:{int(s.start % 60):02d})</button>' for s in sections)
    page = f"""<!doctype html><html lang=ja><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>歌付与 v4 聴き比べ</title>
<style>
body{{font-family:system-ui,'Yu Gothic UI',sans-serif;margin:16px;max-width:1100px;color:#222;background:#fafafa}}
@media (prefers-color-scheme:dark){{body{{color:#ddd;background:#1b1b1b}} table td{{border-color:#444!important}}}}
table{{border-collapse:collapse;width:100%}} td,th{{border-bottom:1px solid #ddd;padding:6px;vertical-align:middle}}
.n{{text-align:right;white-space:nowrap}} audio{{width:300px}} button{{margin:2px;padding:4px 8px}}
small{{opacity:.75}}
</style>
<h1>歌付与 v4 聴き比べ（寄生獣 NEXT TO YOU インスト）</h1>
<p>区間ボタンを押すと、すべての音源がその時刻に移動します。再生中の 1 本以外は止まります。
かな誤り率は、歌詞の 1 行ごとに切り出して書き起こし、歌詞との編集距離をかな数で割った値。低いほど良い。聞き取りモデル 2 種 (Whisper large-v3-turbo と small) で測った。v3 の small の値が大きいのは、区間 3 で「ご視聴ありがとうございました」の幻聴が出たため。</p>
<p>{secbtn}</p>
<table><tr><th>音源</th><th>再生</th><th>誤り率<br>(turbo)</th><th>区間ごと (turbo)</th><th>誤り率<br>(small)</th></tr>
{''.join(rows)}
</table>
<script>
const as=[...document.querySelectorAll('audio')];
as.forEach(a=>a.addEventListener('play',()=>as.forEach(b=>{{if(b!==a)b.pause()}})));
function seek(t){{as.forEach(a=>{{a.preload='auto';a.currentTime=t}});
 const p=as.find(a=>!a.paused)||null; if(p)p.play();}}
</script></html>"""
    (OUT / "index.html").write_text(page, encoding="utf-8")
    print(OUT / "index.html")


if __name__ == "__main__":
    main()
