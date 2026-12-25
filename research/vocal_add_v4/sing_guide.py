"""できている楽譜 (score.json) を、別の DiffSinger 音源に歌わせる。CPU だけ。

    server/venv sing_guide.py ov_xxxxxxxx --name chiaki [--bank <音源のフォルダ>] [--score ds_compose] [--phrases 3]

--bank を省くと、アプリの設定にある音源 (コシラズ) が歌う。

出力: v3 の work/fs_<ov_…>/<名前>/{score.json, voice.wav, vocal.wav, mix.wav} (voice_swap.py や rerender.py がそのまま使える形)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = ROOT / "research" / "vocal_add_v3" / "work"
sys.path[:0] = [str(HERE), str(ROOT / "server")]


def reword(score: dict, voice) -> int:
    """楽譜の音素を、この音源の音素に書き直す。伸ばし (ー) は前の音の最後の音素。書き直した数を返す。"""
    count, last = 0, None
    for sec in score["sections"]:
        for n in sec["notes"]:
            phones = [last] if n["kana"] == "ー" and last else voice.phonemes_for({"を": "お"}.get(n["kana"], n["kana"]))
            if not phones:
                raise SystemExit(f"この音源では歌えない文字があります: {n['kana']}")
            count += list(phones) != n["phonemes"]
            n["phonemes"], last = list(phones), phones[-1]
    return count


def unchanged(score: dict, before: dict) -> list:
    """前の版と楽譜が同じ区間の番号。"""
    key = lambda sec: [(n["start"], n["end"], n["pitch"], n["phonemes"]) for n in sec["notes"]]  # noqa: E731
    return [i for i, (a, b) in enumerate(zip(score["sections"], before["sections"])) if key(a) == key(b)]


def carry_over(vocal, old, rate: int, score: dict, kept: list) -> None:
    """kept の区間に、前の版の声を足し込む。隣の区間との間は、休みのまん中で切る。"""
    import numpy as np
    spans = [(sec["notes"][0]["start"], sec["notes"][-1]["end"]) for sec in score["sections"]]
    for i in kept:
        a, b = spans[i]
        lo = max(a - 0.28, (spans[i - 1][1] + a) / 2) if i else max(0.0, a - 0.28)
        hi = min(b + 0.30, (b + spans[i + 1][0]) / 2) if i + 1 < len(spans) else b + 0.30
        x, y = int(lo * rate), min(int(hi * rate), len(old), len(vocal))
        fade = int(0.01 * rate)
        shape = np.minimum(1.0, np.minimum(np.arange(y - x) + 1, np.arange(y - x)[::-1] + 1) / fade).astype(np.float32)
        vocal[x:y] += old[x:y] * shape


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--bank", type=Path)
    ap.add_argument("--vocoder", type=Path)
    ap.add_argument("--name", required=True)
    ap.add_argument("--score", default="ds_compose")
    ap.add_argument("--expr", type=float, default=0.8)
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--pitch-steps", type=int, default=10)
    ap.add_argument("--variance-steps", type=int, default=40)
    ap.add_argument("--phrases", type=int, help="先頭からこの数だけ (試し)")
    ap.add_argument("--level", type=float, default=3.0)
    ap.add_argument("--style", type=float, default=0.0, help="歌い回し (singing_style.py) をどれだけ加えるか。0 = 加えない、1 = 設計どおり")
    ap.add_argument("--often", type=float, default=1.0, help="しゃくりなどを入れる頻度 (1 = 標準)")
    ap.add_argument("--use", nargs="+", help="使う飾りだけに絞る (vibrato scoop turn fall over dip)。強弱はいつも加わる")
    ap.add_argument("--whisper", nargs="*", type=int, default=[], help="ささやくように歌う行 (100 = 区間 1 の 1 行目)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--lines", nargs="*", type=int, help="この行だけ歌う (試し)")
    ap.add_argument("--keep", help="前に歌わせた版の名前。楽譜が同じ区間は、その声をそのまま使う (時間の節約)")
    a = ap.parse_args()
    import soundfile as sf
    import resing
    from core.config import settings
    from diffsinger_engine import DiffSingerVoice
    if not a.bank:
        a.bank, a.vocoder = settings.diffsinger_voicebank_dir, a.vocoder or settings.diffsinger_vocoder_path
    voice = DiffSingerVoice(a.bank, a.vocoder, stage_steps={"pitch": a.pitch_steps, "variance": a.variance_steps})
    if voice.missing_files():
        raise SystemExit("足りないファイル: " + ", ".join(voice.missing_files()))
    voice._load_dictionary()
    score = json.loads((V3 / f"fs_{a.task}" / a.score / "score.json").read_text(encoding="utf-8"))
    print("書き直した音素:", reword(score, voice), flush=True)
    kept = []
    if a.keep:
        kept = unchanged(score, json.loads((V3 / f"fs_{a.task}" / a.keep / "score.json").read_text(encoding="utf-8")))
        print("前の声を使う区間:", ", ".join(score["sections"][i]["label"] for i in kept), flush=True)
    phrases, t0 = resing.phrases_of({"sections": [sec for i, sec in enumerate(score["sections"]) if i not in kept]}), time.time()
    if a.phrases:
        phrases = phrases[: a.phrases]
    if a.lines:
        spans = [(min(n["start"] for n in ns), max(n["end"] for n in ns)) for ns in ([n for sec in score["sections"] for n in sec["notes"] if n["line"] == k] for k in a.lines)]
        phrases = [p for p in phrases if any(p[0].start < e and p[-1].end > s for s, e in spans)]
    plan, style = json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8")), None
    if a.style:
        from singing_style import KINDS, Style
        style = Style(score, [s["kind"] for s in plan["sections"]], [plan["family"] + s["transpose"] for s in plan["sections"]], amount=a.style, often=a.often, use=a.use or KINDS, seed=a.seed, whisper=a.whisper,
                      beat=60 / plan["tempo"], starts=[s["times"][0] for s in plan["sections"]])
        print("歌い回し:", style.summary(), flush=True)
    vocal = voice.render_song(phrases, score["duration"], steps=a.steps, expressiveness=a.expr, style=style,
                              on_phrase=lambda i, n: print(f"{i + 1}/{n} {time.time() - t0:.0f}s", flush=True) if i % 5 == 0 else None)
    if kept:
        carry_over(vocal, sf.read(str(V3 / f"fs_{a.task}" / a.keep / "voice.wav"), dtype="float32")[0], voice.sample_rate, score, kept)
    out = V3 / f"fs_{a.task}" / a.name
    out.mkdir(parents=True, exist_ok=True)
    (out / "score.json").write_text(json.dumps(score, ensure_ascii=False, indent=1), encoding="utf-8")
    sf.write(str(out / "voice.wav"), vocal, voice.sample_rate, subtype="PCM_24")
    if style:
        (out / "style.json").write_text(json.dumps({"amount": a.style, "often": a.often, "use": a.use, "seed": a.seed, "whisper": a.whisper, "marks": style.marks}, ensure_ascii=False, indent=1), encoding="utf-8")
    if not a.phrases and not a.lines:
        mixed = resing.mix_over(vocal, voice.sample_rate, plan["instrumental"], a.level)
        for kind in ("vocal", "mix"):
            sf.write(str(out / f"{kind}.wav"), mixed[kind].T, resing.MIX_SR, subtype="PCM_24")
        print({k: v for k, v in mixed.items() if k not in ("mix", "vocal")})
    print(f"{len(phrases)} フレーズ {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
