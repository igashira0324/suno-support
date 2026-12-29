"""混ぜた曲を数字で聴く「耳」。AI ミックス (mix_engineer.py) が、混ぜる前の計画と、混ぜたあとの確かめに使う。CPU だけ、1 曲 5 秒ほど。

    server/venv mix_ear.py フォルダ [フォルダ …]      フォルダには vocals.wav・instrumental.wav がある (分けた手本の曲でも、自分の版でもよい)

測るもの (どれも、歌っているあいだだけ)
  level   歌 − 伴奏。聞こえの重み (A 特性)。低音の多い曲と少ない曲を、同じ物差しで比べられる
  clear   歌の言葉が、伴奏に隠れずに届く割合 (0〜1)。音声明瞭度指数 (SII、ANSI S3.5) と同じ数え方: 1/3 オクターブごとに、歌が伴奏より 15 dB 大きければ 1、15 dB 小さければ 0。言葉に大切な帯ほど重く数える
  ride    フレーズごとの level のばらつき (標準偏差 dB)。大きいと、歌が前に出たり引っ込んだりする
  unison  伴奏が、歌と同じ高さの音を、ほかの高さより何 dB 強く鳴らしているか。大きいと、カラオケのガイドメロディーのように聞こえる
  width   左右の広がり ÷ まん中 (dB)
  tail    歌い終わって 0.25〜0.5 秒後の響き。歌っていたときからの落ち方 (dB)
  bright  5〜11 kHz の割合 (dB)。歌と伴奏。shade はその差 (マイナスなら、歌だけがくすんでいる)
"""
from __future__ import annotations

import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
SR, SIZE, HOP = 48000, 4096, 960                                                          # 20 ms ごと
RATE = SR / HOP
# 音声明瞭度指数の 1/3 オクターブ帯 (中心 Hz) と、その帯の大切さ (ANSI S3.5-1997 の表 3)
THIRD = np.array([160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000.0])
MATTER = np.array([.0083, .0095, .0150, .0289, .0440, .0578, .0653, .0711, .0818, .0844, .0882, .0898, .0868, .0844, .0771, .0527, .0364, .0185])
EDGES = np.array([60, 142, *(THIRD * 2 ** (1 / 6)), 11300, 16000.0])                       # 60〜142、18 帯、〜11.3 k、〜16 k
WORD = slice(1, 19)                                                                       # EDGES の帯のうち、THIRD に当たる所
RESIDUE = 15.0                                                                            # 手本の曲を分けたときの残りかすを、フレーズに数えない (いつもより、これだけ小さい dB)
Span = Tuple[float, float]


def db(x) -> np.ndarray:
    return 10 * np.log10(np.maximum(x, 1e-14))


def weight_a(f: np.ndarray) -> np.ndarray:
    """A 特性 (倍率、パワー)。"""
    f2 = np.maximum(f, 1.0) ** 2
    g = 12194.0 ** 2 * f2 ** 2 / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194.0 ** 2))
    return (g * 1.2589) ** 2


class Heard(NamedTuple):
    """1 つの音の、20 ms ごとの大きさ (パワー)。"""
    bands: np.ndarray                                                                     # (時刻, 帯) 左右の合計
    side: np.ndarray                                                                      # (時刻,) 160 Hz より上の、左右の広がりの成分
    mid: np.ndarray
    loud: np.ndarray                                                                      # (時刻,) 聞こえの重みをつけた大きさ

    def __add__(self, other: "Heard") -> "Heard":                                          # 別々に鳴る音の和 (位相は関係ないとみる)
        return Heard(*(a + b for a, b in zip(self, other)))

    __radd__ = lambda self, zero: self                                                     # sum() 用


