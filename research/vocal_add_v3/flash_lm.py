"""ACE Music v1 Flash の言語モデルを CPU で動かし、楽譜 (ABC) の歌の声部だけを書かせる。

    - INT8 の重み (models/lm-int8) を開いて float32 で持つ。埋め込みだけ bfloat16 のまま置く (約 6 GB)。
    - 出力は ABC に出てくるトークンだけに絞って計算する (出力層を丸ごと掛けると 1 トークンの大半を占める)。
    - 複数の候補を 1 つのバッチで同時に書かせる。重みを読む量が律速なので、候補を増やしてもあまり遅くならない。
    - 譜面の骨組み (小節線・和音・伴奏の声部) は固定し、歌の音符だけをモデルに選ばせる (Skeleton / Cursor)。

ACE Music のコードは acemusic/ (Apache-2.0) を import する。重みは ACE Music v1 Flash Community License。
    acemusic/.venv/Scripts/python.exe research/vocal_add_v3/flash_lm.py --selftest
"""
from __future__ import annotations

import argparse
import ctypes
import os
import re
import sys
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, FrozenSet, List, NamedTuple, Optional, Tuple

if __name__ == "__main__" or "FLASH_LM_GPU" not in os.environ:
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")    # GPU はほかの作業が使っていることが多い
if os.name == "nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)

ROOT = Path(__file__).resolve().parents[2]
ACE = ROOT / "acemusic"
sys.path.insert(0, str(ACE))

import torch  # noqa: E402

CHECKPOINT = ACE / "models" / "lm-int8"
ABC_CHARS = set("ABCDEFGabcdefgzZ0123456789,'^_=|\"-/ \n:%VMKLQX[](){}<>.+#mjinsudyov")


# ── モデル ─────────────────────────────────────────────────────────────
def unpacked_state(checkpoint, device):
    """compressed-tensors の W8 (32 列ごとの尺度) を float32 の行列へ戻す。"""
    from compressed_tensors.compressors import unpack_from_int32
    from safetensors import safe_open

    state = {}
    with safe_open(str(Path(checkpoint) / "model.safetensors"), framework="pt") as f:
        names = set(f.keys())
        for name in names:
            if name.endswith(".weight_packed"):
                base = name[: -len("_packed")]
                shape = torch.Size(f.get_tensor(base + "_shape").tolist())
                q = unpack_from_int32(f.get_tensor(name), 8, shape).float()
                scale = f.get_tensor(base + "_scale").float()
                if base + "_zero_point" in names:
                    raise ValueError("asymmetric weights are not handled")
                state[base] = (q.view(shape[0], scale.shape[1], -1) * scale[:, :, None]).reshape(shape)
            elif not name.endswith((".weight_scale", ".weight_shape", ".weight_zero_point")):
                state[name] = f.get_tensor(name)
    return state


class HalfEmbedding(torch.nn.Module):
    """bfloat16 のまま置いて、引いた行だけモデルの精度にする。"""

    def __init__(self, weight: torch.Tensor, dtype=torch.float32):
        super().__init__()
        self.dtype = dtype
        self.register_buffer("weight", weight, persistent=False)

    def forward(self, ids):
        return self.weight[ids].to(self.dtype)


