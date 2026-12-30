"""採譜の AI の「書く」部分 (デコーダー) だけを、答えの分かっている練習曲で学習させる (yue2/.venv-sheetsage2、GPU)。

  train.py <名前> --sets a,b [--real real] [--steps 2000] [--batch 4] [--rate 3e-5] [--keep 0.5] [--resume]

旋律の記号 (進み・高さ・長さ) は、練習曲の答えを教える。own.py で書かせたものがある曲では、ところどころをその書きまちがいに差し替えて見せ、そこから正しい旋律へ戻ることも教える (--own)。拍・和音・調は、答えと元の AI の答えの両方に近づける (--keep = 元の AI に合わせる割合)。
区間の名前は、練習曲では意味が無いので、元の AI に合わせるだけにする。旋律の高さも、教えるのは音の名前だけで、オクターブは元の AI に合わせる (--octave)。--real は、元の AI が書いた本物の曲で、覚えていることを忘れさせないために混ぜる。
500 回ごとに、途中の重みを runs/<名前>/ に残す。止まっても --resume で続きからできる。"""
from __future__ import annotations

import argparse
import copy
import json
import math
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]
import ear  # noqa: E402
import torch  # noqa: E402
from splice import SKIP as BORROWED, Rows, plan, splice  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from torch.utils.checkpoint import checkpoint  # noqa: E402

STORE = Path("F:/AItool-cache/lead_ear")
SKIP, MELODY, FIELD, FREE = 0, 1, 2, 3                              # 教えない / 答えだけ / 答えと元の AI / 元の AI だけ


def kinds(tokenizer) -> np.ndarray:
    """記号の番号 → 種類。旋律 (進み・高さ・長さ) か、拍や和音か、区間の名前か"""
    out = np.full(tokenizer.n_tokens, FIELD, np.int64)
    for a, b, what in ((tokenizer.subbeat_shift_token_start, tokenizer.subbeat_shift_token_end, MELODY), (tokenizer.pitch_token_start, tokenizer.pitch_token_end, MELODY),
                       (tokenizer.duration_token_start, tokenizer.duration_token_end, MELODY), (tokenizer.structure_token_start, tokenizer.structure_token_end, FREE)):
        out[a:b] = what
    return out


class Songs:
    """(聴き取った中身, 記号の並び, 記号ごとの印 (1 = 答えに自信がある、0 = 無い), AI 自身が書いたもの (own.py。無ければ None)) を、1 曲ずつ返す"""

    def __init__(self, tokenizer, sets: list, real: str, own: float = 0.0):
        self.tokenizer, self.own_share, self.items = tokenizer, own, []
        for name in sets:
            for f in sorted((STORE / name).glob("*.tokens.npy")):      # 本物の曲を動かしたもの (turn.py)、本物の曲に音を足したもの (noisy.py)
                tokens = np.load(f)
                self.items.append(self._item(f.with_name(f.name.replace(".tokens.npy", ".mem.npy")), tokens, np.ones(len(tokens), np.int8)))
            for f in sorted((STORE / name).glob("*.json")):
                if f.with_suffix(".mem.npy").exists():
                    self.items.append(self._item(f.with_suffix(".mem.npy"), *ear.answer(tokenizer, json.loads(f.read_text(encoding="utf-8")))))
        self.wrong = [x for x in self.items if x[3]]
        self.real = [(f.with_name(f.name.replace(".tokens.npy", ".mem.npy")), tokens := np.load(f), np.zeros(len(tokens), np.int8), None) for name in real.split(",") for f in sorted((STORE / name).glob("*.tokens.npy"))] if real else []

    def _item(self, memory: Path, tokens, marks) -> tuple:
        tokens, marks, kept, extra = np.asarray(tokens, np.int64), np.asarray(marks, np.int8), memory.with_name(memory.name.replace(".mem.", ".own.")), None
        if self.own_share and kept.exists():
            right, told = Rows(self.tokenizer, tokens), Rows(self.tokenizer, np.load(kept))
            gap, wrong = plan(right, told)
            extra = (right, told, gap, wrong) if (gap > -10 ** 6).mean() > 0.3 and wrong.any() else None
        return memory, tokens, marks, extra

    def batch(self, rng: random.Random, size: int, real_share: float) -> list:
        """own の割合だけ、AI 自身の書きまちがいを差し替えた曲にする"""
        out = []
        for _ in range(size):
            if self.real and rng.random() < real_share:
                out.append(rng.choice(self.real))
            elif self.wrong and rng.random() < self.own_share:
                memory, _, marks, extra = rng.choice(self.wrong)
                out.append((memory, *splice(np.random.default_rng(rng.getrandbits(48)), self.tokenizer, extra[0], marks, *extra[1:]), None))
            else:
                out.append(rng.choice(self.items))
        return out


