# SPDX-License-Identifier: GPL-3.0-only
# Seed-VC (https://github.com/Plachtaa/seed-vc、GPL-3.0) の modules/diffusion_transformer.py にある計算を、速くなるように書き直したもの (2026-12-25)。
# もとのファイルの一部は Copyright (c) Meta Platforms, Inc. and affiliates。全文は LICENSES/GPL-3.0-only.txt、一覧は THIRD_PARTY.md
"""声の変換 (Seed-VC) の網を、同じ計算のまま速くする。voice_batch.py が使う。

- 隠す所の表を渡さない。1 曲ずつ変換するので、隠す所は初めから無い
- 位置の回転を、複素数の掛け算 1 回にする (元は掛け算 4 回と足し引き、並べ直し)
- 大きさをそろえる計算 (RMSNorm) と、時刻による強さの調整を、途中の写しを作らずに続けて行う
seed-vc のファイルには触らない。環境変数 SEED_VC_SPEED=0 なら何もしない。
"""
from __future__ import annotations

import os

import torch
import torch.nn.functional as F


def _attention(self, x, freqs_cis, mask, input_pos=None, context=None, context_freqs_cis=None):
    if context is not None or self.kv_cache is not None or self.n_head != self.n_local_heads:
        return self._slow(x, freqs_cis, mask, input_pos, context, context_freqs_cis)
    b, n, _ = x.shape
    q, k, v = self.wqkv(x).view(b, n, 3, self.n_head, self.head_dim).permute(2, 0, 3, 1, 4)
    turns = torch.view_as_complex(freqs_cis.float().contiguous())
    q, k = (torch.view_as_real(torch.view_as_complex(t.float().unflatten(-1, (-1, 2))) * turns).flatten(-2).to(v.dtype) for t in (q, k))
    return self.wo(F.scaled_dot_product_attention(q, k, v).transpose(1, 2).flatten(2))


def _even(x, eps: float):
    """x / sqrt(平均(x²) + eps)。足し上げる所は float32。"""
    size = torch.linalg.vector_norm(x, dim=-1, keepdim=True, dtype=torch.float32)
    return x * size.square_().div_(x.shape[-1]).add_(eps).rsqrt_()


def _norm(self, x):
    return _even(x, self.eps).mul_(self.weight)


def _shaped(self, input, embedding=None):
    if embedding is None:
        return self.norm(input)
    weight, bias = torch.split(self.project_layer(embedding), self.d_model, dim=-1)
    return torch.addcmul(bias.float(), _even(input, self.norm.eps), weight * self.norm.weight)


def speed_up(module) -> None:
    """seed-vc/modules/diffusion_transformer.py の網を、読み込む前に差し替える。"""
    if os.environ.get("SEED_VC_SPEED") == "0" or not torch.cuda.is_available():
        return
    module.Attention._slow = module.Attention.forward
    module.Attention.forward = _attention
    module.RMSNorm.forward = _norm
    module.AdaptiveLayerNorm.forward = _shaped