class FlashLM:
    def __init__(self, threads: int = 4, device: str = "cpu"):
        from transformers import AutoTokenizer
        from acemusic.backend.pytorch import lm_transformers as rt
        from acemusic.lm import contract

        torch.set_num_threads(threads)
        self.contract, self.device = contract, device
        dtype = torch.float32 if device == "cpu" else torch.bfloat16
        started = time.time()
        self.tokenizer = AutoTokenizer.from_pretrained(CHECKPOINT, extra_special_tokens={})
        rt._checkpoint_state = unpacked_state
        self.model, self.config = rt.load_looped_model(CHECKPOINT, device="cpu", dtype=dtype)
        table = self.model.model.embed_tokens.weight.data.to(torch.bfloat16)
        self.model.lm_head = torch.nn.Identity()
        self.model.model.embed_tokens = HalfEmbedding(table, dtype)
        self.model.to(device)
        table = self.model.model.embed_tokens.weight
        self.keyword = rt.cache_keyword(self.model.forward)
        limit = self.tokenizer.convert_tokens_to_ids("<|endoftext|>")
        texts = self.tokenizer.batch_decode([[i] for i in range(limit)], skip_special_tokens=False)
        self.vocab = [i for i, t in enumerate(texts) if t and all(c in ABC_CHARS for c in t)]
        self.text = [texts[i] for i in self.vocab]
        self.words = Vocabulary(self.text)
        self.head = table[torch.tensor(self.vocab, device=device)].float()
        print(f"[flash-lm] loaded in {time.time() - started:.1f}s, {len(self.vocab)} ABC tokens", flush=True)

    def encode(self, text: str) -> List[int]:
        return self.tokenizer.encode(text, add_special_tokens=False)

    def prompt(self, caption: str, lyrics: str, plan: Dict[str, object], abc_prefix: str) -> str:
        """学習時と同じ書式の、楽譜の途中までの文面。"""
        user = self.contract.prepare_user_prompt(caption, lyrics)
        chat = self.contract.build_chat_prompt(user + "\n\n# Reference\nnone\nuse_abc: true")
        fields = "".join(f"{k}: {plan[k]}\n" for k in ("bpm", "caption", "duration", "keyscale", "language",
                                                       "timesignature") if plan.get(k) is not None)
        return f"{chat}<think>\n{fields}</think>\n<abc>\n{abc_prefix}"

    def new_cache(self):
        from transformers import DynamicCache
        return DynamicCache(config=self.config)

    @torch.inference_mode()
    def step(self, ids: torch.Tensor, cache) -> torch.Tensor:
        """ids (batch, length) を読ませて、次のトークンの得点 (batch, len(self.vocab)) を CPU に返す。"""
        out = self.model.model(input_ids=ids.to(self.device), use_cache=True, **{self.keyword: cache})
        return (out.last_hidden_state[:, -1].float() @ self.head.T).cpu()


# ── 譜面の骨組み ────────────────────────────────────────────────────────
PITCH = {c: p for c, p in zip("CDEFGAB", (60, 62, 64, 65, 67, 69, 71))}
PITCH.update({c.lower(): p + 12 for c, p in list(PITCH.items())})
DURATIONS = frozenset((1, 2, 3, 4, 6, 8, 12, 16))         # 採譜の書式で 1 個の音符・休符に許される長さ (1/16)
SHARPS, FLATS = "FCGDAEB", "BEADGCF"
KEY_COUNT = {"C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6, "C#": 7,
             "F": -1, "Bb": -2, "Eb": -3, "Ab": -4, "Db": -5, "Gb": -6, "Cb": -7}


def key_signature(key: str) -> Dict[str, int]:
    """'G' / 'Fm' などの調号 → 音名ごとの変化。"""
    minor = key.endswith("m")
    count = KEY_COUNT.get(key.rstrip("m"))
    if minor:
        relative = {"A": 0, "E": 1, "B": 2, "F#": 3, "C#": 4, "G#": 5, "D#": 6, "A#": 7,
                    "D": -1, "G": -2, "C": -3, "F": -4, "Bb": -5, "Eb": -6, "Ab": -7}
        count = relative[key.rstrip("m")]
    order = SHARPS[:count] if count > 0 else FLATS[:-count]
    return {letter: (1 if count > 0 else -1) for letter in order}


@dataclass(frozen=True)
class Cell:
    """和音が変わらない 1 続きの時間 (units × 1/16)。この中の音符と休符だけをモデルが選ぶ。"""
    units: int
    group: int = 0                    # 歌詞の行などのまとまり。音符の数はまとまりごとに数える
    after: int = 0                    # このセルより後ろに残る、同じまとまりの長さ (units)
    ends_group: bool = False
    rest_only: bool = False
    key: str = "C"