def slip(rng, given: np.ndarray, what: np.ndarray, pitches: tuple) -> np.ndarray:
    """書いたつもりの続きに、わざとまちがいを混ぜる (教える答えは正しいまま)。自分の書きまちがいに引きずられず、音を聴き直すようにするため。
    ところどころの数小節を 1 オクターブずらし、たまに高さを 1 つ変える。"""
    out, low, high = given.copy(), *pitches
    notes = np.flatnonzero((given >= low) & (given < high) & (what == MELODY))
    if len(notes) < 40:
        return out
    for _ in range(int(rng.integers(0, 6))):
        a = int(rng.integers(len(notes)))
        out[notes[a:a + int(rng.integers(4, 40))]] += int(rng.choice((12, -12)))
    odd = notes[rng.random(len(notes)) < 0.02]
    out[odd] += rng.integers(-5, 6, len(odd))
    wrong = (out < low + 21) | (out >= high - 19)                  # 弾けない高さには動かさない
    out[notes] = np.where(wrong[notes], given[notes], out[notes])
    return out


def pack(items: list, kind: np.ndarray, prompt: int, pad: int, device: str, pitches: tuple = (), rng=None):
    long = min(max(len(x[1]) for x in items), 5120)          # 書ける長さの上限
    ids, what = np.full((len(items), long), pad, np.int64), np.zeros((len(items), long), np.int64)
    for k, (_, tokens, marks, _) in enumerate(items):
        tokens, marks = tokens[:long], marks[prompt:long]
        ids[k, :len(tokens)] = tokens
        what[k, prompt:len(tokens)] = np.where(marks == 1, kind[tokens[prompt:]], np.where(marks == BORROWED, SKIP, FREE))
    given = np.stack([slip(rng, i, w, pitches) for i, w in zip(ids, what)]) if rng is not None else ids
    memory = torch.from_numpy(np.stack([np.load(x[0]) for x in items])).to(device)
    return memory, *(torch.from_numpy(x).to(device) for x in (given, ids, what))


CHUNK = 2048                                                       # 記号の表は 3 万あるので、少しずつ計算する (GPU のメモリーのため)


def _told(hidden, table, goal, older, before, first: int):
    """答えとの差と、当たったか。first = 楽器の旋律の高さの記号の先頭 (0 なら、オクターブも答えどおりに教える)。
    高さは「音の名前」だけを答えから教え、どのオクターブで書くかは、元の AI に合わせる。自作の旋律のオクターブまで教えると、本物の曲で、途中から 1 オクターブ低く書くようになった (2026-12-30)。"""
    logits = F.linear(hidden.float(), table)
    each, best = F.cross_entropy(logits, goal, reduction="none"), logits.argmax(-1)
    hit, tone = (best == goal).float(), goal - first
    rows = torch.nonzero((tone >= 0) & (tone < 128)).squeeze(-1) if first else ()
    if len(rows):
        other = (torch.arange(128, device=goal.device) - tone[rows, None]) % 12 != 0
        now = logits[rows, first:first + 128].masked_fill(other, -1e4)
        then = F.linear(older[rows].float(), before[first:first + 128]).masked_fill(other, -1e4)
        named = logits[rows].logsumexp(-1) - now.logsumexp(-1)
        now, then = F.log_softmax(now, -1), F.log_softmax(then, -1)
        each = each.index_put((rows,), named + (then.exp() * (then - now)).sum(-1))
        hit = hit.index_put((rows,), ((best[rows] >= first) & (best[rows] < first + 128) & ((best[rows] - goal[rows]) % 12 == 0)).float())
    return each, hit


