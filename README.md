# Suno Architect（ACE-Step Hybrid Suite）

手元の PC（Windows + NVIDIA GPU）で動く、音楽制作用の Web アプリです。プロンプトと歌詞の作成、曲の生成、
インストへの歌付与、歌と伴奏の分離、MV 用の音声解析までを 1 つの画面で行えます。
曲と歌の生成はローカルで動きます。プロンプト・歌詞・画像の解析には Gemini API を使います。

確認に使っている環境は、RTX 3060 12GB / Windows 11 です。

## タブとできること

| タブ | できること | 主なエンジン |
|---|---|---|
| **Prompt Gen** | イメージ・参考曲・画像から、スタイル、曲名、歌詞の案を作る | Gemini API |
| **ACE-Step 1.5** | 曲の生成、カバー、部分修正（Repaint）、トラック追加（Lego）、伴奏付け、**インストへの歌付与**と**歌い直し** | ACE-Step 1.5、DiffSinger |
| **MV Support** | 音源の取り込み、歌と伴奏の分離、BPM・調・曲の構成の分析、切り出し、歌詞の書き起こし | RoFormer、Whisper、librosa |
| **Vocal Studio** | インストの旋律を採譜し、歌詞を割り当てて**楽譜どおりに**歌わせる | SheetSage2、DiffSinger |
| **YuE 2 Studio** | 採譜した楽譜をもとに歌入りの曲を作る（元の伴奏に歌だけを重ねることもできる） | YuE2、SheetSage2 |
| **Song Studio** | 歌付与を、インストの選択から完成まで順番に進める | ACE-Step 1.5 |
| **ACE Music** | 曲の説明と歌詞から、歌入りの曲を作る。**インストの主旋律をなぞる歌とコーラスを付ける** | [ACE Music](https://acemusic.ai) v1 Flash、SheetSage2、DiffSinger、Seed-VC、ACE-Step 1.5 |

## 起動

Node.js と Python（3.10〜3.12）が必要です。生成エンジンのモデルは、使うものだけを別に用意します。

```powershell
copy .env.example .env      # GEMINI_API_KEY を書く
.\run.bat                   # 初回は server\venv と npm の部品も入る
```

歌の分離と聞き取りを GPU で動かすには、`server\venv` の PyTorch を CUDA 版に入れ替えます（pip の標準は CPU 版です）。

```powershell
server\venv\Scripts\pip install "torch==2.5.1+cu121" --index-url https://download.pytorch.org/whl/cu121
```

| 起動ファイル | 使いどころ |
|---|---|
| `run.bat` | ふだんの生成（ACE-Step の Turbo モデル） |
| `run_base.bat` | ACE-Step の歌付与・Lego・伴奏付け（Base モデルが必要な機能） |
| `run_yue2_studio.bat` | **ACE Music**・YuE 2 Studio・Vocal Studio（ACE-Step は起動しない） |

- 画面は http://localhost:3300 、バックエンドは http://localhost:8100 、ACE-Step は http://localhost:8101 です。
- GPU の処理は 1 つずつ動かします。ほかの作業が GPU を使っている間は、その旨を表示して受け付けません。
- 画面を閉じても生成は続きます。もう一度開くと、途中の作業の続きを表示します。
- ACE-Step は、曲を作っていないあいだも GPU のメモリーを約 10 GB 使います。ACE Music タブを使うときは、`run_yue2_studio.bat` で起動してください。

## インストへの歌付与

元の音源に、歌だけを足します。元の伴奏は作り直しません（ACE Music タブでは、伴奏を新しく作ることも選べます）。

| 方式 | 場所 | 特徴 | 時間の目安（RTX 3060） |
|---|---|---|---|
| **主旋律をなぞる歌 + コーラス** | ACE Music | インスト自身の主旋律を歌い、後半へ向けてソプラノ・アルトのコーラスが厚くなる。できを 12 項目で検査する | 4 分の曲で 30 分 |
| 歌付与 | ACE-Step 1.5、Song Studio | 旋律も歌声も AI が作る。区間ごとに何テイクも作り、歌詞をよく歌えたものをつなぐ | 3 分の曲で 30〜50 分 |
| 歌い直し | 歌付与の結果の画面 | 歌付与の旋律とタイミングを使い、DiffSinger の声で歌詞をはっきり歌わせ直す | 3 分半の曲で 4〜6 分（CPU だけで動く） |
| 楽譜どおりの歌 | Vocal Studio | インストの主旋律や既存の歌の旋律を採譜し、その楽譜どおりに歌わせる | 40 秒の曲で 30〜60 秒（歌声の合成） |

- 歌詞は `[Verse 1]` `[Chorus]` のようなタグで区切ります。曲の小節・和音・盛り上がりを読み、A メロやサビの位置に置きます。
  前奏や間奏の場所に `[Intro]` `[Interlude]` と書いておくと、位置が合いやすくなります。
  小節のはっきりしない曲や 3 拍子の曲では、先に下書きの歌を作り、その位置を目安にします。
- 生成には 30〜50 分かかるので、始める前に「歌う位置を確かめる」を押してください。伴奏を聴きながら各セクションの位置を確認し、
  ずれている所だけ直せます。直した時刻は歌詞のタグに入り（例: `[Verse 1 @0:15]`）、残りのセクションは自動で置き直します。
- サビの伴奏が歌詞の 2 倍続くときは、サビの歌詞を 2 回歌わせます（設定で切れます）。
- 途中で転調する曲では、区間ごとに調を合わせます。
- 歌の音量は、伴奏との差（dB）で決めます。伴奏の厚い所では少し上げ、薄い所では下げます。伴奏そのものは加工しません
  （音が割れるときだけ、曲全体を同じ割合で下げます）。

### 主旋律をなぞる歌 + コーラス（ACE Music タブ）

- インストの主旋律を採譜し、その音に歌詞を 1 文字ずつ乗せて歌います。伴奏は、歌っているあいだだけ、歌と重なる高さの音と主旋律の楽器を少し下げます。ほかは元のままです。
- 伴奏は、元のまま（標準）のほかに、新しく作った編成（シンフォニックロック・疾走フュージョン・バンドとストリングス・オーケストラ・幻想的）も選べます。旋律・和音・テンポ・構成はそのままで、演奏だけが変わります。ピアノだけの曲や、音の薄い曲に向いています（4 分の曲で、さらに 10 分ほど）。元の演奏も小さく重ねて残すこともできます（ピアノの曲なら、そのピアノの上に楽器を足した形）。
- 旋律の音域が広くて歌いにくい曲では、「歌う位置を確かめる」のときに、歌いやすい高さ（キー）を勧めます。選ぶと、伴奏ごと高さが変わります。生のピアノの録音のように、音の高さの基準が少しずれている伴奏は、自動で歌とそろえます。
- 歌声は、標準のほかに、作った声 7 つ（高音ハスキー・高音クリア・低音アルト・中音ナチュラル・中音パワフル・プロ 艶やか・プロ 深み）と、VOICEVOX のキャラクター 8 人から選べます。キャラクターを使うには、[VOICEVOX](https://voicevox.hiroshiba.jp/) のエンジンを別に用意し、場所を環境変数 `VOICEVOX_ENGINE` に書いてください。
- 4 拍子で、はっきりした旋律のある曲に向いています。歌詞は日本語で、1 行を 1 フレーズに書きます。
- 歌詞がまだ無いときは、「1 行に何文字入るかを見る」を押すと、行ごとの文字の数の目安が出ます。表はコピーして、歌詞を頼むときに渡せます。
- 歌詞は、主旋律の音の数とフレーズの区切りに合う所へ置きます。曲によっては数小節ずれるので、始める前に「歌う位置を確かめる」で聞いて直してください。文字が多すぎる・少なすぎる行も分かります（初めての曲は 1〜2 分）。
- 歌い方は 4 種類（3 番 = まっすぐ、4 番 = 歌い回しを少し、5 番 = 4 番 + 言葉の頭をそろえる、6 番 = 5 番 + 行の終わりをのばして次へつなげる。標準は 6 番）。同じ曲を別の番号で作るときは、共通の工程をやり直しません。
- 途中で止めても、閉じても、済んだ工程の続きから始められます。GPU は工程ごとに使うので、あいだにほかの作業を入れられます。
- できた歌は、旋律・言葉・雑音・息継ぎ・音量などを自動で検査し、確かめてほしい所を時刻つきで示します。
- コマンドからも同じものが動きます: `server\venv\Scripts\python.exe research\vocal_add_v4\make_song.py 名前 --instrumental 曲.mp3 --lyrics 歌詞.txt`
- 手順・合格線・失敗の直し方は [research/vocal_add_v4/HARNESS.md](research/vocal_add_v4/HARNESS.md) にまとめています。

### Vocal Studio の設定

- 歌詞は 1 行が 1 フレーズです。助詞の「は」「へ」は「わ」「え」と書きます。漢字を使うには `server/venv` に `pyopenjtalk-plus` が必要です。
- 歌声の音源（OpenUtau 形式の ONNX）とボコーダーは `diffsinger/` に置きます。場所は `server/core/config.py` の `diffsinger_*` で変えられます。
- `.env` の `SVS_TIMING_OFFSET_MS`（既定 15）で拍に対する歌の前後を、`DIFFSINGER_EXPRESSIVENESS`（既定 0.8）で音の高さの揺れを変えられます。
  揺れを増やすと、音を外しやすくなります。
- 結果は `outputs/svs_xxxxxxxx/` に、`mix.mp3` / `mix.wav`（完成曲）、`vocal.wav`（歌だけ）、`vocal_line.mid`、`score.json` として残ります。

### YuE 2 Studio の準備

```powershell
py -3.12 scripts\setup_yue2.py    # 初回だけ。約 10GB（専用の venv と公式モデル）
```

手順と設定は [`docs/YuE2_Studio_Manual.html`](docs/YuE2_Studio_Manual.html) にあります。Windows では `.env` に `YUE2_BACKEND=torch-eager` が必要です。
導入の状況はタブ上部の「実行環境」で確かめられます。

## 構成

```mermaid
graph LR
    UI["画面<br/>React / Vite :3300"] --> API["バックエンド<br/>FastAPI :8100"]
    API --> ACE["ACE-Step 1.5 API :8101"]
    API --> SUB["別プロセス<br/>YuE2 / SheetSage2 / ACE Music / Seed-VC"]
    API --> CPU["バックエンド内 (CPU)<br/>DiffSinger / 曲の分析 / ミックス"]
    API --> SEP["バックエンド内 (GPU)<br/>RoFormer / Whisper"]
    API --> GEM["Gemini API"]
```

| 場所 | 中身 |
|---|---|
| `src/features/` | タブごとの画面 |
| `server/routers/` | API の入口 |
| `server/core/jobs.py` | 時間のかかる処理の進み具合・中止・GPU の順番待ち |
| `server/song_map.py`、`beats.py`、`music_key.py` | 曲の拍・小節・和音・調・構成の分析と、歌詞の配置 |
| `server/overlay_sections.py`、`take_scoring.py` | 歌付与の区間分けと、テイクの採点 |
| `server/resing.py`、`diffsinger_engine.py` | 歌い直しと、歌声の合成 |
| `server/mix_utils.py` | 歌を伴奏に重ねるときの音量の合わせ方 |
| `research/` | 方式を選ぶための実験と測定 |

テストは GPU・モデル・サーバーなしで動きます。

```powershell
Get-ChildItem server\test_*.py | ForEach-Object { server\venv\Scripts\python.exe -X utf8 $_.FullName }
```

## モデルと音源のライセンス

このリポジトリにモデルと音源は含まれません。使うときは、それぞれの条件を確かめてください（下は 2026 年 12 月に確認した内容）。

| 名前 | 生成物の扱い |
|---|---|
| ACE-Step 1.5 | MIT License |
| ACE Music v1 Flash | 生成物の権利は主張されない。できた曲に表記は要らない。年間売上が 50 万ドル未満なら商用に使える。生成サービスとして他人に提供するには別の許諾が必要。組み込んだ製品を配るときは「ACE Music」の表記と https://acemusic.ai へのリンクが必要（このアプリでは、ACE Music タブの上と、この README に出している） |
| DiffSinger 音源「コシラズ」（標準の歌声と、作った声 7 つ） | 商用に使える。クレジットの表記が必要（歌い直しの結果に、表記する文を出している） |
| 歌声合成のボコーダー（OpenVPI nsf_hifigan 2024.02） | 重みは CC BY-NC-SA 4.0（非商用） |
| VOICEVOX のキャラクター（歌声） | キャラクターごとの規約に従う。載せている 8 人は「VOICEVOX:名前」の表記で商用・非商用とも使える（規約への案内は画面に出る） |
| SheetSage2（採譜） | CC BY-NC 4.0（非商用） |

コードは [MIT License](LICENSE) です。ただし、ほかの人のソフトの計算を書き直した 4 つのプログラムと、1 つの差分は、もとのソフトのライセンスに従います（[THIRD_PARTY.md](THIRD_PARTY.md)）。