@dataclass
class Skeleton:
    parts: List[object]                                                # str (固定の文字列) か Cell
    counts: Dict[int, Tuple[int, int]] = field(default_factory=dict)   # まとまり → (最少, 最多) の音符数
    # まとまり → 休んでよい所 (文節の終わり) までのモーラの数。書いてあるまとまりでは、2 単位以上の休みを言葉の途中に入れない。
    # 音符は 1 モーラに 1 つで、伸ばしの音符が 1 つまで多くてもよい (counts が (n, n + 1) のとき)
    breaks: Dict[int, FrozenSet[int]] = field(default_factory=dict)
    max_short: int = 0                # 0 でなければ、1 単位 (16 分音符) の音符はこの数までしか続けない
    low: int = 60
    high: int = 91
    max_leap: int = 12
    min_units: float = 1.0            # 残りの音符が入るかを見積もるときの、1 音符の最短の長さ


class State(NamedTuple):
    part: int                         # 骨組みの何番目か
    at: int                           # 固定文字列の中の位置、またはセルの残りの長さ
    phase: str                        # lit / item / tie / acc / note / num / rest / rnum
    hold: object                      # 読みかけの臨時記号・音高・長さ
    count: int                        # このまとまりで始めた音符の数
    last: Optional[int]               # 直前の音符の高さ
    tied: bool                        # 直前の音符からタイで続いている
    marks: Tuple[Tuple[str, int], ...]   # この小節で付いた臨時記号 (音名 → 変化。全オクターブに効く)
    quiet: int = 0                    # 続いている休みの長さ (2 で頭打ち)
    extra: int = 0                    # 0 = 伸ばしの音符をまだ使っていないとみなせる / 1 = もう使った / 2 = 歌い終えた
    short: int = 0                    # 続いている 1 単位の音符の数 (max_short があるときだけ数える)


