# ACE Music を RTX 3060 で速く動かす変更

`acemusic/`（ACE Music v1 Flash）は外から持ってきたもので、git に入れていない。そこに加えた変更を、当て直せる形でここに残す。
測ったのは 2026-12-25、RTX 3060 12GB。コーラスは、74 秒の曲を 6 本（アルト・ソプラノを 3 回ずつ）。

| やり方 | コーラス 6 本 |
|---|---|
| 変更前 | 402 秒 |
| 変更後（いまの `flash_song.py`） | 188 秒 |

## 変えたこと

| ファイル（`acemusic/acemusic/backend/pytorch/` の下） | 中身 |
|---|---|
| `gated_delta_rule.py`（新） | 列を先頭から順に読む計算を、GPU の 1 回の仕事にまとめる。元は、入っていない部品（flash-linear-attention）の代わりに 1 音ごとに 10 回ほど GPU を呼んでいて、楽譜を読むだけで 13 秒かかっていた |
| `nanovllm/gdn.py`・`dit_tower.py` | 上の計算を使う |
| `nanovllm/lanes.py`（新） | 何曲もの続きを同時に書く。1 音書くたびに読む重み（2.4 GB）は 1 曲でも 6 曲でも同じなので、6 曲まとめても 1 曲の 1.4 倍の時間で済む |
| `lm_nanovllm.py` | まとめて書く入口。音にしているあいだは、書くほうが待つ（元のままだと、2 つの仕事が GPU を取り合って両方遅くなる） |

同じ計算を順番だけ変えて行うので、質は変わらない。ただし最後の桁の丸めが違うため、同じ番号（seed）でも前とは別のテイクになる。
仕事の採点で比べると、6 本の平均は次のとおりで、差はテイクごとのばらつきの中に収まっている。

| | 聞こえる音 | 合っている音程 | 言葉の誤り（聞き手 2 つ） |
|---|---|---|---|
| 変更前 | 96.0 % | 86.4 % | 4.9 % / 8.1 % |
| 変更後 | 95.9 % | 83.2 % | 5.3 % / 9.8 % |

## 当て方・戻し方

`acemusic/` を入れ直したとき（手順は `server/acemusic_service.py` の先頭）は、もう一度当てる。確かめたのは commit f2a5da7。

```
git -C acemusic apply ../research/acemusic_speed/acemusic_speed.patch        # 当てる
git -C acemusic apply -R ../research/acemusic_speed/acemusic_speed.patch     # 戻す
```

当てていないときも仕事は動く（`flash_song.py` は、まとめて書けなければ 1 本ずつ書く）。

この差分は、もとの ACE Music V1 Flash と同じ Apache License 2.0 で配る（[THIRD_PARTY.md](../../THIRD_PARTY.md)）。改行を CRLF に変えると当たらなくなるので、`.gitattributes` で変えないように決めてある。

## 切るには（調べるとき用の環境変数）

| 変数 | 切れるもの |
|---|---|
| `FLASH_TOGETHER=0` | 6 本をまとめて書くこと（1 本ずつになる） |
| `ACEMUSIC_GDN_SEQUENCE=0` | まとめた計算（元の、1 音ずつの計算になる） |
