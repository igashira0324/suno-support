"""できている楽譜を、VOICEVOX のキャラクター (ずんだもん・四国めたん など) に歌わせる。CPU だけ。

    server/venv sing_voicevox.py <曲> --who zundamon --score lead_flow --of best_flow_e --out zundamon_flow_e [--doubles]

楽譜 (言葉と長さ) は歌付与のものを、声の高さの動きは、もう出来ている主役の歌 (--of) のものを使う。変わるのは声だけで、旋律・区切り・行の終わりの長さは変わらない。
  1. 楽譜を VOICEVOX に渡して、子音の長さと音量の下書きをもらう (歌の先生役は波音リツ)
  2. 高さを、主役の歌から読んだものに差し替える。主役が黙っている所・楽譜から離れすぎた所は、先生役のものを使う
  3. キャラクターの声で音にする
利用の条件: できた歌には「VOICEVOX:ずんだもん」のようにクレジットを書く (CHARACTERS の credit)。商用・非商用とも可。規約の URL は CHARACTERS にある。
--doubles を付けると、サビで重ねる 2 本も歌う。高さの動きは、主役が使っていないテイクのものを使うので、同じ声がぴったり重なって濁ることがない。
出力: work/<曲>/<out>/{render.wav, job.json}、重ねる声は <out>_d1・<out>_d2
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OLD = HERE.parent / "vocal_add_v3"
ENGINE = Path(os.environ.get("VOICEVOX_ENGINE", r"E:\AItool\VOICEVOX\windows-cpu\run.exe"))
PORT = 50031                      # 手で開いた VOICEVOX (50021) とぶつからない番号
RATE = 93.75                      # VOICEVOX の 1 秒あたりのフレームの数 (24 kHz ÷ 256)
SR, OUT_SR = 24000, 48000
TEACHER = 6000                    # 楽譜から子音の長さ・音量を決める先生役 (波音リツ)。ほかの声は、高さと音量を渡されて歌う
REST = 0.35                       # これより長い休みで区切って、別々に歌わせる
EDGE = 0.25                       # 区切りの前後に付ける休み
FAR = 2.5                         # 主役の高さが楽譜からこれより離れていたら (半音)、先生役の高さを使う
VOWELS = {"a": "あ", "i": "い", "u": "う", "e": "え", "o": "お", "N": "ん"}


class Character(NamedTuple):
    name: str
    style: int                    # VOICEVOX の「歌える声」の番号
    credit: str
    terms: str


ZUNKO = "https://zunko.jp/con_ongen_kiyaku.html"
CHARACTERS: Dict[str, Character] = {
    "zundamon": Character("ずんだもん", 3003, "VOICEVOX:ずんだもん", ZUNKO),
    "metan": Character("四国めたん", 3002, "VOICEVOX:四国めたん", ZUNKO),
    "sora": Character("九州そら", 3016, "VOICEVOX:九州そら", ZUNKO),
    "ritsu": Character("波音リツ", 3009, "VOICEVOX:波音リツ", "http://canon-voice.com/kiyaku.html"),
    "tsumugi": Character("春日部つむぎ", 3008, "VOICEVOX:春日部つむぎ", "https://tsumugi-official.studio.site/rule"),
    "hau": Character("雨晴はう", 3010, "VOICEVOX:雨晴はう", "https://amehau.com/?page_id=225"),
    "himari": Character("冥鳴ひまり", 3014, "VOICEVOX:冥鳴ひまり", "https://meimeihimari.wixsite.com/himari/terms-of-use"),
    "nana": Character("春歌ナナ", 3054, "VOICEVOX:春歌ナナ", "https://nanahira.jp/haruka_nana/guideline.html"),
}


# ── VOICEVOX を動かす ────────────────────────────────────────────────────

def ask(path: str, body=None, timeout: float = 120) -> bytes:
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data, headers={"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(request, timeout=timeout).read()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"VOICEVOX が受け付けませんでした ({path}): {error.read().decode('utf-8', 'replace')[:400]}")


def awake() -> bool:
    try:
        return bool(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/version", timeout=2).read())
    except OSError:
        return False


class Engine:
    """動いていなければ起動し、自分で起動したときだけ、終わりに止める。"""

    def __init__(self, threads: int = 3):
        self.threads, self.process = threads, None

    def __enter__(self) -> "Engine":
        if awake():
            return self
        if not ENGINE.is_file():
            raise SystemExit(f"VOICEVOX ENGINE が見つかりません: {ENGINE}。別の場所にあるときは、環境変数 VOICEVOX_ENGINE で run.exe を指してください")
        self.process = subprocess.Popen([str(ENGINE), "--host", "127.0.0.1", "--port", str(PORT), "--cpu_num_threads", str(self.threads), "--output_log_utf8"], cwd=ENGINE.parent,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for _ in range(120):
            if awake():
                return self
            if self.process.poll() is not None:
                raise SystemExit("VOICEVOX ENGINE が、起動してすぐに止まりました")
            time.sleep(1)
        self.__exit__()
        raise SystemExit("VOICEVOX ENGINE が 2 分たっても返事をしません")

    def __exit__(self, *_) -> None:
        if self.process and self.process.poll() is None:              # run.exe は、中でもう 1 つ動かす。両方を止める
            subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ── 楽譜を渡す形にする ───────────────────────────────────────────────────

def spoken(notes: Sequence[dict]) -> List[str]:
    """1 音ごとの文字。伸ばし (ー) と、同じ文字を高さだけ変えて続ける音は、母音で歌い直す。"""
    out, last = [], "a"
    for k, n in enumerate(notes):
        held = n["kana"] == "ー" or (k > 0 and n["mora"] == notes[k - 1]["mora"] and n["line"] == notes[k - 1]["line"])
        out.append(VOWELS.get(last, "あ") if held else {"を": "お", "ヲ": "お"}.get(n["kana"], n["kana"]))
        if not held and n["phonemes"]:
            last = n["phonemes"][-1]
    return out


def phrases(notes: Sequence[dict], rest: float = REST) -> List[List[dict]]:
    found: List[List[dict]] = []
    for n in notes:
        if found and n["start"] - found[-1][-1]["end"] <= rest:
            found[-1].append(n)
        else:
            found.append([n])
    return found


def written(notes: Sequence[dict]) -> Tuple[float, List[dict], List[Tuple[int, int, int]]]:
    """(始まりの秒, VOICEVOX の楽譜, 音ごとの (始め, 終わり, 高さ) フレーム)。端数がたまらないように、いつも始まりから数える。"""
    origin = notes[0]["start"] - EDGE
    at = lambda t: int(round((t - origin) * RATE))  # noqa: E731
    rows, spans, now = [], [], 0
    for n, kana in zip(notes, spoken(notes)):
        a, b = max(at(n["start"]), now), at(n["end"])
        b = max(b, a + 2)
        if a > now:
            rows.append({"key": None, "frame_length": a - now, "lyric": ""})
        rows.append({"key": int(n["pitch"]), "frame_length": b - a, "lyric": kana})
        spans.append((a, b, int(n["pitch"])))
        now = b
    rows.append({"key": None, "frame_length": int(round(EDGE * RATE)), "lyric": ""})
    return origin, rows, spans


def follow(teacher: np.ndarray, lead: np.ndarray, rate: float, origin: float, spans: Sequence[Tuple[int, int, int]]) -> Tuple[np.ndarray, float]:
    """先生役の高さを、主役の歌の高さに差し替える。返すのは (高さ, 差し替えた割合)。声の無いフレーム (0) は、無いまま。"""
    want = np.zeros(len(teacher))
    for k, (a, b, pitch) in enumerate(spans):                          # 子音は、音の頭より前に出る。前の音との中間までを、この音の高さとみる
        want[(spans[k - 1][1] if k else 0):b] = pitch
        want[a:b] = pitch
    want[spans[-1][1]:] = spans[-1][2]
    when = origin + (np.arange(len(teacher)) + 0.5) / RATE
    at = np.clip((when * rate).astype(int), 0, len(lead) - 1)
    sung = np.where(when >= 0, lead[at], 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        tone = np.where(sung > 0, 69 + 12 * np.log2(np.maximum(sung, 1e-6) / 440), -99)
    voiced = teacher > 0
    use = voiced & (np.abs(tone - want) <= FAR)
    out = np.where(use, sung, teacher)
    if use.any():                                                      # つなぎ目で高さが飛ばないように、3 フレームでならす
        logs = np.log(np.maximum(out, 1e-6))
        for k in np.flatnonzero(np.diff(use.astype(int)) != 0) + 1:
            lo, hi = max(k - 2, 0), min(k + 2, len(out))
            if voiced[lo:hi].all():
                logs[lo:hi] = np.linspace(logs[lo], logs[hi - 1], hi - lo)
        out = np.where(voiced, np.exp(logs), 0.0)
    return out, float(use.sum() / max(voiced.sum(), 1))


def sing(notes: Sequence[dict], who: Character, lead: Optional[np.ndarray] = None, rate: float = 100.0) -> Tuple[float, np.ndarray, float]:
    """(始まりの秒, 24 kHz の声, 主役の高さを使えた割合)"""
    import io
    import soundfile as sf
    origin, rows, spans = written(notes)
    score = {"notes": rows}
    query = json.loads(ask(f"/sing_frame_audio_query?speaker={TEACHER}", score))
    share = 0.0
    if lead is not None:
        f0, share = follow(np.array(query["f0"], dtype=float), lead, rate, origin, spans)
        query["f0"] = [round(float(x), 3) for x in f0]
        query["volume"] = json.loads(ask(f"/sing_frame_volume?speaker={TEACHER}", {"score": score, "frame_audio_query": query}))
    query["outputSamplingRate"], query["outputStereo"] = SR, False
    voice, sr = sf.read(io.BytesIO(ask(f"/frame_synthesis?speaker={who.style}", query)), dtype="float32")
    assert sr == SR, sr
    return origin, voice, share


def whole(notes: Sequence[dict], who: Character, duration: float, lead: Optional[np.ndarray], say=lambda k, n: None) -> Tuple[np.ndarray, float]:
    """曲の長さの声 (48 kHz) と、主役の高さを使えた割合。"""
    from scipy.signal import resample_poly
    song, shares, parts = np.zeros(int((duration + 1) * SR), dtype=np.float32), [], phrases(notes)
    for k, part in enumerate(parts):
        origin, voice, share = sing(part, who, lead)
        x = int(round(origin * SR))
        voice, x = (voice[-x:], 0) if x < 0 else (voice, x)
        voice = voice[: len(song) - x]
        song[x:x + len(voice)] += voice
        shares.append(share)
        say(k + 1, len(parts))
    return resample_poly(song[: int(duration * SR)], OUT_SR // SR, 1).astype(np.float32), float(np.mean(shares))


def keep(folder: Path, song: np.ndarray, level: Optional[float], job: dict) -> None:
    """level = そろえる大きさ (主役の歌の平均)。混ぜる工程が、標準の歌声と同じように扱えるようにする。"""
    import soundfile as sf
    if level:
        song = song * level / max(float(np.sqrt(np.mean(song ** 2))), 1e-9)
    song = song * min(1.0, 0.98 / max(float(np.abs(song).max()), 1e-9))
    folder.mkdir(parents=True, exist_ok=True)
    sf.write(str(folder / "render.wav"), np.stack([song, song], axis=1), OUT_SR, subtype="PCM_24")
    for old in ("render.f0.npy", "judge.json"):                        # 前に歌わせたときの測り直しに使わないように
        (folder / old).unlink(missing_ok=True)
    (folder / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")


def chorus_of(task: str, score: dict, job: dict) -> Tuple[List[dict], List[str]]:
    """サビの音と、重ねる 2 本の高さをもらうテイク。"""
    from balance import doubles, lines_in
    base = HERE / "work" / task
    kinds = [s["kind"] for s in json.loads((OLD / "work" / f"cs_{task}" / "plan.json").read_text(encoding="utf-8"))["sections"]]
    lines = lines_in(score)
    busy = [i for k, kind in enumerate(kinds, 1) if kind == "chorus" for i in lines.get(k, [])]
    heard = {t: json.loads((base / t / "comp_small.json").read_text(encoding="utf-8"))["cer"] for t in job["takes"] if (base / t / "comp_small.json").exists()}
    notes = sorted((n for sec in score["sections"] for n in sec["notes"] if n["line"] in busy), key=lambda n: n["start"])
    return notes, [t for t in doubles(job, busy, heard) if (base / t / "render.f0.npy").exists()]


def main() -> None:
    import soundfile as sf
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--who", choices=CHARACTERS, required=True)
    ap.add_argument("--score", required=True, help="楽譜の名前 (v3 の work/fs_<曲>/<名前>/score.json)")
    ap.add_argument("--of", help="高さの動きをもらう主役の歌 (work/<曲>/<名前>/render.f0.npy)。省くと先生役の歌い方になる")
    ap.add_argument("--out", required=True)
    ap.add_argument("--doubles", action="store_true", help="サビで重ねる 2 本も歌う (--of が要る)")
    a = ap.parse_args()
    who, t0 = CHARACTERS[a.who], time.time()
    score = json.loads((OLD / "work" / f"fs_{a.task}" / a.score / "score.json").read_text(encoding="utf-8"))
    lead, level, first = None, None, {}
    base = HERE / "work" / a.task
    if a.of:
        lead, first = np.load(base / a.of / "render.f0.npy"), json.loads((base / a.of / "job.json").read_text(encoding="utf-8"))
        level = float(np.sqrt(np.mean(sf.read(str(base / a.of / "render.wav"), dtype="float32", always_2d=True)[0] ** 2)))
    notes = sorted((n for sec in score["sections"] for n in sec["notes"]), key=lambda n: n["start"])
    job = {"mode": "voicevox", "voice": first.get("voice", a.score), "of": a.of, "who": a.who, "name": who.name, "credit": who.credit, "terms": who.terms, "score": a.score}
    with Engine():
        song, share = whole(notes, who, score["duration"], lead, lambda k, n: print(f"{k}/{n} {time.time() - t0:.0f}s", flush=True))
        names = []
        if a.doubles and a.of:
            chorus, takes = chorus_of(a.task, score, first)
            for k, take in enumerate(takes if chorus else [], 1):
                names.append(f"{a.out}_d{k}")
                keep(base / names[-1], whole(chorus, who, score["duration"], np.load(base / take / "render.f0.npy"))[0], level, {**job, "of": take})
                print(f"重ねる声 {k} (高さは {take}) {time.time() - t0:.0f}s", flush=True)
    keep(base / a.out, song, level, {**job, "followed": round(share, 3), "doubles": names})
    print(f"{who.name}: 主役の高さを使えた所 {share:.0%}、{time.time() - t0:.0f} 秒。クレジット「{who.credit}」")


if __name__ == "__main__":
    main()
