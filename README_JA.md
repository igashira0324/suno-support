# Suno Architect - リファクタリング完了報告

モジュール化に伴うランタイムエラーの解消と、構造の安定化が完了しました。

## 修正内容の要約

### 1. バックエンドの安定化
- **絶対インポートの採用**: `routers/` 内の各モジュールにおける相対インポートを絶対インポート (`core.settings` 等) に統一し、起動時のパッケージエラーを解消しました。
- **ポート番号の統一**: バックエンドを `8100` ポートで固定し、フロントエンドからの接続設定と整合させました。
- **レスポンス形式の正規化**: AceStep などの生成結果をフロントエンドが期待する `output_files` 配列形式で返すようにエンドポイントを修正しました。

### 2. フロントエンドの堅牢化 (`useAceStep.ts`)
- **JSONパースエラーの修正**: `res.json()` を二重に呼び出していた箇所を修正。
- **進捗管理の正規化**: 0.0〜1.0 の範囲と 0〜100 の範囲の混同を解消し、正確なプログレスバー表示を実現。
- **クリーンアップ処理の追加**: コンポーネントのアンマウント時や連続実行時に、以前のポーリングが干渉しないようクリーンアップ処理を実装。

### 3. 設定とセキュリティ
- **CORS設定の厳格化**: 特定のオリジンのみを許可するように修正。
- **環境変数の整理**: フロントエンドに露出していた API キー設定を `.env.example` から削除し、バックエンド集約への準備を整えました。

## システムアーキテクチャ (Mermaid)

```mermaid
graph TD
    subgraph Frontend [React / Vite (Port 3300)]
        UI[AceStepTab UI] --> Hook[useAceStep Hook]
        Hook --> API[ApiClient / aceStepApi]
    end

    subgraph Backend [FastAPI (Port 8100)]
        Router[AceStep Router] --> Logic[Generation Logic]
        Logic --> Store[In-Memory Task State]
        Router --> Files[File Utility]
    end

    API -- HTTP Requests --> Router
    Logic -- Write Files --> Disk[(Uploads / Outputs)]
    Router -- Serve Static --> Disk
```

## YuE2 Studio（インスト＋歌付与）

公式 YuE2（`m-a-p/YuE2-3B` / yue2-infer 0.1.6）と SheetSage2 を専用 venv に導入し、
アプリの「YuE 2 Studio」タブから使います。

```bat
py -3.12 scripts\setup_yue2.py    :: 初回のみ。約10GB（専用venv + 公式モデル）
run_yue2_studio.bat               :: アプリ起動（8100 / 3300）
```

- 手順・パラメータ・トラブルシューティング: [`docs/YuE2_Studio_Manual.html`](docs/YuE2_Studio_Manual.html)
- 導入状況と GPU 診断はタブ上部の「実行環境」パネル（`GET /api/yue2/health`）で確認できます。
- **Windows では `YUE2_BACKEND=torch-eager` が必須**（Windows 版 torch は Flash Attention 無効ビルドのため）。

## Vocal Studio（楽譜どおりに歌わせる歌付与）

インスト音源の旋律と拍を SheetSage2 で採譜し、歌詞を音符に割り当てて、DiffSinger 音源
（OpenUtau 形式の ONNX。既定は「コシラズ」）に歌わせます。元のインストは作り直さず、歌だけを重ねます。
歌の時刻は原曲の拍から取るので、後から位置合わせをしなくても同期します。アプリの「Vocal Studio」タブから使います。

- **必要なもの**: SheetSage2（YuE2 Studio のセットアップで入ります）と、`diffsinger/` 以下の音源・ボコーダー
  （場所は `server/core/config.py` の `diffsinger_*`）。歌声の合成は CPU で動き、40 秒の曲で 30〜60 秒ほどです。
- **歌詞**: 1 行が 1 フレーズです。ひらがな・カタカナで書き、助詞の「は」「へ」は「わ」「え」と書きます。
  漢字を使うには `server/venv` に `pyopenjtalk-plus` が必要です（任意）。
- **設定**: 歌メロの元（自動 / 楽器の主旋律 / 既存の歌）、歌詞 1 行の小節数、歌声の音量。
  拍に対する歌の前後は `.env` の `SVS_TIMING_OFFSET_MS`（既定 15）で調整できます。
  音の高さの揺れは `DIFFSINGER_EXPRESSIVENESS`（既定 0.8）で変えられます。上げると揺れが増えますが、音を外しやすくなります。
- **出力**（`outputs/svs_xxxxxxxx/`）: `mix.mp3` / `mix.wav`（完成曲）、`vocal.wav`（歌だけ）、
  `vocal_line.mid`（歌詞つきの歌メロ）、`score.json`（どの時刻に何と歌ったか）。
- **ライセンス**: SheetSage2 は CC BY-NC 4.0（非商用）です。音源「コシラズ」は利用規約でクレジット表記を求めています。

## 起動方法

`run.bat`（ふだんの生成）、`run_base.bat`（歌付与など）、`run_yue2_studio.bat`（YuE 2 Studio / Vocal Studio）を使います。
使い分けは [README.md](README.md) を見てください。

---
**注意**: 初回起動時は `.env` ファイルに Gemini などの API キーを設定してください。
