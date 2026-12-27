"""声の太さを比べる。同じ旋律を同じ時刻で歌った 2 つの声で、響き (スペクトルの包絡) を周波数の方向に何半音ずらすと、いちばん重なるか。CPU だけ、1 本 10 秒ほど。

    server/venv voice_depth.py 標準の歌.wav 比べる歌.wav [比べる歌.wav …]

マイナス = 響きの低い、太い声。プラス = 響きの高い、細い声。同じ曲を、同じ工程 (声の変換のあと、または、つないだあと) まで進めた歌どうしで比べる。
声道の長さをフォルマントから見積もる方法は、歌の高さ (300 Hz より上) では当てにならなかった (細くした高音ハスキーが、標準より太いと出た)。
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path
from typing import List, Optional

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]
RATE, SIZE = 22050, 1024
KEEP = 28                                        # 残すケプストラムの数。倍音の山を消して、響きの形だけにする
GRID = np.geomspace(500, 6000, 120)              # 比べる周波数 (Hz)
SHIFTS = np.arange(-6.0, 6.01, 0.2)              # 試すずらし方 (半音)


def shape(piece: np.ndarray) -> np.ndarray:
    """響きの形 (対数の振幅)。"""
    spectrum = np.log(np.abs(np.fft.rfft(piece * np.hanning(SIZE), 2 * SIZE)) + 1e-6)
    cepstrum = np.fft.irfft(spectrum)
    cepstrum[KEEP:-KEEP] = 0
    return np.fft.rfft(cepstrum).real


def level(curve: np.ndarray) -> np.ndarray:
    """全体の傾き (明るさ・音量) を除く。"""
    x = np.log(GRID)
    return curve - np.polyval(np.polyfit(x, curve, 1), x)


def depth(standard: List[Optional[np.ndarray]], other: List[Optional[np.ndarray]]) -> tuple:
    """(何半音ずらすと重なるか, そのときの重なり)。"""
    f, pairs = np.fft.rfftfreq(2 * SIZE, 1 / RATE), [(a, b) for a, b in zip(standard, other) if a is not None and b is not None]
    fit = [np.mean([np.corrcoef(level(np.interp(GRID / 2 ** (s / 12), f, a)), level(np.interp(GRID, f, b)))[0, 1] for a, b in pairs]) for s in SHIFTS]
    return float(SHIFTS[int(np.argmax(fit))]), float(max(fit))


def shapes(path: Path, at: List[float]) -> List[Optional[np.ndarray]]:
    import librosa
    y = librosa.load(str(path), sr=RATE, mono=True)[0]
    cut = [y[max(0, int(t * RATE) - SIZE // 2):int(t * RATE) + SIZE // 2] for t in at]
    return [shape(c) if len(c) == SIZE and np.abs(c).max() > 1e-4 else None for c in cut]


def main() -> None:
    from f0_track import track
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    first, *others = map(Path, sys.argv[1:])
    hz, rate = track(first)
    at = [k / rate for k in range(20, len(hz) - 20, 12) if hz[k - 3:k + 4].min() > 0]
    standard = shapes(first, at)
    for path in others:
        moved, fit = depth(standard, shapes(path, at))
        print(f"{path.parent.name}/{path.name}: 響きの位置 {moved:+.1f} 半音 (重なり {fit:.2f})", flush=True)


if __name__ == "__main__":
    main()
