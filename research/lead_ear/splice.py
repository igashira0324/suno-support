"""答えの記号の並びの途中を、AI 自身が書いたもの (own.py) に差し替える。学習では、差し替えた所は教えず、そのあとの正しい続きだけを教える。

「ここまで伴奏を書いてしまったが、ここからは正しい旋律へ戻る」ことを覚えさせるための教材。"""
from __future__ import annotations

import numpy as np

SKIP = -1                                                          # 教えない所の印 (1 = 答えに自信がある、0 = 自信が無い)
NEAR = 0.06                                                        # 拍の時刻が、これ (秒) より近ければ、同じ拍とみる


class Rows:
    """記号の並びを、出来事 (進み + 中身) ごとに区切ったもの"""

    def __init__(self, tokenizer, tokens):
        t, x = tokenizer, np.asarray(tokens, np.int64)
        self.tokens = x[:-1] if len(x) and x[-1] == t.eos_token else x
        x = self.tokens
        shift = (x >= t.subbeat_shift_token_start) & (x < t.subbeat_shift_token_end)
        head = np.flatnonzero(shift & ~np.concatenate([[False], shift[:-1]]))      # 出来事の始まり (進みの記号の先頭)
        body = np.flatnonzero(~shift & np.concatenate([[False], shift[:-1]]))      # 中身の始まり
        self.head, self.body = head[:len(body)], body
        moved = np.cumsum(np.where(shift, x - t.subbeat_shift_token_start, 0))
        self.step = moved[self.body - 1]                                           # 出来事の位置 (16 分の番号)
        self.end = np.append(self.head[1:], len(x))
        owner = np.searchsorted(self.head, np.arange(len(x)), "right") - 1
        time = np.flatnonzero((x >= t.time_token_start) & (x < t.time_token_end))
        self.beat_event, self.beat_time = owner[time], (x[time] - t.time_token_start) / t.time_hz
        self.beat_step = self.step[self.beat_event]
        note = np.flatnonzero((x >= t.pitch_token_start) & (x < t.pitch_token_end))
        self.note_step, self.note_tone = self.step[owner[note]], (x[note] - t.pitch_token_start) % 128 % 12


def plan(answer: Rows, own: Rows) -> tuple[np.ndarray, np.ndarray]:
    """答えの拍ごとに、(AI が書いたものとの位置のずれ。対応する拍が無ければ大きな負の数, その拍の中の旋律が違うか)"""
    none, gap = -10 ** 6, np.full(len(answer.beat_time), -10 ** 6)
    if len(own.beat_time) == 0 or len(answer.beat_time) == 0:
        return gap, np.zeros(len(gap), bool)
    near = np.clip(np.searchsorted(own.beat_time, answer.beat_time), 1, max(1, len(own.beat_time) - 1))
    near = np.where((near >= len(own.beat_time)) | (np.abs(own.beat_time[near - 1] - answer.beat_time) <= np.abs(own.beat_time[np.minimum(near, len(own.beat_time) - 1)] - answer.beat_time)), near - 1, near)
    ok = np.abs(own.beat_time[near] - answer.beat_time) <= NEAR
    gap = np.where(ok, own.beat_step[near] - answer.beat_step, none)
    wrong = np.zeros(len(gap), bool)
    told = set(zip(own.note_step.tolist(), own.note_tone.tolist()))
    true = {}
    for u, p in zip(answer.note_step.tolist(), answer.note_tone.tolist()):
        true.setdefault(int(np.searchsorted(answer.beat_step, u, "right")) - 1, set()).add((u, p))
    seen = {}
    for u, p in told:
        seen.setdefault(u, set()).add(p)
    for k in range(len(gap)):
        if gap[k] == none:
            continue
        a, b = answer.beat_step[k], answer.beat_step[k + 1] if k + 1 < len(gap) else answer.beat_step[k] + 4
        here = {(u, p) for u in range(a, b) for p in seen.get(u + gap[k], ())}
        wrong[k] = here != true.get(k, set())
    return gap, wrong


def splice(rng, tokenizer, answer: Rows, marks: np.ndarray, own: Rows, gap: np.ndarray, wrong: np.ndarray, most: int = 5) -> tuple[np.ndarray, np.ndarray]:
    """答えのところどころ (1〜12 小節) を、AI が書いたものに差し替えた (記号の並び, 印)。差し替えた所の印は SKIP。
    差し替えの終わりは、AI がまちがえている最中 (次の拍から正しい旋律へ戻る) になるように選ぶ。"""
    beats, taken = len(gap), []
    ends = np.flatnonzero(wrong[:-1]) + 1 if beats > 8 else np.zeros(0, int)
    for _ in range(int(rng.integers(1, most + 1))):
        if len(ends) == 0:
            break
        b = int(rng.choice(ends)) if rng.random() < 0.8 else int(rng.integers(4, beats - 1))
        a = max(1, b - int(rng.integers(4, 49)))
        while a < b and gap[a] != gap[b - 1]:                      # 拍の対応が、差し替える所の中で変わらない所だけ
            a += 1
        same = gap[a:b + 1]
        if b - a < 2 or same[0] == -10 ** 6 or np.any(same != same[0]) or any(a <= y and x <= b for x, y in taken):
            continue
        taken.append((a, b))
    if not taken:
        return np.append(answer.tokens, tokenizer.eos_token), np.append(marks[:len(answer.tokens)], 1)
    parts, signs, event, at = [answer.tokens[:answer.head[0]]], [marks[:answer.head[0]]], 0, 0

    def put(rows: Rows, first: int, last: int, move: int, given) -> None:
        """rows の出来事 first〜last-1 を、位置を move だけずらして書き足す"""
        nonlocal at
        if last <= first:
            return
        step = tokenizer.subbeat_shift_to_tokens(int(rows.step[first]) + move - at)
        inside = slice(rows.body[first], rows.end[last - 1])
        parts.extend([np.asarray(step), rows.tokens[inside]])
        signs.extend([np.full(len(step), SKIP if given is None else given[rows.body[first]]), np.full(inside.stop - inside.start, SKIP) if given is None else given[inside]])
        at = int(rows.step[last - 1]) + move

    for a, b in sorted(taken):
        u, v, move = answer.beat_step[a], answer.beat_step[b], int(gap[a])
        first, last = np.searchsorted(answer.step, u), np.searchsorted(answer.step, v)
        put(answer, event, int(first), 0, marks)
        put(own, int(np.searchsorted(own.step, u + move)), int(np.searchsorted(own.step, v + move)), -move, None)
        event = int(last)
    put(answer, event, len(answer.step), 0, marks)
    return np.append(np.concatenate(parts), tokenizer.eos_token), np.append(np.concatenate(signs), 1)
