"""声の変換に渡す特徴を、時刻で選ぶ。voice_batch.py が使う。

声は 1 秒 86 コマ、言葉の特徴 (Whisper) は 1 秒 50 コマ、声の高さ (RMVPE) は 1 秒 100 コマと、刻みが違う。声の 1 コマごとに、そのまん中の時刻に当たる特徴を選ぶ。

もとの計算は、特徴の列を、声のコマ数へ引きのばしていた。ところが特徴の列は、いつも実際の長さより 1 コマ (言葉は 20 ms) 多い。
そのため、曲の長さによらず、はじめは 5 ms ほど遅く、終わりは 15 ms ほど早く歌っていた (2026-12-28 に見つけた。変換した 24 本すべて、できあがった歌にも残っていた)。
"""
from __future__ import annotations

import numpy as np

WORDS, PITCH = 50, 100                           # 1 秒あたりのコマ数


def nearest(count: int, hop: float, rate: int, have: int) -> np.ndarray:
    """hop 秒ごとの声の count コマに、1 秒 rate コマの特徴 (have コマ) の何番目を使うか。
    言葉の 1 コマは、その番号の時刻から 20 ms の区間を表す。高さの 1 コマは、その番号の時刻の高さなので、近いほうを使う。"""
    middle = (np.arange(count) + 0.5) * hop * rate
    return np.minimum(np.floor(middle + (0.5 if rate == PITCH else 0.0)).astype(np.int64), have - 1)
