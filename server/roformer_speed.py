# SPDX-License-Identifier: MIT
# Copyright (c) 2023 karaokenerds (audio-separator)、Copyright (c) 2023 Phil Wang (BS-RoFormer)
# audio-separator の uvr_lib_v5/roformer にある計算を、速くなるように書き直したもの (2026-12-25)。全文は LICENSES/MIT.txt、一覧は THIRD_PARTY.md
"""歌声分離の網 (audio-separator の RoFormer) を、同じ計算のまま速くする。separation.py が、モデルを読み込んだあとに呼ぶ。

RTX 3060 で測ると、時間の半分以上は行列の積でなく、大きな表を何度も読み書きする細かい計算だった。そこを減らす。
- 位置の回転: 掛け算 4 回・符号の反転・並べ替え・足し算・つなぎ直しを、複素数の掛け算 1 回にする (式は同じ)
- 大きさをそろえる計算 (RMSNorm): 途中の写しを作らない
変えるのは読み込んだモデルだけで、ライブラリーのファイルには触らない。環境変数 ROFORMER_SPEED=0 なら何もしない。
"""
from __future__ import annotations

import os
import types


def _turns(rotary, length: int, device):
    """位置ごとの回転を複素数で。長さごとに 1 回だけ作る。"""
    import torch
    from audio_separator.separator.uvr_lib_v5.roformer.rotary import _float32_frequencies
    kept = rotary.__dict__.setdefault("_turns", {})
    if (length, device) not in kept:
        with torch.autocast(device.type, enabled=False):
            angle = _float32_frequencies(rotary, seq_len=length, device=device)[:, 0::2]
            kept[length, device] = torch.polar(torch.ones_like(angle), angle)
    return kept[length, device]


def _attention(self, x):
    import torch
    x = self.norm(x)
    b, n, _ = x.shape
    q, k, v = self.to_qkv(x).view(b, n, 3, self.heads, -1).permute(2, 0, 3, 1, 4)
    if self.rotary_embed is not None:
        kind, turns = q.dtype, _turns(self.rotary_embed, n, q.device)
        q, k = (torch.view_as_real(torch.view_as_complex(t.float().unflatten(-1, (-1, 2))) * turns).flatten(-2).to(kind) for t in (q, k))
    out = self.attend(q, k, v)
    out = out * self.to_gates(x).transpose(1, 2).unsqueeze(-1).sigmoid()
    return self.to_out(out.transpose(1, 2).flatten(2))


def _norm(self, x):
    import torch
    size = torch.linalg.vector_norm(x, dim=-1, keepdim=True, dtype=torch.float32).clamp_min_(1e-12)
    return (x * (self.scale / size)).mul_(self.gamma)


def speed_up(separator):
    """audio-separator が読み込んだ網を、速い計算に切り替える。RoFormer でないモデルや、NVIDIA の GPU でないときは何もしない。返り値を呼べば元に戻る。"""
    net = getattr(getattr(separator, "model_instance", None), "model_run", None)
    if net is None or os.environ.get("ROFORMER_SPEED") == "0":
        return lambda: None
    import torch
    if not isinstance(net, torch.nn.Module) or next(net.parameters()).device.type != "cuda":
        return lambda: None
    from audio_separator.separator.uvr_lib_v5.roformer import bs_roformer, mel_band_roformer
    changed = []
    for m in net.modules():
        for home in (bs_roformer, mel_band_roformer):
            rotary = getattr(m, "rotary_embed", None)
            if type(m) is home.Attention and (rotary is None or (not rotary.learned_freq and rotary.freqs_for != "pixel" and 2 * rotary.freqs.numel() == m.to_qkv.out_features // 3 // m.heads)):
                m.forward = types.MethodType(_attention, m)
                changed.append(m)
            elif type(m) is home.RMSNorm:
                m.forward = types.MethodType(_norm, m)
                changed.append(m)

    def back():
        for m in changed:
            m.__dict__.pop("forward", None)
    return back
