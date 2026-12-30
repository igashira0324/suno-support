"""旋律の答え合わせ。ear.py から分けてあるのは、AI を読み込まない所 (real.py table、vote.py の試験) でも使うため。"""
from __future__ import annotations

import numpy as np


def score(told: list, true: list, near: float = 0.06) -> dict:
    """旋律の答え合わせ。始まりが near 秒以内で高さも同じ音を「合っている」と数える。
    octave = 高さが 1 オクターブ違うだけの音も合っているとした場合、cut = 答えの長い音 (0.4 秒以上) 1 つあたり、中で弾き直したと書いた回数、extra = 旋律の休みに書いた音の割合"""
    used, hit, loose = set(), 0, 0
    starts = np.array([a for a, *_ in told]) if told else np.zeros(0)
    for a, _, p in true:
        found = [k for k in np.flatnonzero(np.abs(starts - a) <= near) if k not in used and (told[k][2] - p) % 12 == 0]
        if found:
            k = min(found, key=lambda k: (told[k][2] != p, abs(starts[k] - a)))
            used.add(k)
            loose += 1
            hit += told[k][2] == p
    f = lambda n: 200.0 * n / max(1, len(told) + len(true))  # noqa: E731
    long = [(a, b, p) for a, b, p in true if b - a >= 0.4]
    again = sum(1 for a, b, p in long for k in np.flatnonzero((starts > a + near) & (starts < b - near)) if (told[k][2] - p) % 12 == 0)
    rest = [k for k, (a, _, _) in enumerate(told) if not any(x - near <= a < y + near for x, y, _ in true)] if len(told) < 3000 else []
    return {"f1": f(hit), "octave": f(loose), "cut": again / max(1, len(long)), "extra": 100.0 * len(rest) / max(1, len(told)), "told": len(told), "true": len(true)}


def line(told: list, true: list, step: float = 0.02) -> dict:
    """旋律の線だけの答え合わせ (何回弾き直したと書いたかは問わない)。
    same = 答えが鳴っている時間のうち、同じ高さが書いてある割合 %、octave = オクターブ違いも可、extra = 答えが 0.3 秒以上休む時間のうち、何か書いてある割合 %"""
    end = max([b for _, b, _ in [*told, *true]], default=1.0)
    count = int(end / step) + 2

    def roll(notes: list, close: float = 0.0) -> np.ndarray:
        out = np.zeros(count, int)
        notes = sorted(notes)
        for k, (a, b, p) in enumerate(notes):
            stop = notes[k + 1][0] if k + 1 < len(notes) and 0 <= notes[k + 1][0] - b < close else b
            out[int(round(a / step)):max(int(round(a / step)) + 1, int(round(stop / step)))] = p
        return out
    x, y, rest = roll(told, 0.1), roll(true), roll(true, 0.3) == 0
    on = y > 0
    return {"same": 100.0 * float((x[on] == y[on]).mean()) if on.any() else 0.0, "octave": 100.0 * float(((x[on] > 0) & ((x[on] - y[on]) % 12 == 0)).mean()) if on.any() else 0.0,
            "extra": 100.0 * float((x[rest] > 0).mean()) if rest.any() else 0.0}
