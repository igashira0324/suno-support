"""曲のテンポと拍。

librosa.beat.beat_track をやめた理由 (2026-12-23、手元の 35 曲で確認):

- 1 拍の長さを整数のフレームへ丸めるので、テンポが最大 2.5% ずれる (133.0 BPM の曲を 136.0 と出す)。
  この値を ACE-Step に渡すと、20 秒の区間の終わりで歌が 0.45 秒ずれる。
- 静かな区間で実際の拍から離れていき、1 拍落とす。半分以上の曲で起きていた。落とすと後ろの小節の頭が全部ずれる。
- 曲によってはテンポそのものを取り違える (147 BPM を 117.5、189 BPM を 123)。

ここでは曲全体の立ち上がりの周期からテンポを決め、一定のテンポの格子からのずれだけを追う。拍を数え落とすことは無い。
裏拍を強く弾く所 (8 分の食い) で、追っている位置が半拍ずれることがある。テンポが一定の曲なら、1 つの位置にそろえ直す (one_phase、2026-12-27)。
曲の途中でテンポが大きく変わる曲は苦手で、clear (拍のはっきりしている度合い) が下がる。歌付与では、そういう曲を見分けて、採譜の拍を使う
(lead_placement.map_of、2026-12-28)。smoothed は、そのときに 20 ms 刻みの拍をならすもの。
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
STRETCH = 16                      # 同じ速さがこれだけ (拍) 続いた所を、ひと続きとみる
STEADY = 0.8                      # 曲のこれだけが同じ速さの続きなら、テンポは一定とみる
MIN_CLEAR = 1.7                   # 拍の位置の立ち上がりが平均の何倍か。これ未満は拍の無い音とみる (雑音で 1.3〜1.6、曲で 2.2〜6)


@dataclass(frozen=True)
class Pulse:
    tempo: float                  # BPM
    beats: np.ndarray             # 曲の頭から終わりまでの拍の時刻 (秒)。拍の聞こえない所も同じ間隔で続ける
    clear: float                  # 拍のはっきりしている度合い (手元の曲で 2.2〜6)


def onsets(y: np.ndarray, sr: int = RATE, parts: bool = False):
    """音の立ち上がりの強さ (HOP ごと)。静かな区間の拍も、大きい区間と同じ重さになるように整える。parts なら (全体, 低音だけ)。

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
    whole = even(rest) + 0.5 * even(low)
    return (whole, even(low)) if parts else whole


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


def stretches(shift: np.ndarray) -> tuple:
    """拍の位置のずれ (1/48 拍) を、同じ速さで続く所に分ける。(いちばん多い速さ, [(始め, 終わり, その速さの線からの離れ), …])"""
    n = np.arange(len(shift))
    if len(shift) < 4 * STRETCH:
        return 0.0, []
    pace = (shift[2 * STRETCH:] - shift[:-2 * STRETCH]) / (2 * STRETCH)
    usual = max(pace, key=lambda v: int((np.abs(pace - v) < 0.07).sum()))
    usual = float(np.median(pace[np.abs(pace - usual) < 0.07]))
    off = shift - usual * n
    runs, start = [], 0
    for k in range(1, len(off) + 1):
        if k == len(off) or abs(off[k] - np.median(off[start:k])) > 3:
            if k - start >= STRETCH:
                runs.append((start, k, float(np.median(off[start:k]))))
            start = k
    return usual, runs


