"""主旋律をなぞる楽譜 (follow_lead.py の score.json) を、ACE Music v1 Flash に歌わせる。

    acemusic/.venv flash_lead.py sing ov_xxxxxxxx --score lead7 --name fl7 --styles piano --seeds 1 2 3 [--dry]     GPU
    server/venv    flash_lead.py split ov_xxxxxxxx fl7_piano_1 [fl7_piano_2 …]                                     歌だけを取り出す (GPU)
    server/venv    flash_lead.py fit   ov_xxxxxxxx fl7_piano_1 [fl7_piano_2 …]                                     元の伴奏の拍へ合わせる (split がまだなら、分離もする)

歌声合成 (DiffSinger) は音程と言葉が確かだが、歌い回しが平ら。Flash は人の歌に近い揺れ・しゃくり・強弱を自分で付けるので、
同じ楽譜を ABC で渡して歌わせ、歌だけを分離して、行ごとに元の伴奏の拍へ合わせる。
歌の無い所は詰めて歌わせる (前奏 --lead 小節、間奏 --gap 小節まで)。
出力: ../vocal_add_v3/work/fs_<ov_…>/<名前>_<style>_<seed>/{score.abc, layout.json, music.wav, vocals.wav, voice.wav, vocal.wav, mix.wav, score.json, fit.json}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "vocal_add_v3"
V3 = OLD / "work"
sys.path[:0] = [str(OLD), str(HERE)]
# flash_song.py の piano に、歌い回しの注文を足したもの
STYLES = {
    "rich": "An emotional J-pop ballad sung in Japanese by one young female singer with superb technique, close and dry in the mix: "
            "soft, breathy, nearly whispered verses, powerful soaring choruses, deep natural vibrato on long notes, scoops into notes, "
            "quick melismatic turns, falls at phrase ends, wide dynamics and audible breaths. Accompanied only by a quiet, sparse felt piano. "
            "No drums, no bass, no guitar, no strings, no backing vocals, no harmonies.",
}
STYLES["live"] = ("An emotional, dynamic J-pop piano ballad sung in Japanese by one young female singer, close and dry in the mix. She whispers and breathes the "
                  "quiet lines, then opens up to a full, soaring voice in the choruses, with deep vibrato on long notes, scoops, quick melismatic turns and falls "
                  "at phrase ends, and audible breaths. Accompanied only by a quiet, sparse felt piano. No drums, no bass, no guitar, no strings, "
                  "no backing vocals, no harmonies.")
# バックコーラスの歌い手。主役と混ざらないよう、別の声で、まっすぐ静かに歌ってもらう
for part, voice in (("alto", "a warm, mellow young female alto"), ("soprano", "a light, airy, pure-toned young female soprano")):
    STYLES[part] = (f"An intimate J-pop piano ballad sung in Japanese by {voice}, gentle, smooth and sustained like a backing singer, soft consonants, "
                    "close and dry in the mix. Accompanied only by a quiet, sparse felt piano. No drums, no bass, no guitar, no strings, "
                    "no other voices, no harmonies.")
# 低音アルト・中音ナチュラル・中音パワフル (sing_koshirazu.DESIGNS の low・gentle・power) の見本のもと。主役として歌ってもらう
for part, mood, voice in (("low", "intimate, slow", "a mature woman with a deep, dark, rich contralto voice, low-pitched and full in the chest register"),
                          ("gentle", "intimate, flowing", "a woman in her twenties with a bright yet gentle natural voice, transparent and sincere, wistful and dreamy, clean tone, not breathy"),
                          ("power", "solemn, dramatic", "a young woman with a clear, strong and noble mid-to-high voice, steady and resonant like classical crossover, "
                                                        "solemn and dramatic, clean tone, not breathy"),
                          ("pro", "mystical, flowing", "an accomplished professional female vocalist in her thirties, a rich, warm and expressive voice with a silky full tone, "
                                                       "deep emotion, superb breath control, long legato phrases and a slow natural vibrato on held notes, clean, not breathy"),
                          ("diva", "sweeping, emotional", "a seasoned professional studio singer with a luminous, velvety voice, wide dynamics, effortless high notes, "
                                                          "tender in quiet lines and soaring in the climax, controlled natural vibrato, clean tone, not breathy")):
    STYLES[part] = (f"{'An' if mood[0] in 'aeiou' else 'A'} {mood} J-pop piano ballad sung in Japanese by {voice}, smooth and sustained, clear soft consonants, "
                    "close and dry in the mix. Accompanied only by a quiet, sparse felt piano. No drums, no bass, no guitar, no strings, "
                    "no other voices, no harmonies.")
# 区間の見出しに添える歌い方 (ACE Music の説明書 docs/PROMPTING.md: 区間ごとの歌い方を伝える、いちばん直接の方法)。同じ種類の区間は、出てくる順に使う
TAGS = {"verse": ["Whispered Female Vocal, Breathy and Close, Sparse Felt Piano", "Soft Breathy Female Lead, Gentle Vibrato, Piano",
                  "Tender Female Lead, Slow Crescendo, Piano"],
        "pre": ["Female Lead Building Tension, Piano"],
        "chorus": ["Powerful Soaring Female Vocal, Wide Vibrato, Piano", "Full Belted Female Vocal, Melismatic Turns, Deep Vibrato, Piano"],
        "bridge": ["Near Whisper Rising to Full Voice, Piano"],
        "outro": ["Fading Whispered Female Vocal, Piano"]}
UP = 12                                          # Flash の楽譜は、実際に歌われる高さより 1 オクターブ上に書く


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def on_grid(score: dict, plan: dict, late: float) -> List[dict]:
    """楽譜の音を、元の曲の小節に合わせた 16 分の通し番号に戻す。"""
    from follow_lead import Grid
    grid, zero = Grid(plan), 16 * plan["sections"][0]["bar"]
    out: List[dict] = []
    for sec in score["sections"]:
        k = sec["section"] - 1                              # 一部の区間だけの楽譜 (ハモリ) もある
        for n in sec["notes"]:
            a, b = (zero + grid.index(n[x] - late) for x in ("start", "end"))
            if n["kana"] == "っ" and out:                   # 促音は、前の音の終わりを詰めるだけ (楽譜には書かない)
                continue
            out.append({"section": k, "at": a, "end": max(b, a + 1), "pitch": n["pitch"], "line": n["line"], "kana": n["kana"], "target": [n["start"], n["end"]]})
    for a, b in zip(out, out[1:]):
        a["end"] = min(a["end"], b["at"])
    return out


def headings(kinds: List[str], tags: bool) -> List[str]:
    """歌詞の区間の見出し。tags なら歌い方を添え、くり返す区間には番号を付ける。"""
    from flash_song import LABEL
    out = []
    for i, kind in enumerate(kinds):
        name, count = LABEL.get(kind, "verse").title(), kinds[: i + 1].count(kind)
        if tags:
            notes = TAGS.get(kind, TAGS["verse"])
            name = "Final Chorus" if kind == "chorus" and count > 1 and kind not in kinds[i + 1:] else f"{name} {count}" if kind == "verse" else name
            name += " - " + notes[min(count, len(notes)) - 1]
        out.append(f"[{name}]")
    return out


def write_score(task: str, name: str, late: float, gap: int, lead: int, tags: bool = False) -> dict:
    """曲を通した ABC。歌の無い小節は詰める。返す sections には、詰める前後の小節の対応を入れる。"""
    from flash_lm import key_signature, read_voice
    from flash_song import HEAD, LABEL, bars_text, moved
    plan, score = read(V3 / f"cs_{task}" / "plan.json"), read(V3 / f"fs_{task}" / name / "score.json")
    notes = on_grid(score, plan, late)
    tempo, signature = round(plan["tempo"]), key_signature(plan["key"])
    parts = {k: plan["sections"][k] for k in sorted({n["section"] for n in notes})}
    chords, keys, label = {}, {}, {}                        # 小節ごとの和音と、その小節から始まる区間
    for s in parts.values():
        for b, pair in enumerate(s["chords"]):
            chords[s["bar"] + b] = [moved(c, s["transpose"]) for c in pair]
            keys[s["bar"] + b] = s["transpose"]
        label[s["bar"]] = LABEL.get(s["kind"], "verse")
    first, last = min(notes[0]["at"] // 16, min(chords)), max(notes[-1]["end"] - 1, 0) // 16
    sung = {u // 16 for n in notes for u in range(n["at"], n["end"])} | set(chords)
    bars, empty = [], 0                                     # 楽譜に残す、元の小節の番号
    for b in range(first - lead, last + 2):
        empty = 0 if b in sung else empty + 1
        if empty <= (lead if b < first else gap):
            bars.append(b)
    place = {b: k for k, b in enumerate(bars)}
    fill = lambda b: chords.get(b) or chords[min(chords, key=lambda x: abs(x - b))]          # noqa: E731
    body = ""
    pitches = [(place[n["at"] // 16] * 16 + n["at"] % 16, n["end"] - n["at"], n["pitch"] + UP) for n in notes]
    plain, flat = (bars_text(pitches, [fill(b) for b in bars], plan["key"], f, signature) for f in (False, True))
    texts = [flat[k] if keys.get(b, keys[max([x for x in keys if x <= b], default=min(keys))]) else plain[k] for k, b in enumerate(bars)]      # 上げた区間は、変記号で書く
    cuts = sorted({0, len(bars)} | {place[b] for b in label if b in place})
    for a, z in zip(cuts, cuts[1:]):
        name_ = label.get(bars[a], "intro")
        body += f"% {name_}\n"
        for k in range(a, z, 4):
            part = texts[k:min(k + 4, z)]
            body += "V: Vocal\n" + "|".join(part) + "|\nV: Ins\nZ" + (str(len(part)) if len(part) > 1 else "") + "|\n"
    text = HEAD % (tempo, plan["key"]) + body
    back = read_voice(text, "Vocal", plan["key"])
    if back != pitches:
        raise SystemExit(f"楽譜の書き出しが合いません: {[x for x in zip(back, pitches) if x[0] != x[1]][:3]}")
    lines = score.get("lyrics") or [[ln["text"] for ln in s["lines"]] for s in plan["sections"]]
    lyrics = "\n\n".join(h + "\n" + "\n".join(lines[k]) for h, k in zip(headings([s["kind"] for s in parts.values()], tags), parts))
    return {"task": task, "from": name, "late": late, "tempo": tempo, "key": plan["key"], "key_name": plan["key_name"], "bars": len(bars), "seconds": len(bars) * 240.0 / tempo,
            "score": text, "lyrics": lyrics, "shown": bars, "notes": [{**n, "score": p[0]} for n, p in zip(notes, pitches)]}


def quick_pitch(vocals: Path) -> None:
    """歌の高さを RMVPE で測り、flash_fit.py が読む形で置く (元の pyin は 1 本 1 分以上かかる)。"""
    import librosa
    import numpy as np
    from f0_track import track
    from flash_fit import HOP, SR
    cache = vocals.with_suffix(".f0.npz")
    if cache.exists() and cache.stat().st_mtime > vocals.stat().st_mtime:
        return
    hz, rate = track(vocals)
    y, _ = librosa.load(str(vocals), sr=SR, mono=True)
    level = 20 * np.log10(librosa.feature.rms(y=y, frame_length=1024, hop_length=HOP)[0] + 1e-9)
    at = np.clip(np.round(np.arange(len(level)) * HOP / SR * rate).astype(int), 0, len(hz) - 1)
    midi = np.where(hz[at] > 0, 69 + 12 * np.log2(np.maximum(hz[at], 1) / 440), np.nan)
    midi[level < np.percentile(level, 95) - 32] = np.nan
    np.savez(cache, midi=midi, level=level)


def fit(task: str, name: str, level: float) -> dict:
    """歌を分離し、行ごとに元の伴奏の拍へ合わせる (flash_fit.py と同じやり方)。"""
    from flash_fit import fit_notes, take_voice
    folder = V3 / f"fs_{task}" / name
    quick_pitch(take_voice(folder))
    lay, plan = read(folder / "layout.json"), read(V3 / f"cs_{task}" / "plan.json")
    (folder / "score.json").write_text((V3 / f"fs_{task}" / lay["from"] / "score.json").read_text(encoding="utf-8"), encoding="utf-8")
    unit = 60.0 / lay["tempo"] / 4
    notes = [{"section": n["section"], "score": (n["score"] * unit, (n["score"] + n["end"] - n["at"]) * unit), "pitch": n["pitch"], "target": tuple(n["target"])} for n in lay["notes"]]
    return fit_notes(folder, plan, lay, notes, level)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["sing", "split", "fit"])
    ap.add_argument("task")
    ap.add_argument("names", nargs="*")
    ap.add_argument("--score", nargs="+", help="楽譜の名前。いくつか並べると、モデルを読み込んだまま続けて歌わせる (--name と --styles も同じ数だけ並べる)")
    ap.add_argument("--name", nargs="+", default=["fl"])
    ap.add_argument("--late", type=float, help="follow_lead.py に渡したのと同じ値。省くと song.json の値")
    ap.add_argument("--styles", nargs="+", default=["piano"])
    ap.add_argument("--seeds", nargs="+", type=int, default=[1])
    ap.add_argument("--gap", type=int, default=2)
    ap.add_argument("--lead", type=int, default=2)
    ap.add_argument("--level", type=float, default=3.0)
    ap.add_argument("--tags", action="store_true", help="区間の見出しに、歌い方 (ささやき・力強く・ビブラートなど) を添える")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if a.what == "sing":
        import flash_song
        many = len(a.score) > 1
        if many and not len(a.score) == len(a.name) == len(a.styles):
            ap.error("--score・--name・--styles は同じ数だけ並べてください")
        flash_song.STYLES.update(STYLES)
        a.late = read(HERE / "work" / a.task / "_lead" / "song.json")["late"] if a.late is None else a.late
        plans = [(n + "_", write_score(a.task, s, a.late, a.gap, a.lead, a.tags)) for s, n in zip(a.score, a.name)]
        flash_song.layout = lambda *_: plans[0][1]
        jobs = list(zip(plans, a.styles)) if many else [(plans[0], s) for s in a.styles]
        flash_song.generate(argparse.Namespace(task=a.task, styles=a.styles, seeds=a.seeds, sections=[], each=False, gap=a.gap, lead=a.lead, name=plans[0][0], dry=a.dry, jobs=jobs))
    if a.what == "split":
        from flash_fit import take_voice
        from separation import keep_loaded
        with keep_loaded():                                     # モデルの読み込みは 1 回で済ませる
            for name in a.names:
                take_voice(V3 / f"fs_{a.task}" / name)
    elif a.what == "fit":
        for name in a.names:
            fit(a.task, name, a.level)


if __name__ == "__main__":
    main()
