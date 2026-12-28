"""言葉を間違えて歌われたコーラスの行だけを、歌声合成で歌い直す。CPU だけ。間違いが無ければ、すぐ終わる。

    server/venv choir_fill.py <曲> --rule flow

曲を作る AI (ACE Music) は、コーラスの楽譜と歌詞を渡しても、同じ旋律の区間が続くと前の区間の歌詞をもう一度歌ったり、途中から言葉が崩れたりする。高さは合っているので、
主役と違う言葉が小さく重なり、「音程は合っているのに、ずれて聞こえる」。3 本歌わせても、2 本が同じ所で同じ間違いをすることがある (曲 16)。
正しく歌えたテイクが 2 本 (左右で 1 本ずつ使う) に足りない行を、足りない本数だけコシラズに歌わせ、4 本目・5 本目のテイクとして flash_pick.py に渡す。声の違いは、あとの voice_swap.py でそろう。
出力: ../vocal_add_v3/work/fs_<曲>/<rule>_<part>_fill{1,2}/{score.json (歌った行だけ), voice.wav, vocal.wav, fit.json}。歌う行が無ければ、score.json の区間が空
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Sequence, Set

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "vocal_add_v3"
sys.path[:0] = [str(HERE), str(OLD), str(HERE.parents[1] / "server")]
V3 = OLD / "work"
RATE = 48000                                     # ほかのテイク (flash_lead.py fit) の voice.wav と同じ


def lacking(wrong: Sequence[Set[int]], lines: Sequence[int], need: int = 2) -> List[List[int]]:
    """wrong = テイクごとの、言葉を間違えた行。[1 本目に歌い直す行, 2 本目に歌い直す行]。正しいテイクが 1 本ある行は 1 本目だけ、1 本も無い行は両方。"""
    right = {k: sum(k not in w for w in wrong) for k in lines}
    return [[k for k in lines if right[k] < need - n] for n in range(need)]


def only(score: dict, lines: Sequence[int]) -> dict:
    """その行の音だけの楽譜。"""
    kept = [{**sec, "notes": [n for n in sec["notes"] if n["line"] in set(lines)]} for sec in score["sections"]]
    return {**score, "sections": [sec for sec in kept if sec["notes"]]}


def singer():
    """歌声合成 (コシラズ)。読み込みに数秒かかるので、歌う行があるときだけ呼ぶ。"""
    from core.config import settings
    from diffsinger_engine import DiffSingerVoice
    voice = DiffSingerVoice(settings.diffsinger_voicebank_dir, settings.diffsinger_vocoder_path, stage_steps={"pitch": 20, "variance": 20})
    voice._load_dictionary()
    return voice


def render(score: dict, lines: Sequence[int], voice):
    """lines を歌った声 (曲の長さ、RATE)。前後の行につながる息づかいで歌えるように、その行を含むフレーズを丸ごと歌う。使うのは、その行だけ。"""
    import resing
    from scipy.signal import resample_poly
    spans = [(min(n["start"] for n in ns), max(n["end"] for n in ns)) for ns in ([n for sec in score["sections"] for n in sec["notes"] if n["line"] == k] for k in lines)]
    phrases = [p for p in resing.phrases_of(score) if any(p[0].start < b and p[-1].end > a for a, b in spans)]
    return resample_poly(voice.render_song(phrases, score["duration"], steps=20, expressiveness=0.8), RATE // 300, voice.sample_rate // 300).astype("float32")


def sing(task: str, name: str, score: dict, lines: Sequence[int], voice) -> None:
    """lines を歌い、ほかのテイクと同じ形で置く。"""
    import soundfile as sf
    import resing
    from f0_track import track
    from tune import off_by
    into, mine, y = V3 / f"fs_{task}" / name, only(score, lines), render(score, lines, voice)
    sf.write(str(into / "voice.wav"), y, RATE, subtype="PCM_24")
    mixed = resing.mix_over(y, RATE, json.loads((V3 / f"cs_{task}" / "plan.json").read_text(encoding="utf-8"))["instrumental"], 3.0)
    sf.write(str(into / "vocal.wav"), mixed["vocal"].T, resing.MIX_SR, subtype="PCM_24")
    each = [[n["line"] // 100, n["start"], round(d, 2), round((a - n["start"]) * 1000)] for n, a, _, d in off_by(mine, *track(into / "voice.wav"))]
    (into / "fit.json").write_text(json.dumps({"name": name, "synth": True, "notes": len(each), "each": each}, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    from flash_words import wrong_lines
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--rule", required=True)
    a = ap.parse_args()
    read, voice = lambda p: json.loads(p.read_text(encoding="utf-8")), None
    for part, guide in (("alto", "low"), ("soprano", "high")):
        base = V3 / f"fs_{a.task}"
        score = read(base / f"{guide}_{a.rule}" / "score.json")
        takes = [wrong_lines(read(base / f"{a.rule}_{part}_{s}" / "words.json")) for s in (1, 2, 3)]
        for k, lines in enumerate(lacking(takes, sorted({n["line"] for sec in score["sections"] for n in sec["notes"]})), 1):
            into = base / f"{a.rule}_{part}_fill{k}"
            into.mkdir(exist_ok=True)
            for old in ("voice.wav", "vocal.wav", "voice.f0.npy", "vocal.f0.npy", "fit.json", "words.json"):
                (into / old).unlink(missing_ok=True)
            if lines:
                if voice is None:
                    from sing_guide import reword
                    voice = singer()
                reword(score, voice)
                sing(a.task, into.name, score, lines, voice)
            (into / "score.json").write_text(json.dumps(only(score, lines), ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{part} {k} 本目: " + (f"{len(lines)} 行を歌い直した ({', '.join(map(str, lines))})" if lines else "歌い直す行は無い"), flush=True)


if __name__ == "__main__":
    main()
