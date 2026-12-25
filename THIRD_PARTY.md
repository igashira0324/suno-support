# ほかの人のソフトをもとにしたファイル

このリポジトリのコードは [MIT License](LICENSE) です。ただし、次のファイルは、ほかの人のソフトの計算を書き直したものか、そのソフトへの差分なので、もとのソフトのライセンスに従います。
ライセンスの全文は [LICENSES/](LICENSES/) にあり、各ファイルの先頭にも同じ印（`SPDX-License-Identifier`）を付けています。もとのソフトそのものとモデルは、このリポジトリに入っていません。

| ファイル | ライセンス | もとのソフト | 変えたこと |
|---|---|---|---|
| `research/vocal_add_v3/seed_speed.py` | GPL-3.0-only | [Seed-VC](https://github.com/Plachtaa/seed-vc)（commit 51383ef）の `modules/diffusion_transformer.py`。その一部は Copyright (c) Meta Platforms, Inc. and affiliates | 注意の計算と、大きさをそろえる計算を、同じ式のまま、GPU を呼ぶ回数の少ない書き方にした |
| `research/vocal_add_v3/voice_batch.py` | GPL-3.0-only | Seed-VC の `inference.py` を読み込み、同じプロセスの中で動かす | モデルを 1 回だけ読み込んで、続けて変換する |
| `research/vocal_add_v4/dit_speed.py` | Apache-2.0 | [ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5) の `modeling_acestep_v15_base.py`。Copyright 2025 The ACESTEO Team | 注意の計算・大きさをそろえる計算・強さの調整を、同じ式のまま、メモリーの行き来が少ない書き方にした |
| `server/roformer_speed.py` | MIT | [audio-separator](https://github.com/karaokenerds/python-audio-separator) 0.48.0 の `uvr_lib_v5/roformer`。Copyright (c) 2023 karaokenerds。もとは [BS-RoFormer](https://github.com/lucidrains/BS-RoFormer)、Copyright (c) 2023 Phil Wang | 位置の回転と、大きさをそろえる計算を、同じ式のまま短くした |
| `research/acemusic_speed/acemusic_speed.patch` | Apache-2.0 | [ACE Music V1 Flash](https://github.com/ACE-Music/ACE-Music-V1-Flash)（commit f2a5da7） | 何曲もの続きを同時に書く部品と、列を先頭から読む計算を 1 回の仕事にまとめる部品を足した |

- 変えたのは 2026-12-25 です。どれも計算の順番を変えただけで、学習済みのモデルには触れていません。
- GPL-3.0 の 2 つは、`voice_swap.py` が別のプロセスとして呼び出します。ほかのファイルには、Seed-VC のコードは入っていません。
- 新しく足すときは、ファイルの先頭に SPDX の行を書き、この表に 1 行足し、全文を `LICENSES/` に置きます。3 つがそろっているかは、`research/vocal_add_v4/publish_check.py` が確かめます。
