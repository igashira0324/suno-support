"""採譜の AI (SheetSage2) を読み込み、聴かせ、書かせ、答えの書き方に直す。yue2/.venv-sheetsage2 で動かす。"""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
KIT = ROOT / "yue2"
os.environ.setdefault("HF_HOME", str(KIT / ".hf-cache"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
import torch  # noqa: E402

from ear_score import score  # noqa: E402, F401

SR, WINDOW = 24000, 300
TASKS = ("timestamp", "downbeat_meter", "structure", "key", "chord_full", "melody_full")


def load(weights: Path | None = None, device: str = "cuda"):
    """weights = 学習した読み手 (デコーダー) の重み。省くと元のまま。"""
    from transformers import AutoModel
    torch.set_num_threads(2)
    model = AutoModel.from_pretrained(str(KIT / "models/SheetSage2"), trust_remote_code=True, local_files_only=True, base_model_path=str(KIT / "models/MERT-v2-FullSong")).eval()
    if weights:
        from safetensors.torch import load_file
        missing = model.load_state_dict(load_file(str(weights)), strict=False)
        assert not missing.unexpected_keys, missing.unexpected_keys[:4]
    return model.to(device)


def part(model, name: str):
    """モデルに付いているプログラムの部品 (generation_sheetsage2 など)"""
    return importlib.import_module(type(model).__module__.rsplit(".", 1)[0] + "." + name)


@torch.inference_mode()
def listen(model, sounds: list) -> torch.Tensor:
    """波形 (24 kHz) の並び → 聴き取った中身 [曲, 7500, 512]。1 曲ずつ聴く。"""
    out = []
    for y in sounds:
        y = torch.from_numpy(np.asarray(y, np.float32))[None].to(next(model.parameters()).device)
        with torch.autocast("cuda", torch.bfloat16):
            out.append(model.encode(y[:, :SR * WINDOW]).to(torch.float16))
    return torch.cat(out)


@torch.inference_mode()
def write(model, memory: torch.Tensor, seconds: float) -> list:
    """聴き取った中身 → 書いた記号の並び (曲ごと)"""
    blank = torch.zeros(len(memory), 2048, device=memory.device)
    return part(model, "generation_sheetsage2").constrained_prompt_generate_batch(model, blank, TASKS, model.max_output_seq_len, memory=memory, stop_time_seconds=seconds)


def notes(model, tokens) -> tuple[list, list]:
    """書いた記号 → 旋律 [(始まり秒, 終わり秒, 高さ)] と、拍 [秒]"""
    gen = part(model, "generation_sheetsage2")
    decoded, _ = gen.decode_generated_tokens(model.tokenizer, tokens, "audio")
    clock = gen.event_time_map(decoded, WINDOW)
    tune = [(clock(e["subbeat"]), clock(e["subbeat"] + n["duration_steps"]), n["pitch"]) for e in decoded["events"] for n in e["values"].get("melody") or []]
    return tune, [e["values"]["timestamp"] for e in decoded["events"] if "timestamp" in e["values"]]


def answer(tokenizer, info: dict) -> tuple[list, list]:
    """練習曲の答え → このモデルの書き方の記号の並びと、記号ごとの「答えに自信があるか」。
    拍ごとに時刻と位置、小節の頭ごとに和音、変わり目に区間の名前を書く。info["fill"] = 自信の無い所に、とりあえず書いておく音、info["sure"] = 自信のある所 (無ければ全部)"""
    clock, end = info["clock"], 16 * info["bars"]
    tune, names, parts = {u: (d, p) for u, d, p in [*info.get("fill", []), *info["tune"]]}, dict(map(tuple, info["chords"])), dict(map(tuple, info["sections"]))
    sure = np.zeros(end + 1, bool) if "sure" in info else np.ones(end + 1, bool)
    for a, b in info.get("sure", []):
        sure[a:b] = True
    out, before, now = tokenizer.prompt_prefix(TASKS), 0, "N"
    marks = [True] * len(out)
    for u in range(end + 1):
        field = []
        if u % 4 == 0:
            field.append(tokenizer.time_id_to_token(min(max(round(clock[u] * tokenizer.time_hz), 0), tokenizer.n_time_tokens - 1)))
            field += [tokenizer.meter_to_token(4, 4)] if u == 0 else []
            field.append(tokenizer.eighth_position_to_token(u % 16 // 2))
        if u in parts and u < end:
            field.append(tokenizer.structure_to_token(parts[u]))
        if u == 0:
            field.append(tokenizer.key_to_token(info["key"]))
        changed, now = names.get(u, now) != now, names.get(u, now)
        if (changed or u % 16 == 0) and u < end:
            field.append(tokenizer.chord_full_to_token(now))
        if u in tune:
            long, pitch = tune[u]
            size = int(np.digitize(long, tokenizer.duration_boundaries))
            field.append(tokenizer.pitch_to_token(pitch, track=1, full_melody=True))
            field += [tokenizer.duration_bin_to_token(size)] if size else []
        if field:
            field = tokenizer.subbeat_shift_to_tokens(u - before) + field
            out += field
            marks += [bool(sure[u])] * len(field)
            before = u
    return out + [tokenizer.eos_token], marks + [True]


def truth(info: dict) -> list:
    """練習曲の答えの旋律 [(始まり秒, 終わり秒, 高さ)]"""
    clock = info["clock"]
    return [(clock[u], clock[min(u + d, len(clock) - 1)], p) for u, d, p in info["tune"]]
