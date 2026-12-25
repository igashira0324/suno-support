# SPDX-License-Identifier: Apache-2.0
# Copyright 2025 The ACESTEO Team
# ACE-Step 1.5 (https://github.com/ace-step/ACE-Step-1.5) の modeling_acestep_v15_base.py にある計算を、速くなるように書き直したもの (2026-12-25)。
# 全文は LICENSES/Apache-2.0.txt、一覧は THIRD_PARTY.md
"""ACE-Step 1.5 の本体 (DiT) を、同じ計算のまま速くする。

  masks   何も隠していない「全部見てよい」表を渡さない。表があると、注意の計算が毎回それを読んで足す
  blocks  近く (前後 128 コマ) だけを見る層は、近くだけを計算する。元は全部を計算してから、遠くを捨てている
  norms   平均の大きさでそろえる計算 (RMSNorm) を、メモリーを 7 回往復するやり方から 3 回に減らす
  mods    時刻による強さの調整 (掛けて足す) を、1 回の計算にまとめる

speed_up(decoder) で切り替わり、返ってきた関数を呼べば元に戻る。環境変数 ACE_DIT_SPEED=0 なら何もしない。
Windows の PyTorch には flash attention が入っていないので、鍵の数を減らした層 (GQA) を表なしで渡すと、いちばん遅い計算に落ちる。
それを避けるため、鍵を先に広げてから渡す。
"""
from __future__ import annotations

import os
import types

import torch
import torch.nn.functional as F

PARTS = ("masks", "blocks", "norms", "mods")
BLOCK = 256                                       # 近くだけを見る層の、一度に計算するコマ数


def _wide(x: torch.Tensor, n: int) -> torch.Tensor:
    """鍵と値を、質問の頭の数に合わせて広げる (B, h, L, d) → (B, h·n, L, d)"""
    if n == 1:
        return x
    b, h, length, d = x.shape
    return x[:, :, None].expand(b, h, n, length, d).reshape(b, h * n, length, d)