class Cursor:
    """骨組みに合う文字列だけを受け付ける (NFA)。1 文字ずつ進め、合わなければ状態が空になる。"""

    def __init__(self, sk: Skeleton):
        self.sk = sk
        self.signature = {part.key: key_signature(part.key) for part in sk.parts if isinstance(part, Cell)}
        self.start = self._close([State(0, 0, "lit", None, 0, None, False, ())])
        self.advance = lru_cache(maxsize=300_000)(self._advance)

    # ── 文字を読まずに進める先 ──
    def _enter(self, part: int, s: State, marks=None) -> State:
        parts = self.sk.parts
        at, phase = (parts[part].units, "item") if part < len(parts) and isinstance(parts[part], Cell) else (0, "lit")
        return s._replace(part=part, at=at, phase=phase, hold=None, marks=s.marks if marks is None else marks)

    def _room(self, cell: Cell, left: int, count: int) -> bool:
        low, high = self.sk.counts.get(cell.group, (0, 10 ** 6))
        return count <= high and left + cell.after >= (low - count) * self.sk.min_units

    def _allowed(self, pitch: int, s: State) -> bool:
        if s.tied:
            return pitch == s.last
        return self.sk.low <= pitch <= self.sk.high and (s.last is None or abs(pitch - s.last) <= self.sk.max_leap)

    def _after_note(self, s: State, pitch: int, units: int) -> List[State]:
        if units > s.at or units not in DURATIONS or not self._allowed(pitch, s):
            return []
        cell, left, count = self.sk.parts[s.part], s.at - units, s.count + (0 if s.tied else 1)
        if not self._room(cell, left, count):
            return []
        if s.extra == 2 and not s.tied:
            return []
        short = s.short + 1 if self.sk.max_short and units == 1 and not s.tied else 0
        done = s._replace(at=left, phase="item", hold=None, count=count, last=pitch, tied=False, quiet=0, short=short)
        out = [done] if short <= self.sk.max_short else []             # 短い音符が続きすぎるときは、タイで伸ばすしかない
        if left == 0 and cell.ends_group or not self._room(cell, left - 1, count):      # タイは 1 単位以上を使う
            return out
        return out + [done._replace(phase="tie", short=0)]

    def _after_rest(self, s: State, units: int) -> List[State]:
        if units > s.at or units not in DURATIONS or not self._room(self.sk.parts[s.part], s.at - units, s.count):
            return []
        quiet = min(2, s.quiet + units)
        done = s._replace(at=s.at - units, phase="item", hold=None, quiet=quiet, short=0)
        group = self.sk.parts[s.part].group
        if quiet < 2 or s.quiet >= 2 or s.count == 0 or s.extra == 2 or group not in self.sk.breaks:
            return [done]
        good, (low, high) = self.sk.breaks[group], self.sk.counts[group]
        out = []
        if s.count == high or s.count == low and not s.extra:                          # 歌い終えた後の休み
            out.append(done._replace(extra=2))
        if not s.extra and s.count in good and s.count < low:
            out.append(done)
        if s.count - 1 in good and s.count - 1 < low and high > low:                   # ここまでで 1 つ伸ばしている
            out.append(done._replace(extra=1))
        return out

    def _alive(self, s: State) -> bool:
        """読みかけの音符・休符に、骨組みに合う終わり方が残っているか (無ければ、選んだ後で行き止まりになる)。"""
        if s.phase == "acc":
            step = {"^": 1, "_": -1, "=": 0}[s.hold]
            return any(self._reachable(s, PITCH[c] + step, 1 if c.islower() else -1, 0) for c in PITCH)
        if s.phase == "note":
            return self._reachable(s, *s.hold)
        if s.phase == "num":
            return any(str(d).startswith(str(s.hold[1])) and self._after_note(s, s.hold[0], d) for d in DURATIONS)
        if s.phase == "rest":
            return any(self._after_rest(s, d) for d in DURATIONS)
        if s.phase == "rnum":
            return any(str(d).startswith(str(s.hold)) and self._after_rest(s, d) for d in DURATIONS)
        return True

    def _reachable(self, s: State, pitch: int, way: int, marks: int) -> bool:
        return any(self._after_note(s, pitch + 12 * way * k, units) for k in range(3 - marks) for units in (1, 2))

    def _close(self, states) -> FrozenSet[State]:
        parts, out, queue = self.sk.parts, set(), list(states)
        while queue:
            s = queue.pop()
            if s in out or not self._alive(s):
                continue
            if s.part >= len(parts):
                out.add(s)
                continue
            here = parts[s.part]
            if s.phase == "lit" and isinstance(here, Cell):
                queue.append(self._enter(s.part, s))
                continue
            if s.phase == "item" and s.at == 0:               # セルを使い切った → 次の部品へ
                low, high = self.sk.counts.get(here.group, (0, 10 ** 6))
                if here.ends_group and (not low <= s.count <= high or s.extra == 1 and s.count != high):
                    continue
                queue.append(self._enter(s.part + 1, s._replace(count=0, quiet=0, extra=0) if here.ends_group else s))
                continue
            if s.phase == "lit" and s.at == len(here):
                queue.append(self._enter(s.part + 1, s, () if "|" in here else None))
                continue
            out.add(s)
            if s.phase == "note":                             # 数字なし = 長さ 1
                queue += self._after_note(s, s.hold[0], 1)
            elif s.phase == "num":
                queue += self._after_note(s, *s.hold)
            elif s.phase == "rest":
                queue += self._after_rest(s, 1)
            elif s.phase == "rnum":
                queue += self._after_rest(s, s.hold)
        return frozenset(out)

    # ── 1 文字 ──
    def _pitched(self, s: State, letter: str, accidental: Optional[str]) -> State:
        cell, marks = self.sk.parts[s.part], dict(s.marks)
        name = letter.upper()
        if accidental is not None:
            marks[name] = {"^": 1, "_": -1, "=": 0}[accidental]
        shift = marks.get(name, self.signature[cell.key].get(name, 0))
        # hold = (音高, オクターブ記号の向き, 記号の数)。大文字には「,」、小文字には「'」だけが付く
        return s._replace(phase="note", hold=(PITCH[letter] + shift, 1 if letter.islower() else -1, 0),
                          marks=tuple(sorted(marks.items())))

    def _advance(self, states: FrozenSet[State], ch: str) -> FrozenSet[State]:
        parts, out = self.sk.parts, []
        for s in states:
            if s.part >= len(parts):
                continue
            if s.phase == "lit":
                if parts[s.part][s.at] == ch:
                    out.append(s._replace(at=s.at + 1))
            elif s.phase == "tie":
                if ch == "-":
                    out.append(s._replace(phase="item", tied=True))
            elif s.phase == "item":
                if ch == "z":
                    if not s.tied:
                        out.append(s._replace(phase="rest"))
                elif parts[s.part].rest_only:
                    continue
                elif ch in "^_=":
                    out.append(s._replace(phase="acc", hold=ch))
                elif ch in PITCH:
                    out.append(self._pitched(s, ch, None))
            elif s.phase == "acc":
                if ch in PITCH:
                    out.append(self._pitched(s, ch, s.hold))
            elif s.phase == "note":
                pitch, way, marks = s.hold
                if ch in "',":
                    moved = pitch + 12 * way
                    if way == (1 if ch == "'" else -1) and marks < 2:
                        out.append(s._replace(hold=(moved, way, marks + 1)))
                elif ch in "123456789" and self._allowed(pitch, s) and int(ch) <= s.at:
                    out.append(s._replace(phase="num", hold=(pitch, int(ch))))
            elif s.phase == "num":
                if ch.isdigit() and s.hold[1] * 10 + int(ch) <= s.at:
                    out.append(s._replace(hold=(s.hold[0], s.hold[1] * 10 + int(ch))))
            elif s.phase == "rest":
                if ch in "123456789" and int(ch) <= s.at:
                    out.append(s._replace(phase="rnum", hold=int(ch)))
            elif s.phase == "rnum":
                if ch.isdigit() and s.hold * 10 + int(ch) <= s.at:
                    out.append(s._replace(hold=s.hold * 10 + int(ch)))
        return self._close(out)

    # ── 文字列 ──
    def feed(self, states: FrozenSet[State], text: str) -> FrozenSet[State]:
        for ch in text:
            if not states:
                break
            states = self.advance(states, ch)
        return states

    def forced(self, states: FrozenSet[State]) -> str:
        """次に来る文字列が 1 通りに決まっていれば、その固定文字列の残り。自由に選べるなら空。"""
        spots = {(s.part, s.at) for s in states}
        if len(spots) != 1 or any(s.phase != "lit" for s in states):
            return ""
        part, at = spots.pop()
        return self.sk.parts[part][at:] if part < len(self.sk.parts) else ""

    def finished(self, states: FrozenSet[State]) -> bool:
        return any(s.part >= len(self.sk.parts) for s in states)