def _apart(hidden, table, older, before):
    now, then = F.log_softmax(F.linear(hidden.float(), table), -1), F.log_softmax(F.linear(older.float(), before), -1)
    return (then.exp() * (then - now)).sum(-1)


def losses(model, base, memory, given, ids, what, keep: float, first: int = 0):
    """答えとの差と、元の AI との差。返すのは (学習に使う値, 旋律の当たり %, 旋律の差, 元の AI との差)"""
    pad = model.tokenizer.pad_token
    with torch.autocast("cuda", torch.bfloat16):
        hidden = model.decoder(input_ids=given[:, :-1], attention_mask=ids[:, :-1] != pad, encoder_hidden_states=memory, use_cache=False, return_dict=True).last_hidden_state
        with torch.no_grad():
            older = base["decoder"](input_ids=given[:, :-1], attention_mask=ids[:, :-1] != pad, encoder_hidden_states=memory, use_cache=False, return_dict=True).last_hidden_state
    what, goal, table = what[:, 1:], ids[:, 1:], model.output_projection.weight
    taught, held = (what == MELODY) | (what == FIELD), (what == FIELD) | (what == FREE)
    parts = [checkpoint(_told, h, table, g, o, base["output"], first, use_reentrant=False) for h, g, o in zip(hidden[taught].split(CHUNK), goal[taught].split(CHUNK), older[taught].split(CHUNK))]
    each, hits = (torch.cat([p[k] for p in parts]) if parts else hidden.new_zeros(0).float() for k in (0, 1))
    melody = what[taught] == MELODY
    main = (each * torch.where(melody, 1.0, 1.0 - keep)).sum() / max(1, int(taught.sum()))
    same = hidden.new_zeros(()).float()
    if held.any():                                                 # 本物の曲と区間の名前は 1、練習曲の拍や和音は keep の重みで、元の AI に合わせる
        weight = torch.where(what[held] == FREE, 1.0, keep)
        apart = torch.cat([checkpoint(_apart, h, table, o, base["output"], use_reentrant=False) for h, o in zip(hidden[held].split(CHUNK), older[held].split(CHUNK))])
        same = (apart * weight).sum() / max(1, int(held.sum()))
    seen = melody.any()
    return main + same, hits[melody].mean().item() * 100 if seen else float("nan"), each[melody].mean().item() if seen else float("nan"), same.item()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("--sets", required=True)
    ap.add_argument("--real", default="", help="元の AI の読みのまま覚えておかせる曲の組 (, で区切って並べる)")
    ap.add_argument("--share", type=float, default=0.2, help="本物の曲を混ぜる割合")
    ap.add_argument("--check", default="test", help="学習に使わない、答え合わせ用の組")
    ap.add_argument("--steps", type=int, default=2000)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--rate", type=float, default=3e-5)
    ap.add_argument("--keep", type=float, default=0.5)
    ap.add_argument("--slip", type=int, default=1, help="書いたつもりの続きに、わざとまちがいを混ぜる (0 で混ぜない)")
    ap.add_argument("--own", type=float, default=0.5, help="練習曲のうち、AI 自身の書きまちがい (own.py) を途中に差し替えて見せる割合")
    ap.add_argument("--octave", choices=("answer", "base"), default="base", help="どのオクターブで書くかを、答えから教える (answer) か、元の AI に合わせる (base) か")
    ap.add_argument("--every", type=int, default=500)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    from gpu_turn import Lease
    from safetensors.torch import load_file, save_file
    out = STORE / "runs" / args.name
    out.mkdir(parents=True, exist_ok=True)
    with Lease(purpose="採譜の学習 (lead_ear)"):
        model = ear.load()
        model.encoder = None                                       # 聴く部分は使わない (中身はしまってある)
        torch.cuda.empty_cache()
        tokenizer, prompt = model.tokenizer, len(model.tokenizer.prompt_prefix(ear.TASKS))
        kind, first_pitch = kinds(tokenizer), tokenizer.pitch_token_start + 128 if args.octave == "base" else 0
        base = {"decoder": copy.deepcopy(model.decoder).eval().requires_grad_(False), "output": model.output_projection.weight.detach().clone()}
        songs, check = Songs(tokenizer, args.sets.split(","), args.real, args.own), Songs(tokenizer, [args.check], "")
        model.requires_grad_(False)
        model.decoder.requires_grad_(True)                         # 記号の表 (token_embedding) は decoder と共有
        params = [p for p in model.parameters() if p.requires_grad]
        print(f"練習曲 {len(songs.items)} (うち、AI 自身の書いたものがある曲 {len(songs.wrong)})、本物の曲 {len(songs.real)}、答え合わせ {len(check.items)}。学習する数 {sum(p.numel() for p in params) / 1e6:.0f} M", flush=True)
        names = [n for n, p in model.named_parameters() if p.requires_grad]
        assert model.decoder.embed_tokens.weight is model.token_embedding.weight is model.output_projection.weight
        opt = torch.optim.AdamW(params, lr=args.rate, betas=(0.9, 0.98), weight_decay=0.01, fused=True)
        pace = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1, (s + 1) / 100) * (0.05 + 0.95 * 0.5 * (1 + math.cos(math.pi * min(1, s / args.steps)))))
        first, state = 0, out / "state.pt"
        if args.resume and state.exists():
            kept = torch.load(state, map_location="cuda", weights_only=True)
            model.load_state_dict(kept["model"], strict=False)
            opt.load_state_dict(kept["opt"])
            pace.load_state_dict(kept["pace"])
            first = kept["step"]
        log, rng, seen, began = open(out / "log.txt", "a", encoding="utf-8"), random.Random(first + 1), [], time.time()

        def say(text: str) -> None:
            print(text, flush=True)
            log.write(text + "\n")
            log.flush()

        def examine(step: int) -> None:
            model.eval()
            with torch.no_grad():
                found = [losses(model, base, *pack(check.items[k:k + args.batch], kind, prompt, tokenizer.pad_token, "cuda"), args.keep, first_pitch)[1:] for k in range(0, len(check.items), args.batch)]
            say(f"  {step:5d} 回: 答え合わせ用の曲で、旋律の当たり {np.mean([f[0] for f in found]):.2f} %、差 {np.mean([f[1] for f in found]):.4f}、元の AI との差 {np.mean([f[2] for f in found]):.4f}")

        examine(first)
        ahead, noise = ThreadPoolExecutor(1), np.random.default_rng(first + 7) if args.slip else None
        pitches = (tokenizer.pitch_token_start + 128, tokenizer.pitch_token_end)      # 楽器の旋律の高さの記号
        ready = lambda: ahead.submit(pack, songs.batch(rng, args.batch, args.share), kind, prompt, tokenizer.pad_token, "cpu", pitches, noise)  # noqa: E731
        coming = ready()
        for step in range(first, args.steps):
            model.train()
            memory, given, ids, what = (x.to("cuda") for x in coming.result())
            coming = ready()
            loss, *told = losses(model, base, memory, given, ids, what, args.keep, first_pitch)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step()
            pace.step()
            opt.zero_grad(set_to_none=True)
            seen.append(told)
            if step % 100 == 99:
                say(f"{step + 1:5d}/{args.steps} {time.time() - began:.0f} 秒 旋律の当たり {np.nanmean([s[0] for s in seen]):.2f} %、差 {np.nanmean([s[1] for s in seen]):.4f}、元の AI との差 {np.mean([s[2] for s in seen]):.4f}、GPU {torch.cuda.max_memory_allocated() / 2 ** 30:.1f} GB")
                seen = []
            if (step + 1) % args.every == 0 or step + 1 == args.steps:
                examine(step + 1)
                weights = {n: p.detach().cpu().contiguous() for n, p in model.named_parameters() if n in names}
                save_file(weights, str(out / f"{step + 1:06d}.safetensors"))
                part = state.with_suffix(".part")
                torch.save({"model": weights, "opt": opt.state_dict(), "pace": pace.state_dict(), "step": step + 1}, part)
                part.replace(state)


if __name__ == "__main__":
    main()