def listen(y: np.ndarray, sr: int = SR) -> Heard:
    """y = (2, n)。sr = 24000 なら、11 kHz より上を除いて同じ値になる (半分の時間で済む)。"""
    size, hop = SIZE * sr // SR, HOP * sr // SR
    n = max(1, (y.shape[1] - size) // hop + 1)
    f, win = np.fft.rfftfreq(size, 1 / sr), np.hanning(size).astype(np.float32)
    edge, a = np.searchsorted(f, EDGES), weight_a(f) * (SR / sr) ** 2
    y = np.pad(y, ((0, 0), (0, max(0, size - y.shape[1]))))
    mid, side = ((y[0] + s * y[1]) / 2 for s in (1, -1))
    bands, loud, wide = np.zeros((n, len(EDGES) - 1)), np.zeros(n), np.zeros((2, n))
    low = np.searchsorted(f, 160)
    for k, x in enumerate((mid, side)):
        see = np.lib.stride_tricks.sliding_window_view(x, size)[::hop]
        for i in range(0, n, 1024):
            P = np.abs(np.fft.rfft(see[i:i + 1024] * win, axis=1)) ** 2 * 2                # L² + R² = 2 (M² + S²)
            total = np.concatenate([np.zeros((len(P), 1)), np.cumsum(P, 1)], 1)
            bands[i:i + 1024] += total[:, edge[1:]] - total[:, edge[:-1]]
            loud[i:i + 1024] += P @ a
            wide[k, i:i + 1024] = P[:, low:].sum(1)
    return Heard(bands, wide[1], wide[0], loud)


def hear_all(sounds: Dict[str, np.ndarray], sr: int = SR, hands: int = 3) -> Dict[str, Heard]:
    with ThreadPoolExecutor(hands) as pool:
        return dict(zip(sounds, pool.map(lambda y: listen(y, sr), sounds.values())))


def frames(spans: Sequence[Span], n: int) -> np.ndarray:
    """spans (秒) のあいだは真。窓のまん中の時刻で決める。"""
    on, late = np.zeros(n, bool), SIZE / 2 / SR
    for a, b in spans:
        on[max(0, int(np.ceil((a - late) * RATE))):max(0, int((b - late) * RATE) + 1)] = True
    return on


def singing(voice: Heard, spans: Sequence[Span]) -> np.ndarray:
    """歌っている時刻。spans のうち、声の大きさが、いつもの 24 dB 下より上の所。"""
    on, level = frames(spans, len(voice.loud)), db(voice.loud)
    return on & (level > np.percentile(level[on], 90) - 24) if on.any() else on


def clear(voice: Heard, backing: Heard) -> np.ndarray:
    """時刻ごとの、言葉の届く割合 (0〜1)。"""
    gap = db(voice.bands[:, WORD]) - db(backing.bands[:, WORD])
    return np.clip((gap + 15) / 30, 0, 1) @ MATTER / MATTER.sum()


def level(voice: Heard, backing: Heard, on: np.ndarray) -> float:
    return float(db(voice.loud[on].mean()) - db(backing.loud[on].mean())) if on.any() else 0.0


def width(x: Heard, on: Optional[np.ndarray] = None) -> float:
    on = slice(None) if on is None else on
    return float(db(x.side[on].sum()) - db(x.mid[on].sum()))


def bright(x: Heard, on: Optional[np.ndarray] = None) -> float:
    """5〜11 kHz の、160 Hz〜11 kHz に対する割合 (dB)。"""
    P = x.bands[slice(None) if on is None else on].sum(0)
    return float(db(P[16:20].sum()) - db(P[1:20].sum()))


def tail(voice: Heard, spans: Sequence[Span], rest: float = 0.6) -> Tuple[float, int]:
    """歌い終わりの響き。次の歌い出しまで rest 秒より長く空く所だけで測る。(中央の値 dB, 測った所の数)"""
    level_, fall = db(voice.loud), []
    for (a, b), (c, _) in zip(spans, [*spans[1:], (1e9, 1e9)]):
        i = int((b - SIZE / 2 / SR) * RATE)
        if c - b >= rest and b - a > 0.25 and i > 15 and i + int(0.5 * RATE) < len(level_):
            fall.append(db(voice.loud[i + int(0.25 * RATE):i + int(0.5 * RATE)].mean()) - level_[max(0, i - 15):i].max())
    return (float(np.median(fall)), len(fall)) if fall else (float("nan"), 0)


def doubling(backing: np.ndarray, f0: np.ndarray, on: np.ndarray, sr: int = SR, rate: float = 100.0, every: int = 6) -> np.ndarray:
    """時刻ごとの unison (20 ms ごとの列。歌っていない所と、測らない所は NaN)。backing = (2, n)、f0 = 歌の高さ (Hz、1 秒に rate 個)。"""
    size, hop, out = SIZE * sr // SR, HOP * sr // SR, np.full(len(on), np.nan)
    x, win, step = backing.mean(0), np.hanning(size).astype(np.float32), sr / (size * 4)
    at = np.flatnonzero(on)[::every]
    at = at[at * hop + size <= len(x)]
    hz = f0[np.minimum(len(f0) - 1, ((at / RATE + SIZE / 2 / SR) * rate).astype(int))]
    at, hz = at[hz > 0], hz[hz > 0]
    shift = 2 ** (np.array([0, -6, -1, 1, 6]) / 12)
    for i in range(0, len(at), 256):
        k = at[i:i + 256]
        P = np.abs(np.fft.rfft(x[k[:, None] * hop + np.arange(size)] * win, size * 4, axis=1)) ** 2
        want = hz[i:i + 256, None, None] * np.array([1, 2, 3])[None, :, None] * shift             # (時刻, 倍音, ずらし)
        lo, hi = np.ceil(want * 2 ** (-0.4 / 12) / step).astype(int), np.ceil(want * 2 ** (0.4 / 12) / step).astype(int)
        most = int((hi - lo).max()) + 1
        bins = np.minimum(lo[..., None] + np.arange(most), np.minimum(hi, P.shape[1] - 1)[..., None])
        peak = db(P[np.arange(len(k))[:, None, None, None], bins].max(-1)).mean(1)                 # 倍音の平均
        out[k] = peak[:, 0] - peak[:, 1:].mean(1)
    return out


def unison(backing: np.ndarray, f0: np.ndarray, on: np.ndarray, sr: int = SR) -> float:
    got = doubling(backing, f0, on, sr)
    return float(np.nanmean(got)) if np.isfinite(got).any() else 0.0


def runs(f0: np.ndarray, rate: float = 100.0, gap: float = 0.35, least: float = 0.4) -> List[Span]:
    """声の高さの列から、ひと続きのフレーズ。gap 秒より短い切れ目はつなぐ。"""
    voiced = np.flatnonzero(f0 > 0)
    if not len(voiced):
        return []
    cut = np.flatnonzero(np.diff(voiced) > gap * rate)
    return [(a / rate, (b + 1) / rate) for a, b in zip(voiced[np.r_[0, cut + 1]], voiced[np.r_[cut, len(voiced) - 1]]) if b - a >= least * rate]


def study(voice: np.ndarray, backing: np.ndarray, spans: Sequence[Span], f0: Optional[np.ndarray] = None, known: Optional[Dict[str, Heard]] = None, sr: int = SR) -> dict:
    """1 曲ぶんの数字。voice・backing = (2, n)、spans = フレーズごとの (始まり, 終わり)。"""
    got = known or hear_all({"voice": voice, "backing": backing}, sr)
    v, b = got["voice"], got["backing"]
    n = min(len(v.loud), len(b.loud))
    v, b = (Heard(*(x[:n] for x in h)) for h in (v, b))
    on, sure = singing(v, spans), clear(v, b)
    each = [m for m in (on & frames([s], n) for s in spans) if m.sum() >= 0.3 * RATE]
    if not each:
        return {}
    levels, shares = np.array([level(v, b, m) for m in each]), np.array([float(sure[m].mean()) for m in each])
    real = levels > np.median(levels) - RESIDUE
    levels, shares = levels[real], shares[real]
    P = lambda x: x.bands[on].sum(0)  # noqa: E731
    out = {"level": level(v, b, on), "full": float(db(P(v).sum()) - db(P(b).sum())), "words": float(db(P(v)[9:16].sum()) - db(P(b)[9:16].sum())),
           "clear": float(sure[on].mean()), "clear_low": float(np.percentile(shares, 10)), "ride": float(np.std(levels)), "ride_worst": float(np.min(levels) - np.median(levels)),
           "voice_width": width(v, on), "backing_width": width(b, on), "tail": tail(v, spans)[0], "voice_bright": bright(v, on), "backing_bright": bright(b, on)}
    out["shade"] = out["voice_bright"] - out["backing_bright"]
    if f0 is not None:
        out["unison"] = unison(backing, f0, on, sr)
    return {k: round(float(x), 2) for k, x in out.items()}


def load(path) -> np.ndarray:
    import soundfile as sf
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    y = y.T if y.shape[1] > 1 else np.repeat(y.T, 2, 0)
    if sr != SR:
        import librosa
        y = librosa.resample(y, orig_sr=sr, target_sr=SR, res_type="soxr_hq")
    return np.ascontiguousarray(y[:2])


def main() -> None:
    rows = []
    for folder in map(Path, sys.argv[1:]):
        with ThreadPoolExecutor(2) as pool:
            v, b = pool.map(load, (folder / "vocals.wav", folder / "instrumental.wav"))
        n = min(v.shape[1], b.shape[1])
        f0 = np.load(folder / "vocals.f0.npy")
        got = study(v[:, :n], b[:, :n], runs(f0), f0)
        if not got:
            print(f"{folder.name}: 歌がありません")
            continue
        rows.append((folder.name, got))
        if len(rows) == 1:
            print(f"{'':12s}" + "".join(f"{k:>13s}" for k in rows[0][1]))
        print(f"{folder.name[:12]:12s}" + "".join(f"{x:13.2f}" for x in rows[-1][1].values()), flush=True)
    if len(rows) > 2:
        for name, q in (("10 %", 10), ("中央", 50), ("90 %", 90)):
            print(f"{name:11s}" + "".join(f"{np.nanpercentile([r[k] for _, r in rows], q):13.2f}" for k in rows[0][1]))


if __name__ == "__main__":
    main()
