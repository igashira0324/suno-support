"""AI ミックス: できた歌・コーラスと元の伴奏を、録音の現場で DAW を使ってする手順で混ぜ直す。CPU だけ、1 曲 1 分ほど。歌い直しはしない。

    server/venv mix_engineer.py <曲> [--of song_v6_pro] [--moves ファイル | --keep] [--set 歌=+1 響き=-2 旋律=+3 コーラス=+1] [--tracks]

手順 (人の技術者と同じ順。研究 MixAgent (arXiv 2610.29093) で、いちばん良い結果になった進め方に合わせた: 先に計画を立てる、1 トラックずつ → まとまり → 全体の順に直す、
数字で測って外れた所だけを直す、3 回ほどで止める)
  1 並べる    主役・重ねる声・アルト・ソプラノ・響き・伴奏・伴奏の楽器ごとの音
  2 測る      time_ear.py。テンポと拍、主役とコーラスの 1 文字ごとの入り、楽器ごとの基準の高さ (ずれは、歌う前と、声を作り直す前に直してある。ここでは、できた曲で確かめて、メモに書く)
              mix_ear.py。行ごとに、歌が伴奏に隠れていないか、隠しているのはどの楽器か、伴奏が歌と同じ旋律をどれだけ強く弾いているか
  3 音作り    歌: 明るさを伴奏に合わせる → 軽い圧縮 → さ行。伴奏: 歌っているあいだだけ、歌と同じ高さで鳴っている音と、言葉を隠す楽器の中音域を下げる。それ以外の所には触らない
  4 つまみ    行ごとの歌の大きさ、響き、左右の広がり、コーラス
  5 確かめる  もう一度測り、目標 (仕上がった曲から決めた幅) から外れたつまみだけを動かす
  6 仕上げ    利用者がミキサーで動かした内容 (mix_desk.py) があれば重ね、全体を 1 dB ほどまとめ、−14 LUFS、真のピーク −1 dB
入れないもの: ひずみ、音程の効果、伴奏の音色の作り替え、拍に合わせた音量の波。かけすぎは LIMITS で見張る
できあがり
  work/<曲>/<もとの版>_ai/   render・vocals・instrumental.wav、mix.json・balance.json・check.json (いまの版と同じ形)、memo.json (どこで何をなぜ)、desk/ (ミキサーで聴きながら動かすための、トラックごとの音)
  outputs/song_vocal/        <もとの名前>_ai.mp3・.wav・_vocals.mp3、--tracks なら <もとの名前>_ai_tracks/ (トラックごとの WAV。DAW に並べると、同じ曲から手で直せる)
標準の仕上げ (2026-12-29 から)。make_song.py が、曲を作る終わりに --keep で動かす。アプリの「ACE Music」タブの、できた曲のカードからも動かせる (server/song_mix_service.py)。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
for folder in (HERE, HERE.parents[1] / "server"):                                         # アプリのサーバーからも読み込まれるので、いまある順番は変えない
    if str(folder) not in sys.path:
        sys.path.append(str(folder))
import mix_desk  # noqa: E402
import mix_ear as ear  # noqa: E402
import mix_takes  # noqa: E402
import time_ear  # noqa: E402

SR, HALF = ear.SR, ear.SR // 2                                                             # つまみを決めるあいだは、半分の細かさの写しで測る (値は同じで、時間は半分以下)
PITCHED = ("guitar", "piano", "other", "vocals")                                          # 歌と音域が重なる楽器の音。ドラムとベースには触らない (vocals = 分ける AI が声と聞き違えた、笛やバイオリンなど)
JA = mix_desk.BAND
RECIPE = 1                                        # 混ぜ方の版。自動で決まる音が変わる直しをしたら増やす (ミキサーに置いてある音を、次に混ぜるときに作り直す)


# ── 目標 ─────────────────────────────────────────────────────────────────

class Aim(NamedTuple):
    low: float
    want: float
    high: float


# 仕上がった 8 曲を、歌と伴奏に分けて mix_ear.py で測り、決めた (2026-12-29)。分けた音では、もとの部品で測るより level が +1、tail が −10、unison が −4 dB ほどずれる
# (曲 12・13・15 を分け直して確かめた) ので、そのぶんを引いて、もとの部品で測る値にしてある。かっこの中は、仕上がった曲の中央 / いまの版 (曲 11〜17 の 6 曲)
AIMS = {
    "level": Aim(3.8, 4.7, 5.6),                  # 歌 − 伴奏、聞こえの重み (3.7 / 6.6〜9.0)。歌だけが前に貼り付かない大きさ。認められた版の側に、1 dB 寄せてある
    "voice_bright": Aim(-17.5, -16.0, -10.0),     # 歌の明るさ (−13 / −17〜−22)。伴奏の明るさ (−6〜−16) によらず、−10〜−15 の曲が多い。「深み」のある声が好まれているので、半分だけ寄せる
    "voice_width": Aim(-10.5, -9.0, -7.5),        # 歌の左右の広がり (−8 / −12〜−13)
    "tail": Aim(-24.0, -21.0, -18.0),             # 歌い終わりの響き (−20 / −22〜−32)
    "unison": Aim(-99.0, 4.5, 6.0),               # 伴奏が歌と同じ旋律を弾く強さ (5 / 3.7〜13.7)。大きいと、カラオケのガイドメロディーに聞こえる
}
HIDDEN = 0.40                                     # 行の「言葉の届く割合」がこれより低ければ、隠れているとみる。仕上がった曲の、下から 1 割の行がこのあたり
ROUNDS = 4
ABOVE = 3.0                                       # 歌は、伴奏よりこれ以上明るくしない (仕上がった 8 曲のいちばん上)。静かで暗い伴奏の曲で、歌だけが浮かないように (曲 11)
# かけすぎの見張り。動画の AI は、圧縮が 20 dB に達しても気付かなかった。ここでは、つまみの側に越えられない線を引く (どれも dB)
# thin = 歌っているあいだに、伴奏全体が下がる量。主旋律の楽器が大きい曲で、その音だけを 12 dB 下げると、伴奏が 5 dB 痩せて、歌の入りのたびに引っ込んで聞こえる (曲 13)。認められた版は 3 dB
LIMITS = {"squeeze": 6.0, "lift": 2.5, "carve": 5.0, "tune": 12.0, "thin": 3.8, "bright": 3.0, "dark": 1.5, "wide": -7.0, "space": -7.0, "glue": 1.5}
KNOBS = {"歌": ("lead",), "響き": ("space",), "旋律": ("guide",), "コーラス": ("double", "alto", "soprano")}      # --set の名前と、動かすトラック (dB)。自動で決めたあとの位置から動かす
LEAST = 0.80                                      # コーラスの中で、主役の旋律が聞こえる時間


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def times(db_: float) -> np.float32:
    return np.float32(10 ** (db_ / 20))


class Line(NamedTuple):
    id: int                                       # 区間 × 100 + 行
    start: float
    end: float
    text: str
    label: str
    kind: str


def lines_of(score: dict, plan: dict) -> List[Line]:
    out = []
    for sec in score["sections"]:
        meant = plan["sections"][sec["section"] - 1]
        for k in dict.fromkeys(n["line"] for n in sec["notes"]):
            notes = [n for n in sec["notes"] if n["line"] == k]
            text = meant["lines"][k % 100]["text"] if k % 100 < len(meant["lines"]) else ""
            out.append(Line(k, notes[0]["start"], max(n["end"] for n in notes), text, meant["label"], meant["kind"]))
    return sorted(out, key=lambda x: x.start)


# ── 時刻ごとの線 (オートメーション) ───────────────────────────────────────

def curve(lines: Sequence[Line], values: Sequence[float], n: int, sr: int, before: float = 0.15, after: float = 0.35, rest: Optional[float] = None, smooth: float = 0.06) -> np.ndarray:
    """行ごとの値を、サンプルごとの線にする。行のあいだは、休みの中で移す。rest = 歌っていない所の値 (省くと、前後の行の値のまま)"""
    from scipy.ndimage import gaussian_filter1d
    rate = 100
    t = np.arange(n * rate // sr + 2) / rate
    if rest is None:
        x, y = [], []
        for a, v in zip(lines, values):
            x += [a.start - before, a.end + 0.05]
            y += [v, v]
        got = np.interp(t, np.maximum.accumulate(x), y) if x else np.zeros(len(t))
    else:
        got = np.full(len(t), float(rest))
        for a, v in zip(lines, values):
            got[max(0, int((a.start - before) * rate)):int((a.end + after) * rate)] = v
    return np.interp(np.arange(n) / sr, t, gaussian_filter1d(got, smooth * rate)).astype(np.float32)


def held(lines: Sequence[Line], depth: Sequence[float], n: int, sr: int) -> np.ndarray:
    """歌っているあいだだけ立つ線。フレーズの 0.3 秒前から上げ、歌い終わりから 1 秒ほどかけて戻す (短い休みのたびに楽器が出入りしないように)。"""
    from scipy.ndimage import gaussian_filter1d
    rate = 100
    on = np.zeros(n * rate // sr + 2)
    for a, d in zip(lines, depth):
        i = slice(max(0, int((a.start - 0.15) * rate)), int((a.end + 0.45) * rate))
        on[i] = np.maximum(on[i], d)
    on, keep = gaussian_filter1d(on, 0.12 * rate), np.exp(-1 / (0.6 * rate))
    for t in range(1, len(on)):
        on[t] = max(on[t], on[t - 1] * keep)
    return np.interp(np.arange(n) / sr, np.arange(len(on)) / rate, on).astype(np.float32)


# ── 音を作る部品 ─────────────────────────────────────────────────────────

def treble(x: np.ndarray) -> np.ndarray:
    """x の、4 kHz より上だけ (なだらかに切る)。x にこれを少し足し引きすると、明るさだけが変わる。"""
    from scipy.signal import fftconvolve, firwin2
    fir = firwin2(1025, [0, 2800, 5000, 7500, SR / 2], [0, 0, 0.6, 1, 1], fs=SR)
    return np.stack([fftconvolve(ch, fir, "same") for ch in x]).astype(np.float32)


def carve(stems: Dict[str, np.ndarray], voice: np.ndarray, backing: np.ndarray, depth: float) -> Dict[str, np.ndarray]:
    """楽器ごとの、歌の言葉とぶつかる中音域 (250 Hz〜6 kHz)。これを伴奏から引くと、その楽器のその帯が depth dB 下がる。まん中の音だけで、左右に広がる音は 1/3 まで。
    歌が 18 dB 以上勝っている帯と、伴奏が 14 dB 以上勝っている帯は、下げても聞こえ方が変わらないので触らない。"""
    import librosa
    from scipy.ndimage import gaussian_filter1d
    size, hop, n = 2048, 512, backing.shape[1]
    f = librosa.fft_frequencies(sr=SR, n_fft=size)
    centers = np.geomspace(250, 6000, 20)
    step = np.log2(centers[1] / centers[0])
    into = np.exp(-0.5 * ((np.log2(np.maximum(f, 1)[None]) - np.log2(centers)[:, None]) / (0.6 * step)) ** 2)
    power = lambda x: 10 * np.log10(into @ (np.abs(librosa.stft(x, n_fft=size, hop_length=hop)) ** 2) + 1e-9)  # noqa: E731
    with ThreadPoolExecutor(2) as pool:
        v, b = pool.map(power, (voice.mean(0), backing.mean(0)))
    gap = v - b
    need = np.clip((gap + 14) / 12, 0, 1) * np.clip((18 - gap) / 9, 0, 1) * (v > np.percentile(v.max(0), 95) - 40)
    keep = np.exp(-1 / (0.20 * SR / hop))                                                 # 歌が切れても 0.2 秒ほどかけて戻す
    for t in range(1, need.shape[1]):
        need[:, t] = np.maximum(need[:, t], need[:, t - 1] * keep)
    need = gaussian_filter1d(gaussian_filter1d(need, 0.02 * SR / hop, axis=1), 1.0, axis=0)
    near = np.stack([np.interp(np.log2(np.maximum(f, 1)), np.r_[np.log2(170), np.log2(centers), np.log2(8500)], np.r_[0, row, 0]) for row in np.eye(len(centers))], 1)
    share = (near @ need).astype(np.float32)

    def cut(x: np.ndarray) -> np.ndarray:
        out = []
        for part, d in (((x[0] + x[1]) / 2, depth), ((x[0] - x[1]) / 2, depth / 3)):
            out.append(librosa.istft(librosa.stft(np.ascontiguousarray(part), n_fft=size, hop_length=hop) * (1 - 10 ** (-d * share / 20)), hop_length=hop, length=n))
        return np.stack([out[0] + out[1], out[0] - out[1]]).astype(np.float32)
    with ThreadPoolExecutor(3) as pool:
        return dict(zip(stems, pool.map(cut, stems.values())))


def breathing(voice: np.ndarray, less: float = 0.6) -> np.ndarray:
    """響きの大きさ。歌っているあいだは less 倍に引っ込め、歌い終わりで戻す (言葉をぼかさずに、余韻だけを残す)。"""
    from scipy.ndimage import gaussian_filter1d
    from vocal_chain import envelope
    e = envelope(voice, 0.01, 0.25)
    usual = float(np.median(e[e > e.max() - 30]))
    got = gaussian_filter1d(np.where(e > usual - 14, less, 1.0), 0.03 * SR / 24)
    return np.interp(np.arange(voice.shape[1]), (np.arange(len(got)) + 0.5) * 24, got).astype(np.float32)


def loud(x: np.ndarray) -> float:
    """鳴っている所の大きさ (produce.loud と同じ。大きさを比べるだけなので、8 つに 1 つの点で測る)。"""
    from produce import loud as whole
    return whole(x[:, ::8])


def behind(x: np.ndarray, db_: float) -> np.ndarray:
    """コーラスを主役の後ろへ置く (mixdown.py と同じ)。"""
    from pedalboard import HighpassFilter, HighShelfFilter, Pedalboard
    return Pedalboard([HighpassFilter(160), HighShelfFilter(5000, -db_)])(x, SR) if db_ else x


# ── 1 並べる ─────────────────────────────────────────────────────────────

class Song(NamedTuple):
    task: str
    was: dict                                     # もとの版の mix.json
    plan: dict
    score: dict
    lines: List[Line]
    lead: np.ndarray                              # 主役 (響きなし)
    crowd: List[Tuple[str, str, np.ndarray]]      # (名前, double・alto・soprano, 左右に置いたコーラス)
    backing: np.ndarray
    stems: Dict[str, np.ndarray]                  # 伴奏の楽器ごとの音
    f0: np.ndarray                                # 主役の高さ (Hz、1 秒に 100 個)

    @property
    def spans(self) -> List[ear.Span]:
        return [(a.start, a.end) for a in self.lines]


def sung_in(task: str, of: str) -> str:
    """もとの版の歌の目印。歌い直すと変わる。"""
    voice = read(HERE / "work" / task / of / "mix.json")["voice"]
    from mixdown import voice_file
    return f"{voice} {voice_file(task, voice).stat().st_mtime_ns}"


def gather(task: str, of: str, takes: Dict[str, str]) -> Song:
    """takes = 利用者が、別の歌い直しに替えた行 {行: 候補の名前}"""
    from f0_track import track
    from mixdown import fit_length, score_of, voice_file
    from produce import voices_of
    base = HERE / "work" / task
    was, plan = read(base / of / "mix.json"), read(V3 / f"cs_{task}" / "plan.json")
    if takes:
        was = {**was, "voice": mix_takes.build(task, was["voice"], takes, f"hand_{of.removeprefix('song_')}")}      # 版ごとの名前。同じ歌を使う版 (コーラスなし) と、選び直した行が混ざらない
    names = [k for k in (*PITCHED, "bass", "drums") if (base / "_stems" / f"{k}.wav").exists()]
    lead, crowd, (backing, *rest) = voices_of(task, was, plan, (plan["instrumental"], *(base / "_stems" / f"{k}.wav" for k in names)))
    n = backing.shape[1]
    stems = {k: fit_length(x, n) for k, x in zip(names, rest)}
    stems = {k: x for k, x in stems.items() if (x ** 2).mean() > 1e-4 * (backing ** 2).mean()}      # その曲に無い楽器 (分ける AI が何も入れなかった音) は、並べない
    score = score_of(task, was["voice"])
    part = lambda name: next((p for p in ("alto", "soprano") if p in name), "double")  # noqa: E731
    return Song(task, was, plan, score, lines_of(score, plan), fit_length(lead, n), [(x, part(x), behind(fit_length(h, n), was.get("behind") or 0)) for x, h in crowd],
                backing, stems, track(voice_file(task, was["voice"]))[0])


# ── 3 音作り ─────────────────────────────────────────────────────────────

class Desk(NamedTuple):
    """つまみを動かす前の、それぞれのトラック。声の仲間は、どれも主役と同じ大きさにそろえてある。"""
    sr: int
    lead: np.ndarray
    air: np.ndarray                               # 主役の、4 kHz より上だけ (明るさのつまみ)
    wide: np.ndarray                              # 左右に置いた、高さと時刻を少しずらした写し
    plate: np.ndarray                             # 短い響き
    hall: np.ndarray                              # 長い響き
    echo: np.ndarray
    breath: np.ndarray                            # 響きを、歌っているあいだ引っ込める倍率 (サンプルごと)
    crowd: Dict[str, np.ndarray]                  # double・alto・soprano
    room: Dict[str, np.ndarray]                   # パートごとの、コーラスの響き
    backing: np.ndarray
    stems: Dict[str, np.ndarray]
    tune: Dict[str, np.ndarray]                   # 楽器ごとの、歌と同じ高さで鳴っている音
    carved: Dict[str, np.ndarray]                 # 楽器ごとの、言葉とぶつかる中音域 (tune を除いた残りから)

    def half(self) -> "Desk":
        """半分の細かさの写し。"""
        import librosa
        small = lambda x: librosa.resample(x, orig_sr=self.sr, target_sr=HALF, res_type="soxr_mq")  # noqa: E731
        sounds = {(k, None): x for k, x in self._asdict().items() if isinstance(x, np.ndarray) and x.ndim == 2}
        sounds.update({(k, name): x for k, d in self._asdict().items() if isinstance(d, dict) for name, x in d.items()})
        with ThreadPoolExecutor(3) as pool:
            done = dict(zip(sounds, pool.map(small, sounds.values())))
        got = {k: ({name: done[k, name] for name in x} if isinstance(x, dict) else done[k, None] if x.ndim == 2 else x[::2]) for k, x in self._asdict().items() if k != "sr"}
        n = min(x.shape[-1] for x in (*done.values(), got["breath"]))
        fit = lambda x: x[..., :n]  # noqa: E731
        return Desk(sr=HALF, **{k: ({name: fit(y) for name, y in x.items()} if isinstance(x, dict) else fit(x)) for k, x in got.items()})


def aims_of(backing_bright: float) -> Dict[str, Aim]:
    """その曲の目標。"""
    lower = min(0.0, backing_bright + ABOVE - AIMS["voice_bright"].want)
    return {**AIMS, "voice_bright": Aim(*(x + lower for x in AIMS["voice_bright"]))}


def choir_room(crowd: Dict[str, np.ndarray], seconds: float, amount: float = 0.35) -> Dict[str, np.ndarray]:
    """コーラス全体の響き (reverb と同じもの) を、パートごとに分けて。"""
    from produce import loud as whole, wet_of
    wet = {k: wet_of(x, seconds, 0.45, 0.030, 5) for k, x in crowd.items()}
    size = amount * whole(sum(crowd.values())) / max(1e-9, whole(sum(wet.values())))
    return {k: (x * size).astype(np.float32) for k, x in wet.items()}


def arrange(song: Song) -> Tuple[Desk, dict]:
    """(トラック, 音作りの記録)"""
    from follow_lead import lead_of
    from mix_utils import ride, tame_peaks
    from mixdown import arc, only_lead, phrasing
    from produce import reverb, widen
    from vocal_chain import chain
    n, tempo = song.backing.shape[1], song.plan["tempo"]
    # 歌と同じ高さで鳴っている音: 採譜した主旋律と、歌の楽譜の両方 (歌が 1 オクターブ下を歌い、弦もその下のオクターブを重ねている曲がある。曲 13)
    same = lead_of(song.task) + [(x["start"], x["end"], x["pitch"]) for s in song.score["sections"] for x in s["notes"]]
    high = [k for k in song.stems if k in PITCHED]
    pool = ThreadPoolExecutor(3)
    tune = pool.map(lambda k: only_lead(song.stems[k], same), high)                      # 時間がかかるので、歌の音作りと並べて進める
    heard = ear.hear_all({"lead": song.lead, "backing": song.backing}, hands=2)
    on = ear.singing(heard["lead"], song.spans)
    now, aim = ear.bright(heard["lead"], on), aims_of(ear.bright(heard["backing"], on))["voice_bright"]
    shade = 0.0 if aim.low <= now <= aim.high else float(np.clip(aim.want - now, -LIMITS["dark"], LIMITS["bright"]))
    x, density = song.lead + treble(song.lead) * (times(shade) - 1), 0.6
    while True:
        lead, echo, said = chain(x, tempo, density=density, echo=1.0, bright=0.0)
        squeezed = said.get("fast", 0) + said.get("slow", 0)
        if squeezed <= LIMITS["squeeze"] or density < 0.25:
            break
        density -= 0.2                                                                    # かけすぎの見張り
    move = ride(lead.mean(0), song.backing.mean(0), SR, share=0.5) * arc(song.plan, n, 2.0) * phrasing(song.score, song.plan, n, 0.3)
    placed = tame_peaks(lead * move, SR)
    placed = placed * np.float32(loud(lead) / loud(placed))
    crowd: Dict[str, np.ndarray] = {}
    for _, part, h in song.crowd:
        crowd[part] = crowd.get(part, 0) + h * np.float32(loud(placed) / loud(song.lead))
    long = float(np.clip(240 / tempo * 1.1, 1.3, 2.4))                                    # 響きの長さは、曲の 1 小節に合わせる
    with pool:
        plate, hall = pool.submit(reverb, placed, long * 0.7, 0.55, 0.022, 1.0, 3), pool.submit(reverb, placed, long * 1.25, 0.4, 0.045, 1.0, 7)
        wide, room = pool.submit(widen, placed, 0.0), pool.submit(choir_room, crowd, long) if crowd else None
        air, now = pool.submit(treble, placed), pool.submit(ear.listen, placed)
        tune = dict(zip(high, tune))
        plate, hall, wide, air, now, room = plate.result(), hall.result(), wide.result(), air.result(), now.result(), room.result() if room else {}
    front = placed * times(AIMS["level"].want - ear.level(now, heard["backing"], ear.singing(now, song.spans)))
    carved = carve({k: song.stems[k] - tune[k] for k in high}, front, song.backing, LIMITS["carve"])
    return (Desk(SR, placed, air, wide, plate, hall, echo * np.float32(loud(placed) / max(1e-9, loud(lead))), breathing(placed), crowd, room, song.backing, song.stems, tune, carved),
            {"shade": round(shade, 1), "squeeze": round(squeezed, 1), "ess": said.get("ess", 0.0), "reverb_seconds": round(long, 2)})


# ── 4 つまみ・5 確かめる ─────────────────────────────────────────────────

class Faders:
    """動かすつまみ。どれも dB (carve だけは 0〜1)。"""

    def __init__(self, lines: Sequence[Line], stems: Sequence[str]):
        k = len(lines)
        self.level, self.shade, self.wide, self.space, self.echo = 0.0, 0.0, -12.0, -13.0, -19.0
        self.lifts, self.tune = np.zeros(k), np.zeros(k)                                  # 行ごとの、歌の上げ下げと、歌と同じ高さの音を下げる量
        self.carve = {s: np.full(k, 0.5) for s in stems}                                  # 行ごとの、楽器の中音域を下げる度合い
        self.eased: Dict[Tuple[int, str], float] = {}                                     # {(区間, パート): 主役が埋もれないように下げた量}

    def state(self) -> tuple:
        return (self.level, self.shade, self.wide, self.space, *self.lifts, *self.tune, *(x for v in self.carve.values() for x in v))


def compose(lines: Sequence[Line], desk: Desk, f: Faders) -> Tuple[Dict[str, np.ndarray], Dict[str, np.ndarray]]:
    """つまみのとおりに鳴らした (歌・響き・コーラスのトラック, 楽器ごとの、伴奏から引くもの)。"""
    n, sr = desk.backing.shape[1], desk.sr
    opening = 10 ** (curve(lines, [{"chorus": 1.5, "verse": -1.5}.get(a.kind, 0.0) for a in lines], n, sr, smooth=0.3) / 20)       # サビで広がる
    fade = 10 ** (curve(lines, f.lifts, n, sr) / 20) * times(f.level)
    out = {"lead": (desk.lead + desk.air * (times(f.shade) - 1)) * fade + desk.wide * (opening * fade * times(f.wide)),
           "space": (desk.plate * times(f.space) + desk.hall * times(f.space - 3.0)) * (opening * desk.breath * fade) + desk.echo * (fade * times(f.echo))}
    for part, x in desk.crowd.items():
        soft = np.full(n, times(f.level))
        for (k, who), db_ in f.eased.items():
            if who == part:
                soft *= 10 ** (curve([a for a in lines if a.id // 100 == k], [db_] * len(lines), n, sr, rest=0.0) / 20)
        out[part] = x * soft + desk.room[part] * times(f.level)
    lower = 1 - 10 ** (-held(lines, f.tune, n, sr) / 20)
    return out, {k: desk.tune[k] * lower + desk.carved[k] * curve(lines, f.carve[k], n, sr, after=0.6, rest=0.0, smooth=0.12) for k in desk.tune}


def tracks_of(lines: Sequence[Line], desk: Desk, f: Faders) -> Dict[str, np.ndarray]:
    """ミキサーに並べるトラック (mix_desk.TRACKS)。足すと、混ぜた曲になる。
    guide = 歌と同じ高さで鳴っている音の、歌っているあいだの分。いくつかの楽器に分かれていても、1 本にまとめる (歌の休む所では、もとの楽器に戻る)。"""
    n, sr = desk.backing.shape[1], desk.sr
    voices, less = compose(lines, desk, f)
    left = 10 ** (-held(lines, f.tune, n, sr) / 20) * held(lines, np.ones(len(lines)), n, sr)
    guide = {k: x * left for k, x in desk.tune.items()}
    band = {k: x - less[k] - guide[k] if k in less else x for k, x in desk.stems.items()}
    out = {**voices, **({"guide": sum(guide.values())} if guide else {}), **band,
           "rest": desk.backing - sum(desk.stems.values())}                               # 楽器ごとに分けたときに、どこにも入らなかった音。足すと、もとの伴奏にぴったり戻る
    return {k: out[k] for k in mix_desk.TRACKS if k in out}


class PerLine(NamedTuple):
    level: np.ndarray
    clear: np.ndarray
    unison: np.ndarray
    thin: np.ndarray                              # 伴奏の大きさが、もとより何 dB 下がったか
    hider: List[str]                              # 言葉をいちばん隠している楽器


def by_line(lines: Sequence[Line], voice: ear.Heard, bed: ear.Heard, parts: Dict[str, ear.Heard], bed_sound: np.ndarray, f0: np.ndarray, sr: int, whole: Optional[ear.Heard] = None) -> PerLine:
    """whole = もとの伴奏 (省くと、bed がもとの伴奏)"""
    n, whole = min(len(voice.loud), len(bed.loud)), whole or bed
    voice, bed = (ear.Heard(*(x[:n] for x in h)) for h in (voice, bed))
    on, sure = ear.singing(voice, [(a.start, a.end) for a in lines]), ear.clear(voice, bed)
    open_ = np.clip((ear.db(voice.bands[:, ear.WORD]) - ear.db(bed.bands[:, ear.WORD]) + 15) / 30, 0, 1)
    same, level, clear, unison, thin, hider = ear.doubling(bed_sound, f0, on, sr), [], [], [], [], []
    for a in lines:
        here = ear.frames([(a.start, a.end)], n)
        m = on & here if (on & here).any() else here
        level.append(ear.level(voice, bed, m))
        clear.append(float(sure[m].mean()))
        unison.append(float(np.nanmean(same[m])) if np.isfinite(same[m]).any() else 0.0)
        thin.append(float(ear.db(bed.loud[m].mean()) - ear.db(whole.loud[:n][m].mean())))
        lost = (1 - open_[m]) * ear.MATTER
        hide = {k: float((lost * h.bands[:n][m][:, ear.WORD] / (bed.bands[m][:, ear.WORD] + 1e-12)).sum()) for k, h in parts.items()}
        hider.append(max(hide, key=hide.get) if hide else "")
    return PerLine(np.array(level), np.array(clear), np.array(unison), np.array(thin), hider)


def balance(song: Song, desk: Desk, shade: float = 0.0) -> Tuple[Faders, List[dict], dict]:
    """測っては、外れたつまみだけを動かす。desk は半分の細かさの写し、shade = 音作りで変えた明るさ (dB)。(つまみ, 回ごとの記録, 行ごとの理由)"""
    lines, sr, f = song.lines, desk.sr, Faders(song.lines, list(desk.tune))
    known = ear.hear_all({"lead": desk.lead, "backing": desk.backing, **desk.stems}, sr)
    aim = aims_of(ear.bright(known["backing"], ear.singing(known["lead"], song.spans)))
    parts, whole = {k: known[k] for k in desk.stems}, known["backing"]
    raw = by_line(lines, known["lead"], known["backing"], {}, desk.backing, song.f0, sr)
    f.level = aim["level"].want - ear.level(known["lead"], known["backing"], ear.singing(known["lead"], song.spans))
    deepest = np.full(len(lines), LIMITS["tune"])                                           # 行ごとの、同じ高さの音を下げてよい量
    f.tune = np.clip((raw.unison - aim["unison"].want) / 0.8, 0, deepest)
    rounds, why = [], {}
    for turn in range(ROUNDS + 1):
        voices, less = compose(lines, desk, f)
        voice, bed = sum(voices.values()), desk.backing - sum(less.values())
        known = ear.hear_all({"voice": voice, "backing": bed}, sr)
        got, each = ear.study(voice, bed, song.spans, song.f0, known, sr), by_line(lines, known["voice"], known["backing"], parts, bed, song.f0, sr, whole)
        off = [k for k, a in aim.items() if np.isfinite(got[k]) and not a.low <= got[k] <= a.high]
        hidden, slim = np.flatnonzero(each.clear < HIDDEN), each.thin < -LIMITS["thin"] - 0.2
        rounds.append({"got": got, "off": off, "hidden": [int(lines[i].id) for i in hidden], "thin": [round(float(np.median(each.thin)), 1), round(float(each.thin.min()), 1)]})
        away = aim["level"].want - got["level"]
        if turn == ROUNDS or (not off and not len(hidden) and not slim.any() and abs(away) < 0.3):
            break
        before, lack = f.state(), lambda k, most: float(np.clip(aim[k].want - got[k], -most, most)) if k in off else 0.0
        f.level += float(np.clip(away, -4, 4))                                             # どの曲でも、幅のまん中に置く (好みのつまみを 1 dB 動かせば、1 dB 変わるように)
        f.shade = float(np.clip(f.shade + lack("voice_bright", 1.5), -LIMITS["dark"] - shade, LIMITS["bright"] - shade))
        f.wide, f.space = min(f.wide + lack("voice_width", 3.0), LIMITS["wide"]), min(f.space + lack("tail", 4.0), LIMITS["space"])
        if "unison" in off:
            f.tune = f.tune + np.maximum(0, each.unison - aim["unison"].want) / 0.7
        for i in np.flatnonzero(slim):                                                    # 伴奏が痩せすぎた行は、下げる量を戻し、それより深くはしない
            share = LIMITS["thin"] / -each.thin[i]
            deepest[i] = min(deepest[i], before[4 + len(lines) + i] * share)
            for k in f.carve:
                f.carve[k][i] *= share
        f.tune = np.clip(f.tune, 0, deepest)
        for i in hidden:
            need, who, full = (HIDDEN + 0.02 - each.clear[i]) * 30, each.hider[i], each.thin[i] < -LIMITS["thin"] + 0.3
            why.setdefault(int(i), {"hider": who, "clear": round(float(each.clear[i]), 2)})
            for k in () if full else f.carve:
                f.carve[k][i] = min(1.0, f.carve[k][i] + need / LIMITS["carve"] * (1.0 if k == who else 0.3))
            f.lifts[i] = min(LIMITS["lift"], f.lifts[i] + need * (0.35 if who in f.carve and not full else 0.7))
        usual = np.median(each.level)
        for i in np.flatnonzero((each.level < usual - 2.5) | (each.level > usual + 3.5)):
            f.lifts[i] = float(np.clip(f.lifts[i] + 0.6 * (usual - each.level[i]), -LIMITS["lift"], LIMITS["lift"]))
            why.setdefault(int(i), {"level": round(float(each.level[i] - usual), 1)})
        if np.allclose(before, f.state(), atol=0.05):                                     # どのつまみも、もう動かせない (上限)
            break
    return f, rounds, {"lines": why, "raw": raw, "last": each}


def in_front(voice: np.ndarray, sr: int, f0: np.ndarray, spans: Dict[int, ear.Span]) -> Dict[int, Tuple[float, str]]:
    """{区間: (主役の旋律が聞こえる時間, 主役の代わりに聞こえるパート)}。band_join.in_front と同じ測り方で、主役の高さは、もう読んであるもの (f0) を使う。"""
    import librosa
    from f0_track import _model
    note = lambda f: np.where(f > 0, 12 * np.log2(np.maximum(f, 1.0) / 440), np.nan)  # noqa: E731
    out = {}
    for k, (a, b) in spans.items():
        got = note(_model().infer_from_audio(librosa.resample(voice[:, int(a * sr):int(b * sr)].mean(0), orig_sr=sr, target_sr=16000), thred=0.03))
        mine = note(f0[int(a * 100):int(a * 100) + len(got)])
        off = got[:len(mine)] - mine
        off = off[np.isfinite(off)]
        if len(off):
            out[k] = (float((np.abs(off) < 0.6).mean()), "alto" if (off < -0.6).sum() >= (off > 0.6).sum() else "soprano")
    return out


# ── 6 仕上げ ─────────────────────────────────────────────────────────────

def glue(mix: np.ndarray, most: float) -> Tuple[np.ndarray, float]:
    """曲全体を、ゆっくり 1 dB ほどまとめる倍率 (サンプルごと) と、下げた量 (dB)。"""
    from vocal_chain import envelope, squeeze
    line = float(np.percentile(envelope(mix, 0.03, 0.2), 65))
    got, cut = squeeze(np.ones(mix.shape[1], np.float32), mix, line, 1.5, 0.03, 0.2, most=most)
    return got, float(np.percentile(cut, 95))


def master(tracks: Dict[str, np.ndarray], lufs: float = -14.0) -> Tuple[np.ndarray, Dict[str, np.ndarray], dict]:
    """全体をまとめ、大きさをそろえる。どのトラックにも同じ倍率を掛けるので、足すと、そのまま曲になる。"""
    from mixdown import finish
    mix = sum(tracks.values())
    together, down = glue(mix, LIMITS["glue"])
    out, parts, got = finish(mix * together, [x * together for x in tracks.values()], lufs)
    return out, dict(zip(tracks, parts)), {"glue": round(down, 1), "lufs": round(got, 1)}


Say = Callable[[str, Optional[int]], None]        # say(文章, 進み具合 %)。進み具合が無いものは、細かい記録


def engineer(task: str, of: str, moves: dict, say: Say = lambda text, share=None: None) -> Tuple[np.ndarray, Dict[str, np.ndarray], dict]:
    """(混ぜた曲, トラックごとの音, 記録)。moves = 利用者がミキサーで動かした内容 (mix_desk.py)。自動で決めるところは、それによらず同じ"""
    from band_join import crowded
    say("歌・コーラス・楽器ごとの音を並べています", 2)
    takes = mix_takes.choices(task, read(HERE / "work" / task / of / "mix.json")["voice"])
    song = gather(task, of, {k: name for k, name in moves["takes"].items() if name in {x["name"] for x in takes.get(k, ())}})
    say(f"歌 {1 + len(song.crowd)} 本、伴奏は {'・'.join(JA[k] for k in song.stems)}、{len(song.lines)} 行")
    say("テンポと拍、歌の入り、楽器ごとの音程を確かめています", 8)
    heard = listened(song)
    say("・".join(x["did"] for x in heard))
    say("歌の音作りと、歌とぶつかる楽器の整理をしています", 14)
    desk, made = arrange(song)
    say(f"音作り: {made}")
    say("行ごとに測りながら、つまみを動かしています", 44)
    small = desk.half()
    f, rounds, why = balance(song, small, made["shade"])
    say(f"{len(rounds)} 回測って、目標から外れた項目 {len(rounds[0]['off'])} → {len(rounds[-1]['off'])}。言葉が隠れぎみの行 {len(rounds[-1]['hidden'])} / {len(song.lines)}")
    say("コーラスに主役が埋もれないかを確かめています", 62)
    spans, front = crowded(song.was.get("harmony") or [], song.score["sections"], song.plan), {}
    for turn in range(4):                                                                 # コーラスが主役より前に出る区間だけ、そのパートを下げる
        voices, _ = compose(song.lines, small, f)
        front.update(in_front(sum(voices.values()), small.sr, song.f0, spans))
        spans = {k: x for k, x in spans.items() if front.get(k, (1.0, ""))[0] < LEAST}
        if not spans or turn == 3:
            break
        for k in spans:
            f.eased[k, front[k][1]] = f.eased.get((k, front[k][1]), 0.0) - 2.0
    say("主役が聞こえる時間 " + ("・".join(f"{share:.0%}" for share, _ in front.values()) or "-"))
    say("全体をまとめて、音量をそろえています", 72)
    auto = tracks_of(song.lines, desk, f)
    blocks, edges = mix_desk.blocks_of(song.lines, song.backing.shape[1] / SR)
    moves = mix_desk.fitting(moves, list(auto), blocks, takes)
    if front and any(k in mix_desk.VOICES for k in (*moves["tracks"], *moves["blocks"])):    # 声を手で動かしたら、主役の聞こえ方を測り直す
        voices = mix_desk.apply(compose(song.lines, small, f)[0], moves, blocks, edges, small.sr)
        front = in_front(sum(voices.values()), small.sr, song.f0, crowded(song.was.get("harmony") or [], song.score["sections"], song.plan))
    mix, tracks, done = master(mix_desk.apply(auto, moves, blocks, edges))
    say(f"仕上げ: {done}")
    return mix, tracks, {"song": song, "faders": f, "rounds": rounds, "why": why, "front": front, "note": {**made, **done}, "auto": auto, "moves": moves, "takes": takes, "blocks": blocks, "heard": heard}


def listened(song: Song) -> List[dict]:
    """拍・歌の入り・楽器の音程の、メモ。測れなくても、混ぜるのは続ける (昔の曲には、物差しにする歌が残っていないものがある)。"""
    voice = song.was["voice"]
    try:
        found = time_ear.study(song.task, voice, HERE / "work" / song.task / voice / "timing.json")
    except (OSError, KeyError, ValueError, IndexError) as problem:
        print(f"  時刻は測れませんでした: {problem!r}", flush=True)
        return []
    return time_ear.told(found, time_ear.before(song.task, voice), time_ear.tunings(song.stems, SR), JA)


def set_desk(folder: Path, task: str, of: str, tracks: Dict[str, np.ndarray], got: dict) -> None:
    """ミキサーで聴くための音を置く。自動で決めた仕上げのままの音なので、音量を動かしただけなら、前に置いたものがそのまま使える。tracks = 仕上げたトラック"""
    song, moves = got["song"], got["moves"]
    made = {"recipe": RECIPE, "sung": sung_in(task, of), "voice": song.was["voice"], "takes": moves["takes"], "mixed": (HERE / "work" / task / of / "mix.json").stat().st_mtime_ns}
    was = mix_desk.read(folder / "desk")
    if was and was["made"] == made:
        return
    if moves["tracks"] or moves["blocks"]:
        _, tracks, _ = master(got["auto"])
    mix_desk.write(folder / "desk", tracks, song.lines, made, got["takes"], moves["takes"])


# ── メモ (どこで何をなぜ) ─────────────────────────────────────────────────

def lowered(share: float) -> float:
    """carve のつまみ (0〜1) が、何 dB 下げることに当たるか。"""
    return float(-20 * np.log10(1 - share * (1 - 10 ** (-LIMITS["carve"] / 20))))


def signed(x: float, digits: int = 1) -> str:
    """+1.5・−2.0 (画面で読みやすいように、引き算の記号は全角の幅のもの)"""
    return f"{x:+.{digits}f}".replace("-", "−")


def memo_of(got: dict, was: dict, now: dict) -> dict:
    """人が読むための記録。was・now = もとの版と、混ぜ直した版の mix_ear.study。"""
    from follow_lead import clock
    song, f, why, note = got["song"], got["faders"], got["why"], got["note"]
    tune, says = f.tune[f.tune > 0.5], []
    add = lambda what, did, reason: says.append({"what": what, "did": did, "why": reason})  # noqa: E731
    says += got["heard"]
    if by_hand := mix_desk.told(got["moves"], got["blocks"], got["takes"]):
        add("手で動かした所", "、".join(by_hand[:12]) + (f"、ほか {len(by_hand) - 12} か所" if len(by_hand) > 12 else ""), "ミキサーで動かした内容。自動で決めた仕上げに重ねた")
    add("歌の大きさ", f"伴奏との差を {was['level']:.1f} → {now['level']:.1f} dB に", "歌だけが前に貼り付いて聞こえないように、仕上がった曲の大きさへ寄せた")
    if len(tune):
        add("旋律を重ねて弾いている楽器", f"歌っているあいだだけ、歌と同じ高さの音を平均 {tune.mean():.0f} dB (最大 {tune.max():.0f} dB) 下げた。{len(tune)} / {len(song.lines)} 行", "カラオケのガイドメロディーのように聞こえるのを防ぐ。歌が休む所では、もとの大きさに戻る")
    thin = -got["why"]["last"].thin
    add("伴奏全体の大きさ", f"歌っているあいだに下がるのは、平均 {thin.mean():.1f} dB (いちばん下がる行で {thin.max():.1f} dB)", f"歌の入りのたびに、伴奏が引っ込んで聞こえないように、{LIMITS['thin']:.0f} dB ほどで止めている")
    if f.carve:
        most = np.max(list(f.carve.values()), 0)
        add("言葉とぶつかる楽器の中音域", f"歌っている瞬間だけ、{lowered(np.median(most)):.0f} dB ほど (いちばん下げた行で {lowered(most.max()):.0f} dB) 下げた。ドラムとベースには触っていない", "歌を大きくしなくても、言葉が届くように")
    shade = note["shade"] + f.shade
    if abs(shade) >= 0.3:
        add("歌の明るさ", f"4 kHz より上を {signed(shade)} dB", f"仕上がった曲の歌より、くすんでいた。声の深みが残るように、{LIMITS['bright']:.0f} dB までにしている" if shade > 0 else "伴奏の暗さに対して、歌だけが明るかった")
    add("歌の左右の広がり", f"{signed(was['voice_width'])} → {signed(now['voice_width'])} dB (0 に近いほど広い)。サビで広く、A メロで狭く", "まん中の 1 点に貼り付いて聞こえないように")
    add("歌の響き", f"歌い終わりの余韻を {signed(was['tail'], 0)} → {signed(now['tail'], 0)} dB (長さ {note['reverb_seconds']} 秒)。歌っているあいだは引っ込める", "伴奏と同じ場所で歌っているように聞こえるように")
    add("圧縮", f"大きい声と小さい声の差を {note['squeeze']:.1f} dB まで縮めた (上限 {LIMITS['squeeze']:.0f} dB)。曲全体は {note['glue']:.1f} dB", "かけすぎないように、上限を決めて見張っている")
    if f.eased:
        add("コーラス", "、".join(f"{song.plan['sections'][k - 1]['label']} の{'アルト' if who == 'alto' else 'ソプラノ'} {signed(x, 0)} dB" for (k, who), x in f.eased.items()), "主役の旋律が埋もれていた")
    rows = []
    for i, r in sorted(why["lines"].items()):
        a, did = song.lines[i], []
        if abs(f.lifts[i]) >= 0.3:
            did.append(f"歌 {signed(f.lifts[i])} dB")
        if (who := r.get("hider")) in f.carve:
            did.append(f"{JA[who]}の中音域 −{lowered(f.carve[who][i]):.0f} dB")
        if did:
            rows.append({"at": round(a.start, 1), "end": round(a.end, 1), "clock": clock(a.start), "label": a.label, "text": a.text, "did": "、".join(did),
                         "why": f"{JA.get(r['hider'], '伴奏')}に隠れていた" if "hider" in r else f"まわりの行より {abs(r['level']):.1f} dB {'小さかった' if r['level'] < 0 else '大きかった'}"})
    last = got["rounds"][-1]
    return {"says": says, "lines": rows, "was": was, "now": now, "off": last["off"], "rounds": len(got["rounds"])}


# ── 置き場所と書き出し ───────────────────────────────────────────────────

def name_of(of: str) -> str:
    """AI ミックスを置くフォルダの名前。"""
    return f"{of}_ai"


def files_of(task: str, of: str) -> Dict[str, Path]:
    """聞く用・保存用のファイルの置き場所。もとの版の名前の後ろに _ai。tracks = トラックごとの WAV のフォルダ"""
    import make_song
    was = make_song.files_of(task, *make_song.named(of))["mix"]
    return {"mix": was.with_name(f"{was.stem}_ai.mp3"), "vocals": was.with_name(f"{was.stem}_ai_vocals.mp3"), "wav": was.with_name(f"{was.stem}_ai.wav"), "tracks": was.with_name(f"{was.stem}_ai_tracks")}


def moves_for(task: str, of: str, given: Optional[Path] = None, keep: bool = False) -> dict:
    """ミキサーで動かした内容。given = アプリが渡したファイル、keep = 前に混ぜたときのまま。どちらでもなければ空 (自動のまま)。
    歌い直したあとは、選んでいた候補がもう無いので、音量の分だけを引き継ぐ。"""
    path = HERE / "work" / task / name_of(of) / "mix.json"
    was = read(path) if path.exists() else {}
    moves = mix_desk.clean(read(given) if given else was.get("moves", {}) if keep else {})
    return moves if not moves["takes"] or was.get("sung") == sung_in(task, of) else {**moves, "takes": {}}


def latest(task: str) -> str:
    """いちばん新しくできた版 (伴奏を作り直した版は、できたときから同じ手順で仕上げてあるので除く)。"""
    import make_song
    made = [p.parent for p in (HERE / "work" / task).glob("song_v*/render.wav") if (kind := make_song.named(p.parent.name)) and not kind[3]]
    if not made:
        raise SystemExit(f"{task} には、できあがった歌がありません")
    return max(made, key=lambda p: (p / "render.wav").stat().st_mtime).name


def write_all(files: Dict[Path, np.ndarray]) -> None:
    import soundfile as sf
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda x: sf.write(x[0], x[1].T, SR, subtype="PCM_24"), files.items()))


def save(task: str, of: str, folder: Path, mix: np.ndarray, tracks: Dict[str, np.ndarray], got: dict) -> dict:
    song, base = got["song"], HERE / "work" / task / of
    folder.mkdir(parents=True, exist_ok=True)
    voices, bed = (sum(x for k, x in tracks.items() if k in group) for group in (mix_desk.VOICES, mix_desk.BAND))
    with ThreadPoolExecutor(3) as pool:
        written = pool.submit(write_all, {folder / "render.wav": mix, folder / "vocals.wav": voices, folder / "instrumental.wav": bed})
        now = pool.submit(ear.study, voices, bed, song.spans, song.f0)
        was = pool.submit(lambda: ear.study(ear.load(base / "vocals.wav"), ear.load(base / "instrumental.wav"), song.spans, song.f0))
        written.result()
        memo = memo_of(got, was.result(), now.result())
    f = got["faders"]
    put = lambda name, what: (folder / name).write_text(json.dumps(what, ensure_ascii=False, indent=1), encoding="utf-8")  # noqa: E731
    put("mix.json", {**{k: x for k, x in song.was.items() if k not in ("voice_minus_backing", "chorus_minus_lead")}, "out": folder.name, "of": of, "sung": sung_in(task, of), "moves": got["moves"], "lufs": got["note"]["lufs"], "note": got["note"], "rounds": got["rounds"],
                     "faders": {"level": round(f.level, 2), "shade": f.shade, "wide": f.wide, "space": f.space, "echo": f.echo, "eased": {f"{k} {who}": x for (k, who), x in f.eased.items()},
                                "lines": {a.id: {"lift": round(float(f.lifts[i]), 2), "tune": round(float(f.tune[i]), 1), **{k: round(float(x[i]), 2) for k, x in f.carve.items()}} for i, a in enumerate(song.lines)}}})
    if (base / "balance.json").exists():
        put("balance.json", {**read(base / "balance.json"), "lead_heard": [{"section": k, "label": song.plan["sections"][k - 1]["label"], "lead": share, "next": who} for k, (share, who) in got["front"].items()]})
    put("memo.json", memo)
    return memo


def export(task: str, of: str, tracks: Optional[Dict[str, np.ndarray]] = None) -> Dict[str, Path]:
    """できあがりを outputs/song_vocal/ に置く。もう一度混ぜ直すと、置き替わる (同じつまみなら、同じものが 1 分でできる)。
    歌を作り直したあとは、前の歌のものを、日付をつけて残す (歌そのものは、もう同じものができない)。"""
    import os
    import shutil
    import make_song
    made, out = HERE / "work" / task / name_of(of), files_of(task, of)
    out["mix"].parent.mkdir(parents=True, exist_ok=True)
    sung = (HERE / "work" / task / of / "render.wav").stat().st_mtime
    for path in (out["mix"], out["vocals"], out["wav"]):
        if path.exists() and path.stat().st_mtime < sung:
            make_song.keep_older(path)
    credit = make_song.singer_of(make_song.named(of)[2]).credit                            # 公開するときに要る表記を、ファイルにも残しておく

    def mp3(key: str, source: str) -> None:
        new = out[key].with_suffix(".new.mp3")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(made / source), "-c:a", "libmp3lame", "-b:a", "320k", "-metadata", f"comment={credit}", str(new)], check=True,
                       creationflags=make_song.NO_WINDOW if os.name == "nt" else 0)
        make_song.patiently(lambda: new.replace(out[key]))
    with ThreadPoolExecutor(3) as pool:
        for job in (pool.submit(mp3, "mix", "render.wav"), pool.submit(mp3, "vocals", "vocals.wav"), pool.submit(shutil.copyfile, made / "render.wav", out["wav"])):
            job.result()
    if out["tracks"].is_dir():                                                             # 前のつまみのときのトラックを残すと、曲と合わなくなる
        for old in out["tracks"].glob("[0-9][0-9]_*.wav"):
            old.unlink()
    if tracks:
        out["tracks"].mkdir(exist_ok=True)
        write_all({out["tracks"] / f"{k:02d}_{mix_desk.TRACKS[name]}.wav": x for k, (name, x) in enumerate(tracks.items(), 1)})
        (out["tracks"] / "読んでください.txt").write_text(
            "AI ミックスの、トラックごとの音です (WAV、48 kHz・24 bit)。\r\n\r\n"
            "DAW (REAPER・Cubase・Studio One・Audacity など) で、全部のファイルを 0 秒の位置に 1 本ずつ並べ、音量を 0 dB のまま鳴らすと、AI ミックスと同じ曲になります。"
            f"テンポは {read(V3 / f'cs_{task}' / 'plan.json')['tempo']:.2f} BPM です。\r\n音量やつなぎ方を手で直したいときは、ここから始めてください。\r\n", encoding="utf-8-sig")
    elif out["tracks"].is_dir():
        (out["tracks"] / "読んでください.txt").unlink(missing_ok=True)
        if not any(out["tracks"].iterdir()):
            out["tracks"].rmdir()
    return out


def checked(task: str, name: str) -> dict:
    """合格線 (check_song.py) で確かめて、check.json を残す。"""
    from check_song import check
    got = check(task, name)
    (HERE / "work" / task / name / "check.json").write_text(json.dumps(got, ensure_ascii=False, indent=1), encoding="utf-8")
    return got


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--of", default="", help="歌とコーラスを借りる版 (song_v6_pro など)。省くと、いちばん新しくできた版")
    ap.add_argument("--moves", type=Path, help="ミキサーで動かした内容の JSON (形は mix_desk.py)。アプリの「この内容で仕上げる」が渡す")
    ap.add_argument("--keep", action="store_true", help="前に混ぜたときに、ミキサーで動かした内容のまま (初めてなら、自動のまま)")
    ap.add_argument("--set", nargs="*", default=[], metavar="つまみ=dB", help="曲を通した音量だけを、ここで動かす。" + "・".join(KNOBS) + " (例: 歌=+1 響き=-2)。旋律 = 歌と同じ旋律を弾いている楽器")
    ap.add_argument("--tracks", action="store_true", help="トラックごとの WAV も書き出す (DAW に並べるとき)。4 分の曲で 1 GB ほど")
    ap.add_argument("--try", dest="trial", default="", metavar="名前", help="試しに作る。work/<曲>/<名前>/ に置くだけで、書き出しも検査もしない")
    a = ap.parse_args()
    began, of = time.time(), a.of or latest(a.task)
    try:
        moves = moves_for(a.task, of, a.moves, a.keep)
        for name, db in (x.split("=") for x in a.set):
            for key in KNOBS[name]:
                moves["tracks"][key] = {**moves["tracks"].get(key, {}), "gain": db}
        moves = mix_desk.clean(moves)
    except mix_desk.Bad as problem:
        raise SystemExit(str(problem)) from None
    except (KeyError, ValueError):
        raise SystemExit(f"--set は「歌=+1」のように書いてください。使えるつまみ: {'・'.join(KNOBS)}") from None

    def say(text: str, share: Optional[int] = None) -> None:
        print(f"  {time.time() - began:5.1f} 秒  " + (f"{share:3d} %  " if share is not None else "       ") + text, flush=True)
    folder = HERE / "work" / a.task / (a.trial or name_of(of))
    mix, tracks, got = engineer(a.task, of, moves, say)
    memo = save(a.task, of, folder, mix, tracks, got)
    if not a.trial:
        say("書き出して、できを確かめています", 84)
        with ThreadPoolExecutor(2) as pool:
            out, check = pool.submit(export, a.task, of, tracks if a.tracks else None), pool.submit(checked, a.task, folder.name)
            out, check = out.result(), check.result()
        say("ミキサーで聴くための音を置いています", 94)
        set_desk(folder, a.task, of, tracks, got)
    say("できました", 100)
    print("                " + "".join(f"{k:>15s}" for k in memo["now"]))
    for name in ("was", "now"):
        print(f"  {'もと' if name == 'was' else 'AIミックス':<8s}" + "".join(f"{x:15.2f}" for x in memo[name].values()))
    for x in memo["says"]:
        print(f"  {x['what']}: {x['did']}。{x['why']}")
    for x in memo["lines"]:
        print(f"  {x['clock']} {x['label']}: {x['why']} → {x['did']}")
    if not a.trial:
        for r in check["checks"]:
            print(f"  {'合格' if r['ok'] else '要確認'}  {r['title']}: {r['said']}")
        print(*(p for k, p in out.items() if k != "tracks" or a.tracks), sep="\n")


if __name__ == "__main__":
    main()