def one_phase(shift: np.ndarray, comb: np.ndarray, low: np.ndarray) -> Optional[np.ndarray]:
    """テンポが一定なのに、拍の位置が途中で半拍滑っては戻っていたら、1 つの位置で追い直したずれ。そうでなければ None。

    8 分の食いが続く区間では、裏拍のほうが強く鳴り、追っている位置がそちらへ移ってしまう。人の演奏でテンポが揺れる曲では、
    離れが半拍の倍数にそろわないので、ここでは何もしない。表と裏のどちらが拍かは、長さと、低音の打鍵の多さで決める。
    1 度だけ滑ってそのまま続く曲は、長いほうが裏のこともあるので触らない (曲 5。長いほうにそろえたら、合っていた後奏までずれた)。
    """
    usual, runs = stretches(shift)
    if len(runs) < 2 or sum(b - a for a, b, _ in runs) < STEADY * len(shift):
        return None
    half, n = STEPS / 2, np.arange(len(shift))
    base = runs[0][2]
    away = np.array([(off - base) / half for _, _, off in runs])
    sides = np.round(away).astype(int) % 2                                  # 0 = はじめと同じ側、1 = 半拍ずれた側
    if np.abs(away - np.round(away)).max() > 0.25 or np.count_nonzero(np.diff(sides)) < 2:
        return None
    votes = []
    for side in (0, 1):
        line = np.round(usual * n + base + side * half).astype(int)
        held = sum(b - a for (a, b, _), k in zip(runs, sides) if k == side) / sum(b - a for a, b, _ in runs)
        votes.append(held + float(np.mean([low[n, (line + d) % STEPS] for d in (-1, 0, 1)])))
    line = usual * n + base + int(np.argmax(votes)) * half
    near = np.arange(-STEPS // 8, STEPS // 8 + 1)                           # この線の前後 1/8 拍だけを追う
    at = np.round(line).astype(int)[:, None] + near[None]
    seen, best, back = comb[n[:, None], at % STEPS], None, []
    best = seen[0].copy()
    for k in range(1, len(n)):
        reach = best[None] - MOVE_COST * np.abs(at[k][:, None] - at[k - 1][None])
        back.append(reach.argmax(1))
        best = reach.max(1) + seen[k]
    path = [int(best.argmax())]
    for row in reversed(back):
        path.append(int(row[path[-1]]))
    return at[n, path[::-1]]


def lay_grid(onset: np.ndarray, fps: float, tempo: float, duration: float, low: Optional[np.ndarray] = None) -> tuple:
    """曲の頭から終わりまでの拍の時刻と、はっきりしている度合い。low (低音の立ち上がり) があれば、半拍の滑りも直す。"""
    from scipy.ndimage import convolve1d, gaussian_filter1d
    period = 60.0 / tempo
    count = int(np.ceil(duration / period)) + 1
    times = (np.arange(count * STEPS) / STEPS) * period
    around = np.hanning(2 * REACH + 3)[1:-1]

    def folded(env: np.ndarray) -> np.ndarray:
        smooth = gaussian_filter1d(env, 0.018 * fps)
        table = np.interp(times * fps, np.arange(len(smooth)), smooth, right=0.0).reshape(count, STEPS)
        table = convolve1d(table, around / around.sum(), axis=0, mode="nearest")
        return table / (table.mean() + 1e-9)

    comb = folded(onset)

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
    if low is not None:
        kept = one_phase(shift, comb, folded(low))
        shift = shift if kept is None else kept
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
    (onset, low), fps = onsets(y, sr, parts=True), sr / HOP
    tempo = one_octave(onset, fps, find_tempo(onset, fps), duration)
    beats, clear = lay_grid(onset, fps, tempo, duration, low)
    if len(beats) < 8 or clear < MIN_CLEAR:
        return None
    return Pulse(60.0 * (len(beats) - 1) / float(beats[-1] - beats[0]), beats, clear)


def smoothed(at: np.ndarray, reach: int = 4, rough: float = 0.015) -> np.ndarray:
    """20 ms 刻みで書かれた拍の時刻を、前後の拍に当てはめた直線でならしたもの。

    テンポの変わり目をまたぐと、直線から離れる。そういう拍は、前だけか後ろだけの、直線に合うほうでならす。rough = 刻みのせいで離れる分 (秒)。
    """
    at = np.asarray(at, float)
    out, count = at.copy(), len(at)
    for k in range(count):
        found = []
        for a, b in ((k - reach, k + reach), (k - 2 * reach, k), (k, k + 2 * reach)):
            if a >= 0 and b < count:
                x = np.arange(a, b + 1) - k
                slope, here = np.polyfit(x, at[a:b + 1], 1)
                found.append((float(np.abs(at[a:b + 1] - here - slope * x).max()), float(here)))
                if len(found) == 1 and a < k < b and found[0][0] <= rough:              # まん中の拍なら、両側でならすのがいちばん正確
                    break
        if found:
            out[k] = min(found)[1]
    return out


def tempo_of(y: np.ndarray, sr: int = RATE) -> Optional[float]:
    """テンポ (BPM) だけが要るとき。取れなければ None。"""
    try:
        pulse = track(y, sr)
    except Exception as exc:  # noqa: BLE001 - テンポが分からないだけなら、呼び出し側の処理は続けられる
        logger.warning(f"Tempo detection failed: {exc}")
        return None
    return pulse.tempo if pulse else None
