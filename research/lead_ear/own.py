"""練習曲を、学習前 (か途中) の AI 自身に書かせて、とっておく。学習のとき、その「自分の書きまちがい」を途中までの続きとして見せ、そこから正しい旋律へ戻ることを教える (splice.py)。

  own.py <組の名前,…> [--weights 学習した重み] [--limit 組ごとの曲の数] [--stop 160]      <番号>.own.npy (yue2/.venv-sheetsage2、GPU。160 秒ぶんで 1 曲 1 秒くらい)

なぜ要るか: 一度伴奏の刻みを書き始めると、自分の書いた続きに引きずられて、旋律へ戻れなくなる (曲 8)。正しい続きだけを見せて学習させても、この形は直らない。
付いてくるプログラム (constrained_prompt_generate_batch) は 1 曲ずつ記号の決まりを調べるので遅い。ここでは決まりを表にして、16 曲をまとめて書かせる。書く中身は同じ (test_splice.py)。"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]
import ear  # noqa: E402
import torch  # noqa: E402

STORE = Path("F:/AItool-cache/lead_ear")
KINDS = ("subbeat_shift", "time", "meter", "eighth_position", "structure", "key", "chord_full", "pitch", "duration", "eos", "other")


def grammar(tokenizer) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """記号の決まりを表にする。(いまの状態で書いてよい記号 [状態, 記号], 次の状態 [状態, 種類], 記号の種類 [記号])。
    状態 0〜4 = 進みを書いている (4 = もう続けて書けない)、5〜10 = 時刻・位置・区間・調・和音・音 (長さまで) を書き終えた、11 = 拍子を書いた、12 = 音の高さを書いた"""
    t, kind = tokenizer, np.full(tokenizer.n_tokens, KINDS.index("other"))
    ends = {"subbeat_shift": (t.subbeat_shift_token_start, t.subbeat_shift_token_end), "time": (t.time_token_start, t.time_token_end), "meter": (t.meter_token_start, t.meter_token_end),
            "eighth_position": (t.eighth_position_token_start, t.eighth_position_token_end), "structure": (t.structure_token_start, t.structure_token_end), "key": (t.key_token_start, t.key_token_end),
            "chord_full": (t.full_chord_token_start, t.full_chord_token_end), "pitch": (t.pitch_token_start, t.pitch_token_end), "duration": (t.duration_token_start, t.duration_token_end), "eos": (t.eos_token, t.eos_token + 1)}
    for name, (a, b) in ends.items():
        kind[a:b] = KINDS.index(name)
    starts = ("time", "meter", "eighth_position", "structure", "key", "chord_full", "pitch")
    after = {5: starts[1:], 6: starts[3:], 7: starts[4:], 8: starts[5:], 9: starts[6:], 10: starts[6:]}      # その欄より後ろの欄だけを書ける。音は続けて書ける
    legal, then = np.zeros((13, tokenizer.n_tokens), bool), np.zeros((13, len(KINDS)), np.int64)
    done = {"time": 5, "eighth_position": 6, "structure": 7, "key": 8, "chord_full": 9, "duration": 10, "meter": 11, "pitch": 12}
    for s in range(13):
        ok = {0: starts, 1: starts, 2: starts, 3: starts, 4: starts, **after, 11: ("eighth_position",), 12: ("duration", "pitch")}[s]
        ok = [*ok, *(["subbeat_shift"] if s != 4 else []), *(["eos"] if s > 4 else [])]
        legal[s] = np.isin(kind, [KINDS.index(n) for n in ok])
        for k, name in enumerate(KINDS):
            then[s, k] = (s + 1 if s < 4 else 4 if s == 4 else 1) if name == "subbeat_shift" else done.get(name, s)
    return legal, then, kind


def within(share: float = 0.6) -> None:
    """GPU のメモリを、この割合までしか使わない。1 記号ごとに少しずつ長い置き場を取り直すので、上限が無いと、使い終えた置き場が貯まって 12 GB からあふれ、100 倍遅くなる (エラーは出ない)"""
    torch.cuda.set_per_process_memory_fraction(share)


@torch.inference_mode()
def write(model, memory: torch.Tensor, stop: float, tables: tuple) -> list:
    """聴き取った中身 [曲, 7500, 512] → 書いた記号の並び (曲ごと)。stop 秒の拍まで書いたら終える"""
    t, dev = model.tokenizer, memory.device
    legal, then, kind = (torch.from_numpy(x).to(dev) for x in tables)
    prefix = t.prompt_prefix(ear.TASKS)
    ids = torch.tensor([prefix] * len(memory), device=dev)
    state, over = torch.zeros(len(memory), dtype=torch.long, device=dev), torch.zeros(len(memory), dtype=torch.bool, device=dev)
    last = t.time_token_start + round(stop * t.time_hz)
    past, given, out = None, ids, [ids]
    for step in range(model.max_output_seq_len - len(prefix)):
        with torch.autocast("cuda", torch.bfloat16):
            logits, past = model.decode(memory, given, use_cache=True, past_key_values=past)
        best = logits[:, -1].float().masked_fill(~legal[state], float("-inf")).argmax(-1)
        best = torch.where(over, t.pad_token, best)
        state = then[state, kind[best]]
        out.append(best[:, None])
        over = over | (best == t.eos_token) | ((best >= last) & (best < t.time_token_end) & (best >= t.time_token_start))
        given = best[:, None]
        if step % 32 == 31 and bool(over.all()):
            break
    rows = torch.cat(out, 1).cpu().numpy()
    return [np.append(r[(r != t.pad_token) & (r != t.eos_token)], t.eos_token) for r in rows]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sets")
    ap.add_argument("--weights", type=Path)
    ap.add_argument("--limit", type=int, default=10 ** 6)
    ap.add_argument("--stop", type=float, default=160.0)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--share", default="0/1", help="i/n: n 曲ごとの i 番目だけ (重みを替えて書かせるとき)")
    args = ap.parse_args()
    from gpu_turn import Lease
    part, n = map(int, args.share.split("/"))
    todo = [f for name in args.sets.split(",") for f in sorted((STORE / name).glob("?????.mem.npy"))[:args.limit][part::n] if not f.with_name(f.name.replace(".mem.", ".own.")).exists()]
    with Lease(purpose="採譜の学習 (lead_ear)"):
        within()
        model, began = ear.load(args.weights), time.time()
        model.encoder = None
        tables = grammar(model.tokenizer)
        for k in range(0, len(todo), args.batch):
            group = todo[k:k + args.batch]
            memory = torch.from_numpy(np.stack([np.load(f) for f in group])).to("cuda")
            for f, tokens in zip(group, write(model, memory, args.stop, tables)):
                np.save(f.with_name(f.name.replace(".mem.", ".own.")), tokens.astype(np.int32))
            print(f"{k + len(group)}/{len(todo)} {time.time() - began:.0f} 秒、GPU 最大 {torch.cuda.max_memory_allocated() / 2 ** 30:.1f} GB (取り置き {torch.cuda.max_memory_reserved() / 2 ** 30:.1f} GB)", flush=True)


if __name__ == "__main__":
    main()
