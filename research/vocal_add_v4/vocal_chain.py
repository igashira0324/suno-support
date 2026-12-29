"""歌の音作り (プロの録音で普通に掛ける処理だけ)。声の高さ・言葉・歌い回しには触らない。

    lead, back = chain(voice, tempo, density=…, air=…)      # back = 後ろに足す響き (山びこ)

1. 100 Hz より下を切り、こもる帯を少し下げる。母音の高い成分 (4.5〜16 kHz) が、手元の Suno の 2 曲の歌より薄ければ、足りないぶんの半分を足す (+4 dB まで)。逆に多すぎれば下げる
2. 2 段の圧縮: 速い 1 段で飛び出しを押さえ、遅い 1 段で小声と大声の差を縮める (density = 0〜1)
3. さ行の刺さり (5.5〜10 kHz) が、声のほかの帯より飛び出した瞬間だけ下げる
4. 曲のテンポに合わせた薄い山びこ (付点 8 分)。歌っているあいだは引っ込める
ひずみ (サチュレーション) や音程の効果は入れない。「ジー」という雑音や、無理やりな効果に聞こえたことがあるため。
"""
from __future__ import annotations

import numpy as np

SR = 48000


def envelope(x: np.ndarray, attack: float, release: float, hop: int = 24) -> np.ndarray:
    """音の大きさ (dB)。上がるときは attack 秒、下がるときは release 秒でついていく。hop サンプルごと。"""
    n = x.shape[-1] // hop
    p = np.sqrt((x[..., :n * hop].reshape(*x.shape[:-1], n, hop) ** 2).mean(-1))
    p = p.max(0) if p.ndim == 2 else p
    db = 20 * np.log10(p + 1e-6)
    up, down = np.exp(-hop / SR / attack), np.exp(-hop / SR / release)
    out, y = np.empty(n), -120.0
    for i, v in enumerate(db.tolist()):
        k = up if v > y else down
        y = k * y + (1 - k) * v
        out[i] = y
    return out


def squeeze(x: np.ndarray, key: np.ndarray, line: float, ratio: float, attack: float, release: float, knee: float = 6.0, most: float = 12.0) -> tuple:
    """key の大きさが line (dB) を超えたぶんを 1/ratio に縮める。(縮めた音, 下げた量 dB)"""
    hop = 24
    over = envelope(key, attack, release, hop) - line
    soft = np.where(over < -knee / 2, 0, np.where(over > knee / 2, over, (over + knee / 2) ** 2 / (2 * knee)))
    cut = np.minimum(most, soft * (1 - 1 / ratio))
    gain = np.interp(np.arange(x.shape[-1]), (np.arange(len(cut)) + 0.5) * hop, 10 ** (-cut / 20)).astype(np.float32)
    return x * gain, cut


HIGH = np.array([5000, 6300, 8000, 10000, 12500, 16000.0])
SHINE = np.array([-22.0, -27.5, -26.5, -26.0, -31.5, -41.5])                              # 母音の所の、200〜1200 Hz に対する大きさ (dB)。Suno の 2 曲の平均


def shine(x: np.ndarray, share: float = 0.5, most: float = 4.0) -> tuple:
    """母音の高い成分を、足りないぶんだけ足す。"""
    from scipy.signal import fftconvolve, firwin2
    y, size = x.mean(0), 4096
    at = np.arange(0, len(y) - size, 4800)
    P = np.abs(np.fft.rfft(y[at[:, None] + np.arange(size)] * np.hanning(size), axis=1)) ** 2
    f = np.fft.rfftfreq(size, 1 / SR)
    total = P[:, f > 100].sum(1)
    on = total > np.percentile(total, 95) * 10 ** -2.2
    top = P[:, f > 5000].sum(1) / np.maximum(total, 1e-12)
    P = P[on & (top < np.percentile(top[on], 60))].mean(0)                                # 子音 (高い帯が強い所) を除く
    now = np.array([10 * np.log10(P[(f >= c / 2 ** (1 / 6)) & (f < c * 2 ** (1 / 6))].sum() / P[(f > 200) & (f < 1200)].sum() + 1e-12) for c in HIGH])
    lack = SHINE - now
    gain = np.where(lack > 0, np.minimum(lack * share, most), np.maximum((lack + 2) * 0.8, -8.0) * (lack < -2))      # 多すぎるとき (Flash の声の「シー」) は下げる
    gain = np.convolve(np.pad(gain, 1, "edge"), [0.25, 0.5, 0.25], "valid")
    grid = np.r_[0, 3200, 4000, HIGH, SR / 2]
    fir = firwin2(1025, grid, 10 ** (np.r_[0, 0, gain[0] / 2, gain, gain[-1]] / 20), fs=SR)
    return np.stack([fftconvolve(ch, fir, "same") for ch in x]).astype(np.float32), [round(float(g), 1) for g in gain]