class Vocabulary:
    """トークンの文字列を木 (トライ) にしておき、ある状態から骨組みに合うトークンを一度に全部見つける。"""

    def __init__(self, texts: List[str]):
        self.root: dict = {}
        for k, text in enumerate(texts):
            node = self.root
            for ch in text:
                node = node.setdefault(ch, {})
            node.setdefault("", []).append(k)

    def allowed(self, cursor: Cursor, states: FrozenSet[State]) -> Dict[int, FrozenSet[State]]:
        """トークン番号 → 読んだ後の状態。"""
        found, queue = {}, [(self.root, states)]
        while queue:
            node, here = queue.pop()
            for ch, below in node.items():
                if ch == "":
                    found.update((k, here) for k in below)
                    continue
                there = cursor.advance(here, ch)
                if there:
                    queue.append((below, there))
        found.pop(-1, None)
        return found


# ── 書かせる ───────────────────────────────────────────────────────────
@dataclass
class Draft:
    text: str
    logp: float                       # モデルから見た、選んだトークンの対数確率の平均 (骨組みに合うものの中で)
    kept: float                       # 骨組みに合うトークンが元の分布に占めた割合の対数の平均 (0 に近いほど無理がない)
    tokens: int
    finished: bool


def compose(lm: FlashLM, prompt: str, sk: Skeleton, n: int = 8, *, seed: int = 0, temperature: float = 0.7,
            top_k: int = 30, top_p: float = 0.9, penalty: float = 1.005, window: int = 100,
            max_tokens: int = 4000, verbose: bool = True) -> List[Draft]:
    """prompt の続きとして、骨組みに合う歌の声部を n 通り同時に書かせる。"""
    cursor = Cursor(sk)
    rng = torch.Generator().manual_seed(seed)
    cache = lm.new_cache()
    ids = lm.encode(prompt)
    t0 = time.time()
    scores = lm.step(torch.tensor([ids]), cache)
    t1 = time.time()
    cache.reorder_cache(torch.zeros(n, dtype=torch.long, device=lm.device))
    scores = scores.expand(n, -1).clone()
    states = [cursor.start] * n
    texts, history = [""] * n, [[] for _ in range(n)]
    queues: List[List[int]] = [[] for _ in range(n)]
    logps, keeps, dead = [[] for _ in range(n)], [[] for _ in range(n)], [False] * n
    memo: Dict[FrozenSet[State], Dict[int, FrozenSet[State]]] = {}

    def allowed(state):
        if state not in memo:
            memo[state] = lm.words.allowed(cursor, state)
        return memo[state]

    for b in range(n):
        literal = cursor.forced(states[b])
        if literal:
            queues[b] = lm.encode(literal)
    steps = 0
    while steps < max_tokens and not all(d or cursor.finished(s) for d, s in zip(dead, states)):
        chosen = []
        for b in range(n):
            if dead[b] or cursor.finished(states[b]):
                chosen.append(lm.vocab[0])
                continue
            if queues[b]:
                token = queues[b].pop(0)
                text = lm.tokenizer.decode([token])
                states[b] = cursor.feed(states[b], text)
                if not states[b]:                             # 複数バイト文字など。骨組みは ASCII なので起きないはず
                    dead[b] = True
            else:
                row = scores[b].clone()                       # step() の返り値はその場で書き換えられない
                for k in set(history[b][-window:]):
                    count = history[b][-window:].count(k)
                    row[k] = row[k] * penalty ** count if row[k] < 0 else row[k] / penalty ** count
                options = allowed(states[b])
                if not options:
                    dead[b] = True
                    chosen.append(lm.vocab[0])
                    continue
                full = torch.log_softmax(row, -1)
                ids_ok = torch.tensor(list(options))
                keep = torch.logsumexp(full[ids_ok], 0).item()
                best = torch.topk(row[ids_ok], min(top_k, len(ids_ok)))
                probs = torch.softmax(best.values / temperature, -1)
                before = torch.cumsum(probs, 0) - probs
                probs = torch.where(before < top_p, probs, torch.zeros_like(probs))
                k = int(ids_ok[best.indices[int(torch.multinomial(probs, 1, generator=rng))]])
                keeps[b].append(keep)
                logps[b].append(full[k].item() - keep)
                history[b].append(k)
                token, text = lm.vocab[k], lm.text[k]
                states[b] = options[k]
            texts[b] += text
            if not queues[b] and not dead[b] and not cursor.finished(states[b]):
                literal = cursor.forced(states[b])
                if literal:
                    queues[b] = lm.encode(literal)
            chosen.append(token)
        steps += 1
        if all(d or cursor.finished(s) for d, s in zip(dead, states)):
            break
        scores = lm.step(torch.tensor(chosen)[:, None], cache)
        if verbose and steps % 50 == 0:
            print(f"[compose] {steps} steps, {steps / (time.time() - t1):.2f} steps/s", flush=True)
    if verbose:
        print(f"[compose] prefill {len(ids)} tokens in {t1 - t0:.1f}s; {steps} steps × {n} in {time.time() - t1:.1f}s",
              flush=True)
    mean = lambda xs: sum(xs) / len(xs) if xs else 0.0  # noqa: E731
    return [Draft(texts[b], mean(logps[b]), mean(keeps[b]), len(history[b]),
                  not dead[b] and cursor.finished(states[b])) for b in range(n)]