def _near(q: torch.Tensor, k: torch.Tensor, v: torch.Tensor, window: int, scale: float) -> torch.Tensor:
    """各コマが前後 window コマだけを見る注意。BLOCK コマずつに分け、それぞれ前後 window コマを足した範囲だけを計算する。"""
    b, h, length, d = q.shape
    blocks = -(-length // BLOCK)
    pad = blocks * BLOCK - length
    span = BLOCK + 2 * window
    q = F.pad(q, (0, 0, 0, pad)).reshape(b, h, blocks, BLOCK, d).transpose(1, 2).reshape(b * blocks, h, BLOCK, d)
    k, v = (F.pad(x, (0, 0, window, window + pad)).unfold(2, span, BLOCK).permute(0, 2, 1, 4, 3).reshape(b * blocks, h, span, d) for x in (k, v))
    here = torch.arange(BLOCK, device=q.device)[:, None] - (torch.arange(span, device=q.device)[None] - window)
    at = torch.arange(blocks, device=q.device)[:, None] * BLOCK + torch.arange(span, device=q.device)[None] - window
    seen = (here.abs() <= window)[None] & ((at >= 0) & (at < length))[:, None]
    seen = seen | ~seen.any(-1, keepdim=True)     # はみ出した所の行は、あとで捨てる。0 で割らないようにだけしておく
    mask = torch.zeros(seen.shape, dtype=q.dtype, device=q.device).masked_fill_(~seen, torch.finfo(q.dtype).min)[:, None].repeat(b, 1, 1, 1)
    out = F.scaled_dot_product_attention(q, k, v, attn_mask=mask, scale=scale)
    return out.reshape(b, blocks, h, BLOCK, d).transpose(1, 2).reshape(b, h, blocks * BLOCK, d)[:, :, :length]


def _attention(module, q, k, v, mask, dropout=0.0, scaling=None, blocks=False, **_):
    n = module.num_key_value_groups
    k, v = _wide(k, n), _wide(v, n)
    window = None if module.is_cross_attention else module.sliding_window
    if window is None:                            # decoder は padding の表を必ず None にするので、残るのは「全部見てよい」表だけ
        out = F.scaled_dot_product_attention(q, k, v, scale=scaling)
    elif blocks and q.shape[2] > BLOCK + 2 * window:
        out = _near(q, k, v, window, scaling)
    else:
        out = F.scaled_dot_product_attention(q, k, v, attn_mask=mask[..., :k.shape[-2]], scale=scaling)
    return out.transpose(1, 2).contiguous(), None


def _rms(self, x: torch.Tensor) -> torch.Tensor:
    """x / sqrt(平均(x²) + eps) × 重み。float32 で足し上げる所は元と同じで、途中の float32 の写しを作らない。"""
    size = torch.linalg.vector_norm(x, dim=-1, keepdim=True, dtype=torch.float32)
    size = size.square_().div_(x.shape[-1]).add_(self.variance_epsilon).rsqrt_()
    return torch.mul(x, size, out=torch.empty_like(x)).mul_(self.weight)


def speed_up(decoder, parts=PARTS):
    """decoder (AceStepDiTModel) を速い計算に切り替える。返り値を呼べば元に戻る。"""
    if os.environ.get("ACE_DIT_SPEED") == "0":
        return lambda: None
    undo = []
    from transformers.modeling_utils import ALL_ATTENTION_FUNCTIONS
    if "masks" in parts:
        kind, config = "sdpa_near" if "blocks" in parts else "sdpa_plain", decoder.config
        ALL_ATTENTION_FUNCTIONS[kind] = lambda *a, **kw: _attention(*a, blocks="blocks" in parts, **kw)
        attentions = [x for layer in decoder.layers for x in (layer.self_attn, getattr(layer, "cross_attn", None)) if x is not None]
        own = types.SimpleNamespace()             # 設定はほかの部分 (歌詞や声の読み取り) と共有なので、注意の計算だけが見る写しを渡す
        import copy
        own = copy.copy(config)
        own._attn_implementation = kind
        for m in attentions:
            undo.append((m, "config", m.config))
            m.config = own
    if "norms" in parts:
        for m in decoder.modules():
            if type(m).__name__ == "Qwen3RMSNorm":
                m.forward = types.MethodType(_rms, m)
                undo.append((m, "forward", None))
    if "mods" in parts:
        for layer in decoder.layers:
            layer.forward = types.MethodType(_layer, layer)
            undo.append((layer, "forward", None))

    def back():
        for m, name, old in undo:
            if old is None:
                m.__dict__.pop(name, None)
            else:
                setattr(m, name, old)
    return back


def _shaped(x, shift, scale):
    """x × (1 + scale) + shift を 1 回で。元は掛け算と足し算で 2 往復し、間で bf16 に丸めている (差は bf16 の丸め 1 回ぶん)。"""
    return torch.addcmul(shift, x, 1 + scale)


def _layer(self, hidden_states, position_embeddings, temb, attention_mask=None, position_ids=None, past_key_value=None, output_attentions=False, use_cache=False,
           cache_position=None, encoder_hidden_states=None, encoder_attention_mask=None, **kwargs):
    shift1, scale1, gate1, shift2, scale2, gate2 = (self.scale_shift_table + temb).chunk(6, dim=1)
    kind = hidden_states.dtype
    got, seen = self.self_attn(hidden_states=_shaped(self.self_attn_norm(hidden_states), shift1, scale1).type_as(hidden_states), position_embeddings=position_embeddings,
                               attention_mask=attention_mask, position_ids=position_ids, output_attentions=output_attentions, use_cache=False, past_key_value=None, **kwargs)
    hidden_states = torch.addcmul(hidden_states, got, gate1).to(kind)
    crossed = None
    if self.use_cross_attention:
        got, crossed = self.cross_attn(hidden_states=self.cross_attn_norm(hidden_states).type_as(hidden_states), encoder_hidden_states=encoder_hidden_states,
                                       attention_mask=encoder_attention_mask, past_key_value=past_key_value, output_attentions=output_attentions, use_cache=use_cache, **kwargs)
        hidden_states = hidden_states + got
    got = self.mlp(_shaped(self.mlp_norm(hidden_states), shift2, scale2).type_as(hidden_states))
    hidden_states = torch.addcmul(hidden_states, got, gate2).to(kind)
    return (hidden_states, seen, crossed) if output_attentions else (hidden_states,)