def chain(voice: np.ndarray, tempo: float, density: float = 0.7, air: float = 0.0, echo: float = 0.10, bright: float = 4.0) -> tuple:
    """voice = (2, n)。(音作りした声, 山びこ, 下げた量の記録)"""
    from pedalboard import Delay, HighpassFilter, HighShelfFilter, LowpassFilter, PeakFilter, Pedalboard
    loud = lambda x: float(np.sqrt((x[:, np.abs(x).max(0) > 0.05 * np.abs(x).max()] ** 2).mean()))  # noqa: E731
    level = loud(voice)
    x = Pedalboard([HighpassFilter(100), PeakFilter(280, -1.5, 0.9), PeakFilter(3200, 1.0, 0.7), HighShelfFilter(11000, air)])(voice.astype(np.float32), SR)
    said = {}
    if bright > 0:                                                                        # 0 なら、明るさは呼ぶ側 (mix_engineer.py) が決める
        x, said["shine"] = shine(x, most=bright)
    middle = float(np.percentile((lambda e: e[e > e.max() - 30])(envelope(x, 0.01, 0.08)), 50))              # 歌っているときの、ふだんの大きさ
    if density > 0:
        x, cut = squeeze(x, x, middle - 1.0, 1 + 3 * density, 0.004, 0.07)                                  # 速い段
        said["fast"] = round(float(np.percentile(cut, 95)), 1)
        x, cut = squeeze(x, x, middle - 8.0, 1 + 1.0 * density, 0.03, 0.35)                                   # 遅い段
        said["slow"] = round(float(np.percentile(cut, 95)), 1)
    hiss = Pedalboard([HighpassFilter(5500), LowpassFilter(10000)])(x, SR)
    rest = envelope(x, 0.002, 0.05)
    top = envelope(hiss, 0.001, 0.04)
    sung = rest > rest.max() - 30
    usual = float(np.percentile((top - rest)[sung], 80))                                                  # 5.5〜10 kHz が、声全体より飛び出す所
    over = np.clip(top - rest - usual, 0, 8) * 0.7 * sung
    gain = np.interp(np.arange(x.shape[1]), (np.arange(len(over)) + 0.5) * 24, 1 - 10 ** (-over / 20)).astype(np.float32)
    x = x - hiss * gain
    said["ess"] = round(float(np.percentile(over[sung], 98)), 1)
    x = x * np.float32(level / loud(x))
    back = np.zeros_like(x)
    if echo > 0:
        beat = 60.0 / tempo * (0.75 if tempo < 150 else 1.5)
        wet = Pedalboard([HighpassFilter(350), LowpassFilter(4200), Delay(delay_seconds=beat, feedback=0.22, mix=1.0)])(x, SR)
        duck = np.interp(np.arange(x.shape[1]), (np.arange(len(rest)) + 0.5) * 24, np.where(envelope(x, 0.01, 0.25) > middle - 14, 0.45, 1.0)).astype(np.float32)
        back = wet * duck * np.float32(echo * loud(x) / max(1e-9, loud(wet)))
    return x.astype(np.float32), back.astype(np.float32), said