# ── 楽譜を読む ──────────────────────────────────────────────────────────
_ITEM = re.compile(r'"[^"]*"|\[K:([^\]]+)\]|([_^=]?)([A-Ga-gz])([\',]*)(\d*)(-?)|(\|)|(Z)(\d*)')


def read_voice(abc: str, voice: str = "Vocal", key: str = "C", bar: int = 16) -> List[Tuple[int, int, int]]:
    """ABC の 1 声部 → (始まり, 長さ, MIDI) の列。単位は 1/16。タイでつながる音符は 1 つにまとめる。"""
    notes: List[Tuple[int, int, int]] = []
    clock = {"Vocal": 0, "Ins": 0}
    keys = {"Vocal": key, "Ins": key}
    current, tied, in_header = "Vocal", False, True
    for line in abc.splitlines():
        line = line.strip()
        if line.startswith("V:"):
            current = line[2:].split()[0]
            continue
        if line.startswith("K:"):
            for name in keys if in_header else (current,):          # 見出しの K: は両方の声部に効く
                keys[name] = line[2:].strip()
            in_header = False
            continue
        if not line or line.startswith("%") or re.match(r"^[A-Za-z]:", line):
            continue
        marks: Dict[str, int] = {}
        for m in _ITEM.finditer(line):
            if m.group(1):
                keys[current] = m.group(1)
                marks = {}
            elif m.group(7):
                marks = {}
            elif m.group(8):
                clock[current] += bar * int(m.group(9) or 1)
            elif m.group(3):
                units = int(m.group(5) or 1)
                if m.group(3) == "z":
                    tied = False if current == voice else tied
                else:
                    name = m.group(3).upper()
                    if m.group(2):
                        marks[name] = {"^": 1, "_": -1, "=": 0}[m.group(2)]
                    pitch = PITCH[m.group(3)] + marks.get(name, key_signature(keys[current]).get(name, 0)) \
                        + 12 * (m.group(4).count("'") - m.group(4).count(","))
                    if current == voice:
                        if tied and notes and notes[-1][2] == pitch and sum(notes[-1][:2]) == clock[current]:
                            notes[-1] = (notes[-1][0], notes[-1][1] + units, pitch)
                        else:
                            notes.append((clock[current], units, pitch))
                        tied = bool(m.group(6))
                clock[current] += units
    return notes


