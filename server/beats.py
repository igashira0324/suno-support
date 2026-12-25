"""曲のテンポと拍。

librosa.beat.beat_track をやめた理由 (2026-12-23、手元の 35 曲で確認):

- 1 拍の長さを整数のフレームへ丸めるので、テンポが最大 2.5% ずれる (133.0 BPM の曲を 136.0 と出す)。
  この値を ACE-Step に渡すと、20 秒の区間の終わりで歌が 0.45 秒ずれる。
- 静かな区間で実際の拍から離れていき、1 拍落とす。半分以上の曲で起きていた。落とすと後ろの小節の頭が全部ずれる。
- 曲によってはテンポそのものを取り違える (147 BPM を 117.5、189 BPM を 123)。

ここでは曲全体の立ち上がりの周期からテンポを決め、一定のテンポの格子からのずれだけを追う。拍を数え落とすことは無い。
曲の途中でテンポが大きく変わる曲は苦手で、clear (拍のはっきりしている度合い) が下がる。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import numpy as np

logger = logging.getLogger("SunoArchitect.Beats")

RATE = 22050
HOP = 256                         # 立ち上がりを見る細かさ (12 ミリ秒)
LOW_MELS = 6                      # メル 128 帯のうち、キックとベースのある約 160 Hz 以下
SLOWEST, FASTEST = 55.0, 215.0
USUAL_TEMPO = 120.0               # 周期の強さが同じくらいのテンポどうしなら、これに近い方を選ぶ
BLOCK_SECONDS = 24.0              # テンポはこの長さの区間ごとに見て足し合わせる (途中で少し揺れる曲のため)
STEPS = 48                        # 1 拍を何等分して、格子からのずれを追うか
REACH = 8                         # 前後何拍の立ち上がりを合わせて見るか
MOVE_COST = 0.15                  # ずれを 1/48 拍動かすことの罰
MIN_CLEAR = 1.7                   # 拍の位置の立ち上がりが平均の何倍か。これ未満は拍の無い音とみる (雑音で 1.3〜1.6、曲で 2.2〜6)


@dataclass(frozen=True)
class Pulse:
    tempo: float                  # BPM
    beats: np.ndarray             # 曲の頭から終わりまでの拍の時刻 (秒)。拍の聞こえない所も同じ間隔で続ける
    clear: float                  # 拍のはっきりしている度合い (手元の曲で 2.2〜6)


def onsets(y: np.ndarray, sr: int = RATE) -> np.ndarray:
    """音の立ち上がりの強さ (HOP ごと)。静かな区間の拍も、大きい区間と同じ重さになるように整える。

    低音の立ち上がりを別に足す。全帯域の平均だけだと、裏拍のハイハットがキックより強く出て、拍を半拍ずれて取ることがある。
    """
    import librosa
    from scipy.ndimage import uniform_filter1d
    width = max(3, int(8 * sr / HOP))

    def even(raw: np.ndarray) -> np.ndarray:
        mean = uniform_filter1d(raw, width)
        spread = np.sqrt(np.maximum(0.0, uniform_filter1d(raw ** 2, width) - mean ** 2))
        return np.maximum(0.0, raw - mean) / (spread + 0.1 * raw.std() + 1e-9)

    low, rest = librosa.onset.onset_strength_multi(y=y, sr=sr, hop_length=HOP, channels=[0, LOW_MELS, 128])
    return even(rest) + 0.5 * even(low)


def _alignment(blocks: np.ndarray, fps: float, tempos: np.ndarray) -> np.ndarray:
    """テンポごとに、立ち上がりがその拍・8 分・16 分の周期にどれだけ並ぶか。"""
    t = np.arange(blocks.shape[1]) / fps
    total = np.zeros(len(tempos))
    for harmonic, weight in ((1, 1.0), (2, 0.5), (4, 0.25)):
        waves = np.exp(-2j * np.pi * np.outer(tempos / 60.0 * harmonic, t)).astype(np.complex64)
        total += weight * np.abs(waves @ blocks.T).sum(1)
    return total


def find_tempo(onset: np.ndarray, fps: float) -> float:
    size = min(len(onset), int(BLOCK_SECONDS * fps))
    starts = range(0, len(onset) - size + 1, max(1, size // 2))
    blocks = (np.stack([onset[at:at + size] for at in starts]) * np.hanning(size)).astype(np.float32)
    coarse = np.exp(np.linspace(np.log(SLOWEST), np.log(FASTEST), 1400))
    near_usual = np.exp(-0.5 * np.log2(coarse / USUAL_TEMPO) ** 2)
    best = float(coarse[int(np.argmax(_alignment(blocks, fps, coarse) * near_usual))])
    fine = best * np.linspace(0.995, 1.005, 101)
    return float(fine[int(np.argmax(_alignment(blocks, fps, fine)))])


def one_octave(onset: np.ndarray, fps: float, tempo: float, duration: float) -> float:
    """8 分音符や 2 拍を 1 拍と数えていたら、70〜170 BPM の範囲で普通の数え方に直す。

    140 より速いときは、1 拍おきに強弱がはっきり付いていれば 8 分音符とみなす。
    """
    if tempo < 70.0:
        return tempo * 2
    if tempo > 170.0:
        return tempo / 2
    if tempo > 140.0:
        beats, _ = lay_grid(onset, fps, tempo, duration)
        at = np.clip((beats * fps).round().astype(int), 0, len(onset) - 1)
        hit = np.array([onset[max(0, k - 2):k + 3].max() for k in at])
        strong, weak = sorted((float(hit[::2].mean()), float(hit[1::2].mean())), reverse=True)
        if strong > 1.3 * weak:
            return tempo / 2
    return tempo


def lay_grid(onset: np.ndarray, fps: float, tempo: float, duration: float) -> tuple:
    """曲の頭から終わりまでの拍の時刻と、はっきりしている度合い。"""
    from scipy.ndimage import convolve1d, gaussian_filter1d
    period = 60.0 / tempo
    smooth = gaussian_filter1d(onset, 0.018 * fps)
    count = int(np.ceil(duration / period)) + 1
    times = (np.arange(count * STEPS) / STEPS) * period
    comb = np.interp(times * fps, np.arange(len(smooth)), smooth, right=0.0).reshape(count, STEPS)
    around = np.hanning(2 * REACH + 3)[1:-1]
    comb = convolve1d(comb, around / around.sum(), axis=0, mode="nearest")
    comb /= comb.mean() + 1e-9

    moves = np.arange(-2, 3)                                                # 1 拍で動けるのは 2/48 拍まで
    best, back = comb[0].copy(), []
    for n in range(1, count):
        reach = np.stack([np.roll(best, m) - MOVE_COST * abs(m) for m in moves])
        choice = np.argmax(reach, axis=0)
        back.append(choice)
        best = reach[choice, np.arange(STEPS)] + comb[n]
    path = [int(np.argmax(best))]
    for choice in reversed(back):
        path.append(path[-1] - int(moves[choice[path[-1] % STEPS]]))        # 一周しても戻さない: 拍の番号とずれが食い違わない
    shift = np.array(path[::-1])
    clear = float(np.mean(comb[np.arange(count), shift % STEPS]))
    beats = (np.arange(count) + (shift - STEPS * (shift[0] // STEPS)) / STEPS) * period
    lead = int(np.floor(beats[0] / period + 0.25))
    beats = np.concatenate([beats[0] - period * np.arange(lead, 0, -1), beats])
    return beats[beats <= duration + 0.25 * period], clear


def swings(y: np.ndarray, beats: np.ndarray, sr: int = RATE) -> bool:
    """はねるリズム (シャッフル、3 連) か。裏拍の音が、拍の 1/2 でなく 2/3 に集まっている曲。

    手元の 30 曲 (はねない) では、2/3 の強さは 1/2 の 0.05〜0.97 倍。作ったシャッフルの曲では、1/2 には何も無い (2026-12-25)。
    """
    from scipy.ndimage import gaussian_filter1d
    onset, fps = gaussian_filter1d(onsets(y, sr), 1.0), sr / HOP
    at = beats[:-1, None] + np.diff(beats)[:, None] * np.arange(24) / 24
    around = np.interp(at * fps, np.arange(len(onset)), onset).mean(0)
    quarter, half, late, dotted = (around[a:b].max() for a, b in ((5, 8), (11, 14), (15, 18), (18, 20)))
    return bool(late > around.mean() and late > 2 * max(quarter, half) and late > 1.5 * dotted)


def track(y: np.ndarray, sr: int = RATE) -> Optional[Pulse]:
    """モノラルの音声からテンポと拍を取る。拍の無い音・短すぎる音なら None。"""
    duration = len(y) / sr
    if duration < 4.0 or float(np.abs(y).max(initial=0.0)) < 1e-4:
        return None
    onset, fps = onsets(y, sr), sr / HOP
    tempo = one_octave(onset, fps, find_tempo(onset, fps), duration)
    beats, clear = lay_grid(onset, fps, tempo, duration)
    if len(beats) < 8 or clear < MIN_CLEAR:
        return None
    return Pulse(60.0 * (len(beats) - 1) / float(beats[-1] - beats[0]), beats, clear)


def tempo_of(y: np.ndarray, sr: int = RATE) -> Optional[float]:
    """テンポ (BPM) だけが要るとき。取れなければ None。"""
    try:
        pulse = track(y, sr)
    except Exception as exc:  # noqa: BLE001 - テンポが分からないだけなら、呼び出し側の処理は続けられる
        logger.warning(f"Tempo detection failed: {exc}")
        return None
    return pulse.tempo if pulse else None
