"""作った声 (高音ハスキー・高音クリア) の見本のもとを歌う。CPU だけ、4 分の曲で 2〜5 分。声を作り直すときだけ使い、曲を作るときには動かさない。

    server/venv sing_koshirazu.py <曲> --who husky --score lead_flow --of best_flow_e --out husky_like
    server/venv judge.py <曲> husky_like --words --models large-v3-turbo small --no-like --voice lead_flow
    server/venv voice_sample.py <曲> husky_like --out diffsinger/voices/husky.wav --from soft

標準の歌声と同じ歌声合成「コシラズ」に、できあがった標準の歌の高さで歌わせ、声の細さ (ジェンダー) と張り (テンション) を変えて、別の声にする。どちらも、作者が
「違った雰囲気を楽しめます」と勧めている機能。特定の人やキャラクターの声に似せるためには使わない。
低音アルト・中音ナチュラル・中音パワフル・プロの 2 つは、ここでは作らない。曲を作る AI (flash_lead.py の STYLES) に、その声の女性として歌わせ、その歌から見本を切り出す。
この歌をそのまま主役にはしない。声を変えるほど言葉が崩れる (HARNESS.md の曲 5 で、書き起こしの誤り 6.5 % → 24 %)。見本の声だけを使い、標準の歌声と同じ工程 (声の変換 → 8 回の
歌い直し → 良い行を選ぶ) を通すと、言葉がはっきりする (2.8 %)。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path
from typing import Dict, NamedTuple, Sequence

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "vocal_add_v3"
for place in (HERE, OLD, HERE.parents[1] / "server"):
    if str(place) not in sys.path:
        sys.path.append(str(place))

FAR = 2.5                         # 標準の歌の高さが、楽譜からこれより離れていたら (半音)、合成の予測のほうを使う
GAP = 0.15                        # 標準の歌に高さの無い所 (子音) がこの秒数より短ければ、予測を使わず、いまの音の楽譜の高さに置く
JOIN, JUMP = 3, 0.5               # 1 フレームで JUMP 半音より飛ぶ所は、前後 JOIN フレームぶんを直線で結ぶ
F0_RATE = 100.0                   # render.f0.npy の、1 秒あたりの数
TRIES = 3                         # 言葉の途中で声が切れたフレーズは、この回数まで歌い直す (合成は毎回少し違い、曲 5 では同じ設定で 0〜3 か所切れた)
CLOSE = 0.01                      # 検査 (phrase_check.py) の線より、この秒数だけ厳しく見る


class Design(NamedTuple):
    name: str
    thin: float = 0.0             # 声の細さ (-1〜+1)。+1 で、響きが 5〜6 半音ぶん高くなる。1 を超えても変わらない。0 = 見本をコシラズでは作らない声
    soft: float = 0.0             # 張りの足し分。マイナスで息が増える
    floor: float = -0.8           # 張りの下限。音源の自然な範囲は -2〜3.4。これより抜くと、声が消えかけて言葉が切れる
    credit: str = "歌:コシラズ"
    terms: str = "https://coe-okiba.booth.pm/items/6428605"


DESIGNS: Dict[str, Design] = {
    "husky": Design("高音ハスキー", 1.0, -1.8, -0.8),
    "clear": Design("高音クリア", 0.6, -0.4, -0.8),
    "low": Design("低音アルト"),
    "gentle": Design("中音ナチュラル"),
    "power": Design("中音パワフル"),
    "diva": Design("プロ・艶やか"),
    "pro": Design("プロ・深み"),
}


def softened(tension: np.ndarray, soft: float, floor: float) -> np.ndarray:
    """張りを soft だけ変える。ただし floor より下げない。もとから floor より弱い所は、そのまま。"""
    return np.where(tension > floor, np.maximum(tension + soft, floor), tension).astype(np.float32)


class Follow:
    """歌い回しの設計図 (diffsinger_engine.render_phrase の style)。高さだけを、できあがった歌のものに差し替える。"""

    def __init__(self, lead: np.ndarray, notes: Sequence[dict]):
        self.lead, self.used, notes = lead, [], sorted(notes, key=lambda n: n["start"])
        self.pitches = np.array([n["pitch"] for n in notes], dtype=float)
        self.edges = np.array([(a["end"] + b["start"]) / 2 for a, b in zip(notes, notes[1:])])        # 子音は音の頭より前に出るので、前の音との中間から、次の音の高さとみる

    def pitch(self, times: np.ndarray, predicted: np.ndarray) -> np.ndarray:
        """楽譜に近ければ標準の歌の高さ。楽譜と比べるのは、合成の予測が音を外していることがあるから。"""
        want = self.pitches[np.searchsorted(self.edges, times)]
        sung = np.where(times >= 0, self.lead[np.clip((times * F0_RATE).astype(int), 0, len(self.lead) - 1)], 0.0)
        tone = np.where(sung > 0, 69 + 12 * np.log2(np.maximum(sung, 1e-6) / 440), -99.0)
        use = np.abs(tone - want) <= FAR
        self.used.append(use)
        out, on = np.where(use, tone, predicted).astype(float), np.flatnonzero(use)
        for a, b in zip(on, on[1:]):
            if 1 < b - a and times[b] - times[a] <= GAP:
                out[a + 1:b] = want[a + 1:b]                     # 前後を直線で結ぶと、0.15 秒ほどの短い音は、隣の音へ滑って外れて聞こえる (曲 5 で 19 個 → 5 個)
                use[a:b] = True
        for k in np.flatnonzero(np.abs(np.diff(out)) > JUMP) + 1:
            lo, hi = max(k - JOIN, 0), min(k + JOIN, len(out))
            out[lo:hi] = np.linspace(out[lo], out[hi - 1], hi - lo)
        return out

    def tension(self, times: np.ndarray) -> np.ndarray:
        return np.zeros(len(times), dtype=np.float32)

    def gain(self, times: np.ndarray) -> np.ndarray:
        return np.zeros(len(times))


def designed(design: Design):
    """声を作り替えた「コシラズ」。"""
    from core.config import settings
    from diffsinger_engine import DiffSingerVoice

    class Voice(DiffSingerVoice):
        def _run(self, name, feeds):
            if name == "acoustic":
                feeds = {**feeds, "gender": np.full_like(feeds["gender"], design.thin), "tension": softened(feeds["tension"], design.soft, design.floor)}
            return super()._run(name, feeds)

    voice = Voice(settings.diffsinger_voicebank_dir, settings.diffsinger_vocoder_path, stage_steps={"pitch": 10, "variance": 20})
    if voice.missing_files():
        raise SystemExit("足りないファイル: " + ", ".join(voice.missing_files()))
    return voice


def torn(voice: np.ndarray, sr: int, origin: float, notes: Sequence[dict]) -> int:
    """origin 秒から始まる声で、言葉の途中ではっきり切れた所の数。"""
    import phrase_check as pc
    loud = pc.loudness(voice, sr)
    rows = [{**n, "start": n["start"] - origin, "end": n["end"] - origin} for n in notes]
    return sum(q - p >= pc.allowed(b) + pc.LONG - CLOSE for a, b in zip(rows, rows[1:]) if pc.inside_word(a, b) for p, q in (pc.silence(loud, a, b),))


def whole(voice, score: dict, lead: np.ndarray, duration: float, say=lambda k, n, tries: None):
    """曲の長さの声 (48 kHz) と、標準の歌の高さを使えた割合。"""
    import librosa
    from resing import phrases_of
    from sing_voicevox import OUT_SR
    notes = sorted((n for sec in score["sections"] for n in sec["notes"]), key=lambda n: n["start"])
    sr, style, phrases = voice.sample_rate, Follow(lead, notes), phrases_of(score)
    song = np.zeros(int((duration + 1) * sr), dtype=np.float32)
    for k, phrase in enumerate(phrases):
        inside, best = [n for n in notes if phrase[0].start - 1e-3 <= n["start"] < phrase[-1].end], None
        for tries in range(1, TRIES + 1):
            sung, origin = voice.render_phrase(phrase, steps=20, style=style)
            found = torn(sung, sr, origin, inside)
            if best is None or found < best[0]:
                best = (found, sung, origin)
            if not found:
                break
        _, sung, origin = best
        x = int(round(origin * sr))
        sung, x = (sung[-x:], 0) if x < 0 else (sung, x)
        sung = sung[: max(len(song) - x, 0)]
        song[x:x + len(sung)] += sung
        say(k + 1, len(phrases), tries)
    return librosa.resample(song[: int(duration * sr)], orig_sr=sr, target_sr=OUT_SR).astype(np.float32), float(np.concatenate(style.used).mean())


def main() -> None:
    import soundfile as sf
    from sing_guide import reword
    from sing_voicevox import keep
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--who", choices=[k for k, d in DESIGNS.items() if d.thin], required=True)
    ap.add_argument("--score", required=True, help="楽譜の名前 (v3 の work/fs_<曲>/<名前>/score.json)")
    ap.add_argument("--of", required=True, help="高さの動きをもらう主役の歌 (work/<曲>/<名前>/render.f0.npy)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    who, t0, base = DESIGNS[a.who], time.time(), HERE / "work" / a.task
    score = json.loads((OLD / "work" / f"fs_{a.task}" / a.score / "score.json").read_text(encoding="utf-8"))
    first = json.loads((base / a.of / "job.json").read_text(encoding="utf-8"))
    level = float(np.sqrt(np.mean(sf.read(str(base / a.of / "render.wav"), dtype="float32", always_2d=True)[0] ** 2)))
    job = {"mode": "koshirazu", "voice": first.get("voice", a.score), "of": a.of, "who": a.who, "name": who.name, "credit": who.credit, "terms": who.terms, "score": a.score,
           "thin": who.thin, "soft": who.soft, "floor": who.floor}
    voice = designed(who)
    voice._load_dictionary()
    reword(score, voice)
    song, share = whole(voice, score, np.load(base / a.of / "render.f0.npy"), score["duration"], 
                        lambda k, n, tries: print(f"{k}/{n} {time.time() - t0:.0f}s" + (f" (言葉が切れたので {tries} 回歌った)" if tries > 1 else ""), flush=True))
    keep(base / a.out, song, level, {**job, "followed": round(share, 3)})
    print(f"{who.name}: 標準の歌の高さを使えた所 {share:.0%}、{time.time() - t0:.0f} 秒。クレジット「{who.credit}」")


if __name__ == "__main__":
    main()