def skeleton_of(abc: str) -> Skeleton:
    """既にある楽譜から骨組みを作る (検査用): 歌の声部の音符だけを空欄にする。"""
    parts: List[object] = []
    key, current, literal = "C", None, ""
    for line in abc.splitlines(keepends=True):
        bare = line.strip()
        if bare.startswith("V:"):
            current = bare[2:].split()[0]
        if bare.startswith("K:"):
            key = bare[2:].strip()
        if current != "Vocal" or re.match(r"^([A-Za-z]:|%|Z\d*\|)", bare) or not bare or bare.startswith("</"):
            literal += line
            continue
        units = 0
        for m in _ITEM.finditer(line.rstrip("\n")):
            text = m.group(0)
            if m.group(3):
                units += int(m.group(5) or 1)
                continue
            if units:
                parts += [literal, Cell(units, key=key)] if literal else [Cell(units, key=key)]
                literal, units = "", 0
            literal += text
        literal += "\n"
    return Skeleton(parts + ([literal] if literal else []), low=36, high=108, max_leap=36)


def selftest() -> None:
    """モデルを使わない検査: 実際の楽譜の歌の声部が、そこから作った骨組みにそのまま通ること。"""
    import json
    texts = [p.read_text(encoding="utf-8") for p in sorted((ROOT / "outputs").glob("*/*/transcription/score.abc"))]
    for p in sorted((ROOT / "outputs" / "acemusic").glob("*/events.jsonl")):
        abc = [json.loads(line) for line in open(p, encoding="utf-8")]
        abc = [e["text"] for e in abc if "abc" in (e.get("stage"), e.get("event")) and e.get("text")]
        texts += [abc[-1].replace("</abc>", "").rstrip() + "\n"] if abc else []
    checked = 0
    for text in texts:
        if "M:3/8" in text or "L:1/32" in text:               # 拍子が変わる譜・1/32 単位の譜は対象外
            continue
        sk = skeleton_of(text)
        cursor = Cursor(sk)
        states = cursor.start
        for k, ch in enumerate(text):
            following = cursor.advance(states, ch)
            if not following:
                raise SystemExit(f"rejected at {k}: {text[max(0, k - 60):k]!r} + {ch!r}\n{list(states)[:4]}")
            states = following
        assert cursor.finished(states), "not finished"
        bad = text.replace("c", "c2", 1) if "c" in text else None
        checked += 1
        print("ok", len(text), "chars,", len(read_voice(text)), "notes, wrong length rejected:",
              bad is not None and not cursor.finished(cursor.feed(cursor.start, bad)))
    print(f"{checked} scores pass")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    if ap.parse_args().selftest:
        selftest()
