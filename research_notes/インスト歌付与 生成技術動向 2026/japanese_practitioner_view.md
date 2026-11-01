# 「インストに歌を乗せる」— 日本語圏の実践者視点(2025–2026)ファクトシート

- 調査日: 2026-10-08。検索上限(WebSearch 200回/セッション)に達したため、最終盤はURL既知ページのWebFetchと保存済みPDFの本文抽出のみで補った。未検証項目は各Gapsに明記。
- 前提: ユーザー環境は RTX 3060 12GB / Windows 11、歌唱言語は日本語、対象は DAW ではなくローカルWebアプリ。
- 各項目の日付は「記事公開日」または「製品リリース日」。ブログ系は著者環境が未記載のものが多く、その旨を併記した。

---

## Q1. 完成済みインストに高品質な日本語ボーカルを付けたい日本の制作者に、経験者は2026年にどのツールチェーンを薦めているか。生成系(YuE2 / ACE-Step / Suno)は SV2 / ACE Studio / VoiSona に対して自然さ・メロディ制御・タイミングでどこに位置するか

### Takeaway
日本語圏の実践記事で一貫しているのは「メロディとタイミングを厳密に制御したいなら Synthesizer V Studio 2(または VoiSona / VOCALOID6 / NEUTRINO)に"ノート+歌詞"として与える」ワークフローで、生成系(Suno Add Vocals、ACE-Step、YuE2)は「ガイドメロディ生成・仮歌・雰囲気重視の量産」に使われている。2025–2026年の典型チェーンは「Suno 等で歌入り仮生成 → ステム分離(または Suno Studio の MIDI 書き出し) → SV2 の『オーディオをノートに変換』で採譜 → 歌詞を手修正 → AIリテイク/調声 → DAW でミックス」であり、どの記事も「自動採譜の歌詞は間違いが多く手修正必須」と報告している。生成系は音の自然さでは Suno v5 が頭一つ抜け、ローカルでは HeartMuLa / ACE-Step 1.5 XL が「Suno級」を標榜するが、日本語の歌詞忠実度(読み飛ばし・誤読)と「既存インストのキー/テンポに合わせる制御」は歌声合成ソフトに及ばない、というのが実践者の共通認識。

### Cited Findings

#### A. 歌声合成製品(「ノート+歌詞」でメロディ・タイミングを完全制御する系)

**Synthesizer V Studio 2 Pro(Dreamtonics)**
- 2025-03-21 発売。音質・ダイナミクス向上、専用GPU不要で最大300%高速レンダリング、方向性を指定できるAIリテイク、音素タイミングパネル(音素の時間・発音強度を直接操作)、UI刷新 — [Dreamtonics アップグレード案内(日本語)](https://sv1.docs.dreamtonics.com/ja/synthv/upgrade/about-upgrade); [Sonicstate 2025-02-17](https://sonicstate.com/news/2025/02/17/dreamtonics-unveils-synthesizer-v-studio-2-pro/)
- 各ボイスのボーカルモードを再学習・精緻化、歌唱とラップのモード、アップグレード済み全ボイスに韓国語クロスリンガル追加 — [Attack Magazine 2025](https://www.attackmagazine.com/news/dreamtonics-announces-the-release-of-synthesizer-v-studio-2-pro/)
- 「mouth-opening(口の開き)」パラメータで母音の発音を変え特定語を強調できる — [AudioCipher](https://www.audiocipher.com/post/dreamtonics-synthesizer-v-studio-2-pro)
- v2.1.0: Pro Tools 向け ARA 対応、ピッチ制御点モード再設計(ピッチカーブ追従の制御点自動生成、ベンド/ビブラートの深さ・速さをハンドルで調整) — [Production Expert](https://www.production-expert.com/production-expert-1/synthesizer-v-studio-2-pro-2-1-0-released-with-ara-support-for-pro-tools); [Sonicstate 2025-06-17](https://sonicstate.com/news/2025/06/17/synthesizer-v-studio-2-pro-updated/)
- v2.1.1: JavaScript/Lua スクリプトでリテイク・ピッチ制御点・ボーカルモード詳細・子音タイミングまで操作可能に。ボイスを version 201 に更新 — [rekkerd](https://rekkerd.org/dreamtonics-updates-synthesizer-v-studio-2-pro-to-v2-1-1)
- v2.1.2: ボイスセレクタ再設計、スクリプトパネル(カスタムUI)、音質・安定性修正 — [Radio World](https://www.radioworld.com/tech-and-gear/products/dreamtonics-releases-synthesizer-v-studio-2-pro-update)(公開日未取得)
- 価格: エディタ+歌声DB1種の「スターターパック」16,735円(NTT-X)。個別歌声DB(重音テト、フリモメン等)は 9,680〜10,780円。SV2歌声DBは自社+サードパーティで75種以上。エディタ14日・歌声DB各7日の無料トライアル — [NTT-X Store](https://nttxstore.jp/_II_AH16798221); [Dreamtonics 公式Docs: 歌声DBインストール](https://sv2.docs.dreamtonics.com/ja/voice-install)
- 「オーディオをノートに変換」(歌の音声からメロディと歌詞を自動入力する機能)が存在する。2023-12-21 の記事で「最近追加された機能として歌のオーディオファイルから、歌声をAIが抽出してメロディと歌詞を自動的に入力してしまう機能が追加されました」と記述。検索スニペット上では「6割から9割がたノートに自動変換」とされる — [リダ/Lida note 2023-12-21](https://note.com/seal309midorin/n/nd81009ad446d)(精度の数値は検索結果要約由来。本文は有料部分)

**VoiSona(テクノスピーチ)**
- エディタ無料。Song は「知声」が無料同梱(商用も無料)。追加ライブラリはサブスクまたは買い切り(例: #kzn 月額880円/年額6,600円/買い切り13,200円) — [窓の杜 2022-07](https://forest.watch.impress.co.jp/docs/news/1414910.html); [aipicks VoiSona](https://aipicks.jp/tool/voisona)
- 2025-04-30: 初の標準中国語ライブラリ「瑛璨」。買い切り13,200円/年額6,600円/月額880円。対応OS Windows 11/10、macOS 10.13–15、iOS/iPadOS 17.0–18.2、推奨メモリ8GB(GPU要件なし) — [テクノスピーチ ニュース 2025-04-30](https://www.techno-speech.com/news-20250430a)
- 動作環境(ライブラリページ): Windows 11/10(22H2以降)、macOS 11〜26、Intel Core i5(第4世代)以上推奨、メモリ4GB以上(8GB推奨)。GPU要件の記載なし — [窓の杜 ライブラリ](https://forest.watch.impress.co.jp/library/software/voisona/)
- 2026-04-11: VTuber宗谷いちかの「一花」リリース(限定パッケージ予約 2026-01-11〜02-28) — [MoguraVR](https://www.moguravr.com/?p=294333)
- 2026-07-17: 日英バイリンガル「メカスズカ(CV:市松寿ゞ謡)」。歌唱スタイル SU / SOFT / POWERFUL — [PR TIMES(inside-games転載) 2026-07-17](https://www.inside-games.jp/release/prtimes/20260717/297187.html)
- VoiSona は「CeVIO Pro(仮)」の正式名称 — [aipicks VoiSona](https://aipicks.jp/tool/voisona)

**VOCALOID6(ヤマハ)**
- 6.6 無償アップデート 2025-06-11: 同梱ボイスバンク16→18(KANA、HAYATO追加)、VOCALOIDトラックでもピッチペンシルでピッチカーブを自由描画、書き出し 16/24bit × 44.1/48/96/192kHz、15分ごと自動バックアップ。6.4 以降は出力音が変わる旨の注意。6.6 の利用には 6.3 以上のボイスバンクが必要 — [vocaloid.com 6.6 案内](https://www.vocaloid.com/en/learn/ln6215)
- VOCALO CHANGER: 「クリエイターの歌唱オーディオデータ(WAV)を取り込むことで、歌詞や歌い方をそのままVOCALOID6専用ボイスバンクで再現」。楽譜・歌詞を打ち込まずにボーカルパート制作可。価格 新規27,500円/アップグレード16,500円 — [AV Watch 2022-10-14](https://av.watch.impress.co.jp/docs/news/1447632.html)
- 2025-11-19 アップデートで VOCALOID6 ↔ Piapro Studio NT2 間の歌詞データファイル読み込みに対応 — [ニコニコ大百科「初音ミクNT」](https://dic.nicovideo.jp/a/%E5%88%9D%E9%9F%B3%E3%83%9F%E3%82%AFnt)

**Piapro Studio NT2 / 初音ミク NT Ver.2(クリプトン)**
- 正式リリース 2025-03-18(Early Access は 2024-10-23 に NT ユーザーへ無償提供)。M9エンジン、「Piapro Studio – Automatic Control」(AIでパラメータ調整) — [ニコニコ大百科](https://dic.nicovideo.jp/a/%E5%88%9D%E9%9F%B3%E3%83%9F%E3%82%AFnt)
- DL版 19,800円(優待 15,400円)。VST3/AU + スタンドアロン。Automatic Control、Direct Pitch Edit、Voice Drive / Voice Voltage / Super Formant Shifter。Windows 10/11、Core i5以上、RAM 4GB(推奨8GB)、**インターネット常時接続必須**。GPU要件記載なし — [SONICWIRE 初音ミク NT](https://sonicwire.com/mikunt)

**ACE Studio(Timedomain)**
- 日本語29種を含む160体以上のAIシンガー。グローバル版 Artist 59,600円買い切り(または Rent-to-Own 年払い月2,483円)、Artist Pro 79,600円。国内ディリゲント版は永久ライセンス定価 69,300円 / 89,100円。AIクレジットは月2,500/5,000、**無償付与は2年間のみ**で以後サブスク契約が必要。**オフライン非対応(クラウド必須)**。プリメイド音声はロイヤリティフリーで商用可、一部ボイスは提供元ライセンスが必要(2026-08-31更新) — [tetsu7017 料金解説(2026-02-26公開/08-31更新)](https://www.tetsu7017.com/blog/ace-studio-price-plan/)
- グローバル版サブスクは $10/月の Basic から $25/月まで2段階 — [tetsu7017(検索結果要約)](https://www.tetsu7017.com/?p=26376)
- API 版は 2026-08 時点で月 $16.58〜22、3プラン — [costbench(検索結果要約)](https://costbench.com/software/ai-music-apis/ace-step-api/hidden-costs/)

**NEUTRINO(SHACHI)**
- 2026-09-25 に「NEUTRINO – Tau v3.2.5」更新告知。2026年9月時点で17キャラクター公開 — [NEUTRINO公式](https://studio-neutrino.com/)
- FAQ: Windows / macOS / Linux(x86_64)+オンライン版。NVIDIA GPU は VRAM 4〜6GB程度で問題なく動作、古いGPUでは CPU モード可。入力は MusicXML(歌詞はひらがな・カタカナのみ)。UtaFormatix 等で他形式から変換。英語版は開発予定未定、中国語版は予定なし — [NEUTRINO FAQ](https://studio-neutrino.com/faq/)

**UTAU / OpenUtau + DiffSinger**
- DiffSinger モデルは OpenUtau で使用。日本語対応の DiffSinger 音源は増加中(波音リツ、手束メリー、水音ラル、黒鉄あさひ等)。nsf_hifigan ボコーダの導入が必要、Windows は diffsingerpack 同梱 — [pixiv百科事典 DiffSinger](https://dic.pixiv.net/a/DiffSinger)(検索結果要約); [OpenUtau Wiki](https://github.com/openutau/OpenUtau/wiki/Singer-Settings-and-Requirements)

**IK Multimedia ReSing(歌声変換・2025)**
- 2025-09-25 発表、Public Beta 2025-11-12。ボーカル音声を別の歌声に変換、自分の声で AI ボイスモデル自作、2モデル掛け合わせの Fusion、ローカル動作、スタンドアロン+プラグイン(ARA)。Free / $99 / Max、付属モデル 1 / 10 / 20。RVC モデルのインポート可。全モデルはアーティストと正式契約。ベータ試用で「ちみのために」等の日本語発音ズレを確認、後続で日本語ボイスモデル登場 — [DTMステーション](https://www.dtmstation.com/archives/73627.html)

#### B. 実践ワークフロー(2023–2026 の日本語記事)
- **Suno → ステム分離 → SV2 採譜 → 手修正 → AIリテイク → DAW**(2026-01-04): SUNO のステム分離でボーカルをDL → Synthesizer V にドラッグ&ドロップ → 「オーディオをノートに変換」→「自動変換された歌詞は間違っていることが多いので」一つずつ修正 → 変換直後はノイズ混じりに聞こえるためスマートピッチ編集ツールで不要なピッチを削除(「全選択してすべて削除」で滑らかに)→ AIリテイクとボーカルスタイル調整 → FL Studio でミックス。歌声DBは GUMI AI 2 — [MTBMXer note 2026-01-04](https://note.com/holy_dahlia5074/n/n7fb61615f1c4)
- **テンポ検出 → Cubase → SV ARA → ノート変換**(2024-06-29): Vocalremover.org でテンポ・キー検出(「演奏の方を投げた方がテンポの検出精度が高く感じました」)→ Cubase でテンポ合わせ → SV Studio ARA プラグイン → 「オーディオをノートに変換」→ 「歌詞はあくまで自動なので結構間違えているのでmidiともに修正は必須」。「今回の曲は大分テンポがゆれていたので細かーく編集しました」。ボイスは Mai — [Tamo Lab. note 2024-06-29](https://note.com/tamo_lab/n/nb8672e9602e6)
- **Suno Studio のボーカルステム MIDI 書き出し**(2025-09-28): 生成ボーカルを MIDI に書き出し、ボカロ/SynthV のガイドメロとして利用 — [SonchoMusicStudio note 2025-09-28](https://note.com/selectsongs/n/n633f16dfb12d); [YouTube「Suno Studio ボーカルステムもMIDI書き出しに対応」](https://www.youtube.com/watch?v=7teAoyYV5PA)
- Suno Studio は $30/月、ステム分離と既存音源の取り込みに対応(2026年版比較) — [aipicks Suno vs Udio](https://aipicks.jp/compare/suno-vs-udio)
- **歌声変換で声だけ差し替える**: Seed-VC は 1〜30秒の参照音声でゼロショット変換(参照は先頭25秒のみ認識)、「過去最高レベルの再現度」「元音声の表現をかなり忠実にトレース」、RVC/Vocoflex で難しかったブレスやフレーズ末尾の母音変化も再現、一方ブレスが大きくなりやすい。RVC はリアルタイム対応だがファインチューニングに時間が必要。Vocoflex は商用ソフトで購入に本人証明必須 — [Techno-Edge 2024-10-17](https://www.techno-edge.net/article/2024/10/17/3768.html)
- **ACE-Step 1.5 の既存音源への歌付与**(公式): Base モデル限定タスクとして Lego(既存トラックに新トラック追加)、Complete(単一トラック=アカペラ等に伴奏追加)、Extract(分離)。Cover は `audio_cover_strength`(0–1)で元音源の構造(メロディ・リズム・和声)維持度を調整、Repaint は 3〜90秒の局所再生成 — [ACE-Step-1.5 公式 日本語チュートリアル](https://github.com/ace-step/ACE-Step-1.5/blob/main/docs/ja/Tutorial.md)
- **YuE2 のカバー**(公式): SheetSage2 で音源からメロディ採譜 → ABC 記譜 → `cot="melody"`(メロディのみ)で生成することを推奨。プランニングは full(メロディ+コード)/melody/off — [Hugging Face m-a-p/YuE2-3B](https://huggingface.co/m-a-p/YuE2-3B); [ComfyUI公式 YuE2ガイド(日本語)](https://docs.comfy.org/ja/tutorials/audio/yue2/yue2)

#### C. 生成系の位置づけに関する実践者コメント
- Suno Add Vocals(v4.5+)の日本語検証: 「全く日本語を喋れない」「単語が結構めちゃくちゃだった」、イントネーションが全然違う、「海風」が「貝風」に。メロディは比較的維持されるが長さが4分以上に伸びることあり。「魅力的だが、現状では使い物にならない」 — [lilys.ai ノート(URLパスは 2025-10-20)](https://lilys.ai/ja/notes/suno-ai-v5-20251020/suno-ai-add-vocals-new-update)
- Suno Add Vocals(v4.5, 2025-08-13): Pro の有料機能、1回10クレジット。「元のメロディが残っています」。「曲構造やテンポに合っていない歌詞を入れると、発音が詰まったり伸びすぎたりして不自然になる」。対策として MP3 を ChatGPT で構造解析し、秒数に合わせて単語数を調整(英語歌詞での実例) — [Yasue's 生成AIブログ note 2025-08-13](https://note.com/hylabsaki/n/n85e4d06a0718)
- YuE2(2026-09-16, RTX 5060 Ti 16GB): 「サウンドのほうはかなり良い」が日本語は「笑っちゃうくらいカタコト」。Suno には「足元にも及ばない」が、これまでのローカル生成AIより「Sunoに近づいている」 — [cityedge note 2026-09-16](https://note.com/sora_papa/n/n8e72a63e83b7)
- YuE2(2026-09-13, RTX 4070 12GB): 日本語歌詞で「うまく歌えている」。ただし CC BY-NC 4.0 のため「個人的にはYuE2の利用はお勧めしない」 — [かみもと note 2026-09-13](https://note.com/sepiablue/n/n8f36a9ce81b0)
- HeartMuLa(2026-01-29, RTX 5090): 「女性ボーカル/男性ボーカル問わず流暢な日本語で歌い出す」、「Sunoのローカル版」と位置づけ — [PC Watch 西川和久 2026-01-29](https://pc.watch.impress.co.jp/docs/column/nishikawa/2081382.html)
- ACE-Step 1.5(2026-02-07): 「日本語で自然に歌ってくれる」「息遣いを感じられる」が「歌詞を無視したり、発音がたまにおかしかったりします」 — [やがすりブログ 2026-02-07](https://blog.yagasuri.com/archives/6569.html)
- ACE-Step 1.5(2026-02-06): 「途中の単語が抜けたり、漢字の読みがおかしくなったりする部分が多い」 — [くろくまそふと 2026-02-06(02-22更新)](https://kurokumasoft.com/2026/02/06/ace-step/)
- ElevenLabs Music v2 との比較記事(2026-06-13): ボーカル品質は「Suno v5 が業界最高水準」 — [AI Revolution 2026-06-13](https://ai-revolution.co.jp/media/elevenlabs-music-v2/)
- Suno / Udio の日本語: 「日本語歌詞の精度はどちらも英語に比べて見劣り」「J-POP風の細かいニュアンスを期待するとイマイチ」「日本語ボーカル前提なら、まず Udio で試してダメなら歌詞英訳に切り替える運用が現実的」 — [aipicks Suno vs Udio(2026年版)](https://aipicks.jp/compare/suno-vs-udio)

### Inferences
- 「既存インストのキー・テンポ・小節に対して音符単位で歌を置く」要件を満たすのは、歌声合成ソフト(SV2 / VoiSona / VOCALOID6 / NT2 / NEUTRINO / OpenUtau)だけで、生成系は「インストを参照しつつ別の演奏を生成する」(Suno Add Vocals、ACE-Step Cover/Lego、YuE2 cover)方式のため、原曲インストとの位相・タイミング一致は保証されない。ユーザーのアプリが採る「生成→Demucs→元インストにオーバーレイ」方式はこの差を埋めるための設計であり、歌声合成ソフト系の「ノート入力」方式とは本質的に別系統(実践記事からの推論)。
- 実践者の推奨チェーンは「生成系でメロディ/仮歌 → 採譜 → 歌声合成ソフトで本番」で、生成系は作曲支援、歌声合成ソフトは最終品質担当という役割分担が定着している(MTBMXer 2026-01、Tamo Lab 2024-06、Suno Studio MIDI 2025-09 の3記事から)。
- ローカル生成系の日本語品質は 2026 年に入って「流暢」という評価(HeartMuLa、ACE-Step 1.5 一部)と「カタコト・読み飛ばし」という評価が併存しており、モデル・設定・歌詞表記に大きく依存する。単一の結論は出せない。
- ローカルWebアプリ側で歌声合成ソフト級の「音符単位制御」を得るには、NEUTRINO(MusicXML入力・CLI・無料・CPU/4〜6GB GPU)と OpenUtau+DiffSinger(ONNX)が唯一の自動化しやすい経路で、SV2 / VoiSona / VOCALOID はGUI製品(VoiSona・NT2はクラウド/常時接続前提)であるため組み込みが難しい(製品仕様からの推論)。

### Gaps
- SV2 の「Sing with instrumental / 伴奏に合わせた自動ピッチ」「MIDIインポート強化」「Saki AI / Hayden」といった個別機能・ボイスは**今回の検索で裏取りできなかった**(Dreamtonics 公式ページ `dreamtonics.com/synthesizerv/` と `sv2.docs.dreamtonics.com/ja/home` は HTTP 403 で取得不能)。Mai は Tamo Lab 記事で使用が確認できたのみ。
- SV2 の 2026 年リリース(2.2 系など)は検索で見つからず、確認できた最新は 2.1.2(日付未取得)。
- 「オーディオをノートに変換」の採譜精度「6〜9割」は検索結果要約に基づく(本文は有料)。一次確認は未了。
- 「2026年に経験者が X を推奨している」と明示した総括記事は見つからなかった。上記は複数の実践記事からの帰納。
- 5ch 系まとめ、X/Twitter、ニコニコ動画、YouTube の個別投稿は(動画タイトル1件を除き)取得できていない。
- 藤本健「Digital Audio Laboratory」/ DTMステーションの ACE-Step・YuE2・HeartMuLa 評は見つからなかった(ReSing 記事のみ)。
- OpenUtau+DiffSinger の日本語音源の GPU/CPU 要件・発音品質の 2025–2026 年の一次レポートは未取得。

---

## Q2. YuE2 と ACE-Step 1.5 で報告されている日本語発音の具体的問題と、改善するプロンプト・設定・ファインチューン(日本語LoRA等)

### Takeaway
ACE-Step 1.5 の日本語問題は「単語の読み飛ばし」「漢字の誤読」「歌詞無視」が中心で、改善策として一次情報で確認できたのは「ローマ字表記」(GIGAZINE)と「カタカナ直接入力」(ComfyUI-wiki、v1 時点)のみ。YuE2 は公式モデルカードが英語・中国語のみを提示し日本語を公式対応として明記していない一方、ComfyUI 公式ドキュメントと報道は日本語歌唱対応と記しており、実ユーザー評価も「うまく歌えている」(4070 12GB)と「カタコト」(5060 Ti 16GB)に割れる。**日本語特化 LoRA(ACE-Step)の公開例は今回見つからなかった**。Suno 向けに蓄積された日本語歌詞の表記ノウハウ(助詞をわ/え/お、漢字熟語のカタカナ化、数字のかな化)は、オープンモデルにもそのまま転用されている。

### Cited Findings

#### ACE-Step 1.5(2026-02-03 公開)
- 公開 2026-02-03、MIT ライセンス、VRAM 4GB 未満で動作。試用結果:「ローマ字表記で歌詞を入力すればある程度は生成可能」「日本語は少し怪しいが、英語の歌唱パートは完璧」 — [GIGAZINE 2026-02-04](https://gigazine.net/news/20260204-ace-step-music-generation/)
- 「途中の単語が抜けたり、漢字の読みがおかしくなったりする部分が多い」。CUDA 12.8 対応GPU必須、配布は約8GBの7z、`start_gradio_ui.bat` 起動。「2曲同時生成で約10秒程度」(著者GPU未記載) — [くろくまそふと 2026-02-06](https://kurokumasoft.com/2026/02/06/ace-step/)
- ComfyUI「ACE Step 1.5 音楽生成 AIO」テンプレート使用、「1曲数十秒で生成」。「日本語で自然に歌ってくれる」「息遣いを感じられる自然な歌声」、ただし「歌詞を無視したり、発音がたまにおかしかったりします」 — [やがすりブログ 2026-02-07](https://blog.yagasuri.com/archives/6569.html)
- 8GB VRAM 環境で「歌詞がすっ飛ばし酷い」、品質は「Sunoのv3.5程度」、「一曲に5分〜10分くらい」「30秒くらいなら2〜3分」、「PC知識がないと入れるのは難しい」(日付明記なし。画像タイムスタンプの読み取りが 2025-04 と出ており信頼性低) — [アメブロ nagi 2026?](https://ameblo.jp/nagi-3939/entry-12962921751.html)
- 商用解説(2026-02-05 公開/07-17 更新):「50言語以上に対応し、日本語は主要言語として安定して指示が通ります」。BPM・キーをメタデータで指定すると再現性向上。LRC タイムスタンプ自動付与、Vocal2BGM(アカペラ→伴奏)、Track Separation — [issoh 2026-02-05](https://www.issoh.co.jp/tech/details/10868/)
- 公式日本語チュートリアル: ボーカル言語は「通常歌詞から自動検出」、`vocal_language` で明示可、`use_cot_language=True` で LM に言語判定させる。**日本語固有の発音タグ・ひらがな化の指示は公式文書にない**。推奨デフォルト: Turbo 8 steps、`guidance_scale` 7.0(Base のみ)、`shift` 1.0、`lm_temperature` 0.85、`lm_cfg_scale` 2.0、`infer_method` "ode"。パラメータ比較時は seed 固定、探索時は batch 2/4/8 + AutoGen 自動スコアリング — [ACE-Step-1.5 docs/ja/Tutorial.md](https://github.com/ace-step/ACE-Step-1.5/blob/main/docs/ja/Tutorial.md)
- v1 時点(2025-05-17 更新)の注意:「この言語変換ノードは日本語変換にまだいくつかの問題があることが判明しました。そのため、日本語で歌を生成したい場合は、この部分を削除し、ComfyUIのネイティブノードを使用して日本語カタカナを直接入力してください」。v1 は19言語対応(日本語は強化10言語に含む)、Apache-2.0 — [ComfyUI-wiki ACE-Step v1 日本語ガイド](https://comfyui-wiki.com/ja/tutorial/advanced/audio/ace-step/ace-step-v1)
- 1.5 XL(2026-04-02): 4B DiT、重み約9GB、xl-base / xl-sft / xl-turbo。ベンチマーク(AudioBox、SongEval、Style Align、Lyric Align)で「Suno v5をすべての評価指標において上回る」と主張。日本語は50言語以上の一つとして対応 — [Techno-Edge 2026-04-13](https://www.techno-edge.net/article/2026/04/13/4986.html)
- LoRA: 「少数の曲から LoRA を学習して自分のスタイルを取り込める」。LoRA 学習コードは公開済み — [GIGAZINE 2026-02-04](https://gigazine.net/news/20260204-ace-step-music-generation/); [ACE-Step UI(Pinokio)LoRA Training 更新](https://pinokio.co/posts/01kh4bwphrcv7femjt64njraey)

#### YuE(v1, 2025-01-28)と YuE2(2026-09-10)
- YuE v1(2025-02-08、RTX 4090/Ubuntu): 日本語対応版 `YuE-s1-7B-anneal-jp-kr-cot` + `YuE-s2-1B-general`、max_new_tokens 4000、repetition_penalty 1.1、run_n_segments 2、stage2_batch_size 4。55秒の曲に10分13秒。「前半だけです。後半は日本語として聞き取れませんでした」 — [めぐチャンネル note 2025-02-08](https://note.com/ai_meg/n/nca23905494a9)
- YuE v1(2025-02-09、RTX 3080 10GB): exl2 5.0bpw 量子化(s1-7B-anneal-en-cot + s2-1B)、「歌詞はほとんど入力通りに発音できており」 — [しぴちゃん note 2025-02-09](https://note.com/cppp_cpchan/n/n94396061c09b)
- YuE2 公式(HF): 英語と標準中国語の例のみ提示、**日本語は公式対応として記載なし**。ABC 記譜編集と SheetSage2 採譜、cot モード full / melody / off、カバーは melody 推奨 — [HF m-a-p/YuE2-3B](https://huggingface.co/m-a-p/YuE2-3B)
- ComfyUI 公式(日本語): 「英語、中国語、日本語を含む複数の歌唱言語に対応」、Lyrics は `[Verse]` `[Chorus]` `[Bridge]` `[Outro]` タグ構成 — [ComfyUI docs YuE2](https://docs.comfy.org/ja/tutorials/audio/yue2/yue2)
- 報道(2026-09-11): 公式サイトに「日本語ボーカルを含む楽曲も複数掲載」。「8個の生成楽曲から最良のものを選択」条件で Suno 5 より高性能と主張 — [ライブドアニュース(GIGAZINE配信) 2026-09-11](https://news.livedoor.com/article/detail/32303020/)
- 実ユーザー(2026-09、Colab L4): 「ちょいちょい日本語の発音に違和感や読み間違えとかもあるけど」「音が信じられないほど素晴らしい」。SheetSage2 → ABC → 生成の2段階 — [kun432 Zenn スクラップ](https://zenn.dev/kun432/scraps/ad92551c302c9f)
- 実ユーザー(2026-09-16、RTX 5060 Ti 16GB、YuE2-WebUI): 日本語は「笑っちゃうくらいカタコト」。記事内で「日本語は公式非サポート」と認識。Full(楽譜ベース)と Direct(直接生成)の2モード — [cityedge note 2026-09-16](https://note.com/sora_papa/n/n8e72a63e83b7)
- 実ユーザー(2026-09-13、RTX 4070 12GB、audio.cpp Q8_0): 日本語歌詞で「うまく歌えている」。声質はプロンプト指定のみで参照音声入力は非対応。51行の歌詞では 4500 トークン上限で途切れ、上限 9000 で 4分19秒 — [かみもと note 2026-09-13](https://note.com/sepiablue/n/n8f36a9ce81b0)
- GGUF 配布者の注記: 「audio code LM は Q5 未満で破綻する」ため Q4 は提供せず、「Q8_0 はほぼ無損失」。対応言語は6言語 — [HF ldov/YuE2-GGUF](https://huggingface.co/ldov/YuE2-GGUF)
- 日本語歌詞の前処理例: Cloud GenAI Studio(YuE2 対応)は「日本語歌詞対応(平仮名化、歌詞改行と休符の一致)」を実装 — [GitHub aegisfleet/yue2-music-generation-studio](https://github.com/aegisfleet/yue2-music-generation-studio)

#### 他のオープンモデル(日本語対応の有無)
- HeartMuLa(2026-01-14 公開): 3B 生成器、歌詞言語は英・中・日・韓・西、HeartCodec 12.5Hz — [arXiv 2601.10547](https://arxiv.org/abs/2601.10547)。実機(RTX 5090):「流暢な日本語で歌い出す」、2分31秒を約99秒で生成、Apache-2.0 — [PC Watch 2026-01-29](https://pc.watch.impress.co.jp/docs/column/nishikawa/2081382.html)
- DiffRhythm(v1): 対応言語は英語と中国語、4分45秒を約10秒で生成 — [issoh DiffRhythm解説](https://www.issoh.co.jp/tech/details/5685/)(検索結果要約)。DiffRhythm2: 2025-10-30 公開、Apache 2.0、入力は歌詞+参照WAV、**README に対応言語の記載なし** — [GitHub ASLP-lab/DiffRhythm2](https://github.com/ASLP-lab/DiffRhythm2)
- SongBloom: 学習データは中国語・英語10万時間、tiny 1.3B(60秒)/full 2B(150秒)、10秒の参照音声+構造付き歌詞、**日本語の言及なし** — [arXiv 2506.07634v5](https://arxiv.org/html/2506.07634v5)
- MiniMax-Music3(2026-08-14 日本時間公開): GIGAZINE 英語版は「無料で提供されローカル実行可」「ComfyUI 連携」「日本語ボーカルを高品質に生成」「最長5分」と記述。商用条件は記事に記載なし — [GIGAZINE EN 2026-08-14](http://gigazine.net/gsc_news/en/20260814-minimax-music3)。※別ソースは Music 2.0=2025-10、2.5=2026-01、3.0=2026-07-16 と時系列を記す — [gaga.art](https://gaga.art/blog/minimax-music-2-5/)(二次情報、日付が GIGAZINE と不一致)

#### 日本語歌詞の表記ノウハウ(Suno 向けに蓄積、他モデルにも転用されている)
- 誤読の5類型: ①漢字の音訓混乱(七月→ナナガツ、七夕→ナナユウ)②助詞は/へ/をの文字通り読み ③数字の英語読み(2026年→twenty twenty-six nen)④英単語・略語の読み崩れ ⑤促音・長音・拗音。対処: 助詞を「わ/え/お」、誤読しやすい熟語のみカタカナ化(送り仮名はひらがな)、数字をカタカナ、「『ない』の前に半角スペース」。ローマ字は効果低、全カタカナはロボット声、全ひらがなは逆効果。v5.5 でも「助詞の文字通り発音、数字の英語化、語中ハの誤読、オ段+うの英語的2音節読み」は未解消 — [AI日本語ラボ Suno ガイド(2026年版)](https://web-wing.com/ai-labo/suno/guide)
- 2026-07-25 版のコツ: 重い漢字熟語のみカタカナ(空→ソラ)、助詞ワ/エ/オ、数字かな化、ルビ括弧は使わない、構造タグ、「3〜5回作り直して最適テイクを選ぶ」 — [AI Geek 2026-07-25](https://www.aigeek.biz/2026/07/25/suno-tutorial-japanese-lyrics/)
- v5(2025-10-23): 「日本語の発音精度も改善」、Replace Section は「日本語ではうまくいかないことが多い」、ヘボン式ローマ字・カタカナ・ひらがなの併用 — [LUTA note 2025-10-23](https://note.com/luta_ai/n/nf60ce4e60683)

### Inferences
- ACE-Step 1.5 の日本語問題は「音韻の訛り」よりも「歌詞アラインメント(読み飛ばし・漢字誤読)」が主で、これは LM が歌詞→音素を推定する段で起きると考えられる。Suno 流の「読みを確定させた表記(カタカナ/ひらがな+助詞置換)」を入力側で行うのが、追加学習なしで最も再現性の高い対策と推定される(ComfyUI-wiki のカタカナ直接入力推奨と整合)。
- YuE2 は SheetSage2→ABC によるメロディ固定ができる唯一のオープンモデルだが、日本語は「準対応」(公式明記なし・ComfyUI公式は対応と記載)で、評価のばらつきは量子化・歌詞表記・曲調の違いに起因する可能性が高い。4070 12GB の成功例は Q8_0 + cot=full、5060 Ti の失敗例は WebUI(bf16?)+長尺で VRAM 不足も併発している。
- HeartMuLa は「日本語が流暢」「Apache-2.0」の2点でローカル生成系の中では最も条件が良いが、既存インストへの歌付け(cover/lego 相当)の機能は確認できていない。

### Gaps
- **ACE-Step 向けの日本語特化 LoRA(公開済み)は見つからなかった**(検索語: ACE-Step 日本語 LoRA / civitai / huggingface)。LoRA 学習自体は公式対応だが、日本語発音改善を目的とした学習報告は未確認。
- YuE2 公式 GitHub README(multimodal-art-projection/YuE2)は 404 で取得できず、公式の対応言語リストは HF モデルカード(英中のみ提示)と ComfyUI 公式(英中日)で食い違ったまま。
- ACE-Step 1.5 の GitHub Issues に日本語発音関連のスレッドがあるかは未確認(検索上限)。
- MiniMax-Music3 の「ローカル実行可・オープンウェイト」は GIGAZINE 英語版の要約に基づく。ライセンス条件・重み公開形態は一次確認が必要。
- DiffRhythm2 / SongBloom の日本語歌唱の実例は見つからず、両者とも「日本語非対応または未検証」として扱うべき。

---

## Q3. 12GB カード(RTX 3060 / 4070)での YuE2 と ACE-Step の VRAM・速度の実測値と、効いた量子化・オフロード手法

### Takeaway
YuE2 は公式には「24GB BF16 GPU」要件だが、audio.cpp/yue2.cpp 系の GGUF(Q8_0)で RTX 4070 12GB・Windows 11 において「3分曲を68秒、GPUピーク約8.1GiB」の実測があり、配布者の計測では Q8_0 で最大5.8GB(コンテキスト8192なら3.8GB)。Q5 未満は破綻するため Q4 は存在しない。ACE-Step 1.5 は公式に「8–16GB: turbo + 1.7B LM」が標準構成で、XL turbo は 12GB 以上(オフロード併用、推奨20GB+)。RTX 3060 12GB そのものの実測値は日本語圏では見つからず、近傍値は RTX 3080 10GB(YuE v1)と 8GB 環境(ACE-Step)のみ。

### Cited Findings

#### YuE2
- 公式要件: 「BF16 対応の 24GB NVIDIA GPU」最小、RTX 4090 でピーク 11.18 GiB(最大観測 14.08 GiB)、3.6分の曲を71秒、139.48 LMトークン/秒。量子化・オフロードの公式サポート記載なし(BF16 AR/NAR + FP32 VAE) — [HF m-a-p/YuE2-3B](https://huggingface.co/m-a-p/YuE2-3B)
- 報道値: RTX 4090 24GB でピーク 14.08GB、約215秒の曲を71秒 — [ライブドア 2026-09-11](https://news.livedoor.com/article/detail/32303020/)
- comfyui-wiki: 2026-09-09 公開、「24GB GPU(BF16、量子化なし)」 — [comfyui-wiki YuE2](https://comfyui-wiki.com/en/models/yue2)
- ComfyUI 公式配布には INT8 チェックポイント `yue2_3b_int8_convrot.safetensors` がある — [ComfyUI docs YuE2](https://docs.comfy.org/ja/tutorials/audio/yue2/yue2)
- **RTX 4070 12GB / Windows 11 Pro 実測(2026-09-13)**: audio.cpp の YuE2 対応 dev ブランチを CUDA 12.8.61 + MSVC 14.38 + CMake 3.31.8 でビルド。`yue2-3b-q8_0.gguf` + `yue2-vae-f16.gguf`、推論8ステップ、semantic_max_tokens 6000 / min 200、cot=full、歌唱18行 → **3分曲を約68秒**、GPU使用メモリ最大 **8,277.5 MiB(約8.08 GiB)**、ggml 追跡の割り当て最大 7,052.87 MiB。出力 48kHz/ステレオ/16bit WAV。51行歌詞では 4500 トークン上限で途切れ、9000 に拡張すると 4分19秒 — [かみもと note 2026-09-13](https://note.com/sepiablue/n/n8f36a9ce81b0)
- GGUF 配布(yue2.cpp、CPU/CUDA/Vulkan): Q8_0 3.81GB(+transcriber 958MB)、Q6_K 2.94GB、Q5_K_M 2.62GB、BF16 7.17GB、VAE F32 530MB(量子化しない)。VRAM はフルコンテキスト(24576)で Q8_0 ピーク 5.8GB、`--max-seq 8192` で 3.8GB。「VRAM には同時に1モジュールのみ」+KVキャッシュ保持の設計。「Q8_0 はほぼ無損失」「audio code LM は Q5 未満で破綻」 — [HF ldov/YuE2-GGUF](https://huggingface.co/ldov/YuE2-GGUF)
- Colab L4(24GB)でピーク約9GB、生成約4分(中国語歌詞)。torch/torchaudio のバージョン不一致で手動再インストールが必要 — [kun432 Zenn 2026-09](https://zenn.dev/kun432/scraps/ad92551c302c9f)
- RTX 5060 Ti 16GB(YuE2-WebUI): 英語短編 Full 3分55秒、日本語1番+アウトロ Full 2分59秒、日本語フルコーラス Direct 5分31秒、フルコーラスで「VRAM不足で落ちた」、**CPU オフロード未実装**、ComfyUI 導入は3日間失敗 — [cityedge note 2026-09-16](https://note.com/sora_papa/n/n8e72a63e83b7)
- Cloud GenAI Studio(YuE2 他): GCP の NVIDIA L4 24GB スポット推奨、YuE2 は「約1分半〜2分/曲(2〜3分尺)」 — [GitHub aegisfleet/yue2-music-generation-studio](https://github.com/aegisfleet/yue2-music-generation-studio)
- 参考(YuE v1、2025-02): RTX 3080 10GB + exl2 5.0bpw 量子化で「1分程度の楽曲まで快適」、約6分/曲。「VRAM をオーバーすると急激に遅くなる」「セッション数は2以下の方がいい」「突然進まなくなった場合は楽曲の長さがVRAMをオーバーしている」。最小要件は RTX 3060 mobile 6GB 以上、Docker 利用 — [しぴちゃん note 2025-02-09](https://note.com/cppp_cpchan/n/n94396061c09b)

#### ACE-Step 1.5
- 公式 VRAM 別推奨: <4GB: turbo + LMなし + CPUオフロード + 量子化 / 4–8GB: turbo + 0.6B LM / **8–16GB: turbo + 1.7B LM(標準推奨)** / >16GB: turbo or SFT + 1.7B/4B LM / >20GB: XL Turbo + 1.7B/4B LM / **12–20GB: XL SFT/Base + オフロード、量子化検討**。XL Turbo は「12GB以上(オフロード可)、20GB推奨」。生成時間は Turbo(8 steps)数秒〜数十秒、SFT/Base(50 steps)数分、XL は標準の1.5〜2倍 — [ACE-Step-1.5 docs/ja/Tutorial.md](https://github.com/ace-step/ACE-Step-1.5/blob/main/docs/ja/Tutorial.md)
- 解説記事の VRAM 表: <6GB: 2B turbo(INT8量子化+CPUオフロード)/ 6–8GB: 2B turbo(快適動作の下限)/ 8–16GB: 2B turbo/sft / 16–20GB: 2B sft / XL turbo(オフロード併用)/ 20GB+: XL turbo/sft(オフロードなし)。「GPUなし環境での実用は現実的でない」 — [issoh 2026-02-05/07-17更新](https://www.issoh.co.jp/tech/details/10868/)
- 1.5 XL: CPUオフロード・量子化で最低 12GB、快適は 20GB 以上。A100 で2秒未満、RTX 3090 で10秒未満 — [Techno-Edge 2026-04-13](https://www.techno-edge.net/article/2026/04/13/4986.html)
- 公開時: 4GB 未満で動作、A100 2秒未満、RTX 3090 10秒未満、RTX 5090 は4分曲を1秒以内 — [GIGAZINE 2026-02-04](https://gigazine.net/news/20260204-ace-step-music-generation/)
- ユーザー実測: GPU 未記載環境で「2曲同時生成で約10秒程度」、「VRAM 4GB 程度のグラボでも動作」 — [くろくまそふと 2026-02-06](https://kurokumasoft.com/2026/02/06/ace-step/); 8GB VRAM で「一曲に5分〜10分」「30秒なら2〜3分」(日付不明) — [アメブロ nagi](https://ameblo.jp/nagi-3939/entry-12962921751.html)

#### HeartMuLa(参考)
- RTX 5090 で 2分31秒を約99秒。HeartMuLa-Studio では「シングルGPUだと無条件でHeartCodecがCPUで実行される」 — [PC Watch 2026-01-29](https://pc.watch.impress.co.jp/docs/column/nishikawa/2081382.html)

### Inferences
- RTX 3060 12GB での YuE2 は、4070 12GB の実測(Q8_0 で約8.1GiB ピーク)から「GGUF Q8_0 + audio.cpp/yue2.cpp 経路なら VRAM 的には収まる」と推定できる。速度は 4070(Ada)比で CUDA コア数・帯域が下がるため 68秒→数分オーダーになる可能性が高い(推定値、実測なし)。Python/PyTorch 経路(BF16, 24GB要件)は 12GB では不可、ComfyUI の INT8 チェックポイントが中間解。
- ACE-Step 1.5 は RTX 3060 12GB で「2B turbo + 1.7B LM」が公式の標準枠に入り、XL turbo はオフロード前提。Base モデル限定の Lego/Complete(既存音源に歌を足す用途)は 50 steps で「数分」クラスになる。
- YuE2 で長尺(フルコーラス)を 12GB に収めるには、semantic_max_tokens の上限(4500→9000 で 4分超)と `--max-seq` の両方が VRAM・曲長を決める主パラメータ。歌詞行数を 18行程度に抑えた実測が成功例であることから、1番+サビ単位の分割生成が現実的。

### Gaps
- **RTX 3060 12GB そのものでの YuE2 / ACE-Step 1.5 の実測値(日本語圏)は見つからなかった**。検索結果要約には「YuE2 Music Generation Studio は RTX 3060 12GB でメモリバジェットと VAE タイル最適化により安定動作」との記述があったが、当該 README を取得すると L4 24GB 推奨とあり **RTX 3060 の記述は確認できなかった**(要約の誤りの可能性)。
- ACE-Step 1.5 の 12GB 環境での秒数・VRAM 実測(turbo/sft/XL 別)は未取得。
- Windows 固有の問題(audio.cpp の CUDA ビルド手順以外)、特に ComfyUI の YuE2 ノードが Windows で動くかは cityedge 記事の「3日間失敗」以外に情報なし。
- HeartMuLa の 12GB 動作報告は未取得。

---

## Q4. 2026年時点で各ツールの出力を日本で商用利用できるか(ライセンス条件)

### Takeaway
歌声合成ソフトは「本体規約=商用可、ただしキャラクター/ボイスごとのガイドラインが別に存在し、学習データ化と音源素材化は禁止」という構造で共通(VoiSona 規約 2026-02-24 改定、VOCALOID6 EULA、NEUTRINO FAQ)。オープンモデルは ACE-Step 1.5(MIT)、HeartMuLa(Apache-2.0)、DiffRhythm2(Apache 2.0)が商用可、**YuE2 は CC BY-NC 4.0 で商用不可**。商用サービスは Suno(Pro/Premier)、ElevenLabs(Creator 以上)、Mureka(Pro/Premier)が有料プランで商用可、Udio は 2025-10 の UMG 和解後ダウンロード停止で 2026 年は「ウォールドガーデン」。JASRAC は 2026-06-12 に「人間の創作的寄与がない AI 生成作品は管理しない」指針を公表しており、「規約上の商用可」と「著作権の発生・JASRAC 管理」は別問題という点が日本固有の論点。

### Cited Findings

#### 歌声合成ソフト
- **VoiSona 利用規約**(2022-02-24 制定、最終改定 2026-02-24): 第7条3項(1)「ユーザーが本サービスを利用することにより得られた合成音声を営利／非営利、商用／非商用を問わず利用する権利について非独占的、譲渡不能な形で許諾」。デフォルトライブラリの合成音声は無料、追加ライブラリは利用料に含む。ただし権利元が別途「商用利用ガイドライン」(権利元の許諾・利用料)を設ける場合あり。事前許諾なしに禁止: 素材化した合成音声を音源として組み込んだ機器・ソフト・アプリ・Webサービスの提供、素材化音声そのものの譲渡・提供。「ディープラーニング、機械学習、素片接続等…において、合成音声を入力データ・教師データ・素片データ等として利用」は全面禁止。ボイスガイドラインより本規約が優先。iOS 専用ライブラリ特約は 2026-09-17 制定 — [VoiSona 利用規約 PDF](https://voisona.com/static/pdf/ja/terms.pdf)(PDF本文を抽出)
- **VOCALOID6 EULA**(ヤマハ): 第3条「ユーザーは、本製品を使用することによって生成した合成音声を、商用または非商用を問わず利用することができます」。禁止事項(10)「本製品および本製品が参照するボイスバンクに類似またはそれらを模倣したソフトウェア製品やサービスの開発等に、本製品または合成音声を使用(機械学習または人工知能(AI)システムの学習素材として使用することを含む…)」。「VOCALOID」「VOCALO CHANGER」等は商標で、商標使用は別規約 — [VOCALOID6 製品エンドユーザー使用許諾契約書 PDF](https://ec.crypton.co.jp/download/pdf/eula_yamaha_v6editor.pdf)(PDF本文を抽出)
- **NEUTRINO**: 本体は「商用・非商用問わず無料で利用可能」、クレジット表記は任意、ゲームBGM可(キャラクター規約の確認必要)。Merrow / NAKUMO / Soma / Runo は商用・非商用とも利用可で報告・クレジット任意。東北きりたん・東北イタコ・東北ずん子・ずんだもん・四国めたん・大江戸ちゃんこは各プロジェクトの商用規約に従う — [NEUTRINO FAQ](https://studio-neutrino.com/faq/); [FAQ: 制作した音源は商用利用可能でしょうか？](https://studio-neutrino.com/ufaq/%E3%80%87%E3%80%87%E3%81%AF%E5%95%86%E7%94%A8%E5%88%A9%E7%94%A8%E5%8F%AF%E8%83%BD%E3%81%A7%E3%81%97%E3%82%87%E3%81%86%E3%81%8B%EF%BC%9F/); [NEUTRINO 利用許諾契約書 PDF](https://studio-neutrino.com/downloads/manual/EULA_NEUTRINO.pdf); [歌声ライブラリ利用許諾契約書 PDF](https://studio-neutrino.com/downloads/manual/EURA_neutrino_singer_library.pdf)
- **ACE Studio**: プリメイド音声はロイヤリティフリーで商用可(YouTube収益化・配信・クライアントワーク)、「third-party license required」タグ付きボイスは提供元ライセンスが必要 — [tetsu7017 2026-08-31更新](https://www.tetsu7017.com/blog/ace-studio-price-plan/)
- **初音ミク NT2**: 非営利・同人活動は従来通り可と解釈されるが「利用規約が厳しい」と話題に — [ニコニコ大百科](https://dic.nicovideo.jp/a/%E5%88%9D%E9%9F%B3%E3%83%9F%E3%82%AFnt)(商用はピアプロ・キャラクター・ライセンスの一次確認が必要)
- **ReSing**: 「すべての歌声モデルはアーティストとの正式な契約のもとで制作」 — [DTMステーション](https://www.dtmstation.com/archives/73627.html)

#### オープンモデル
- **YuE2-3B**: 重みは CC BY-NC 4.0、商用ライセンス窓口の記載なし — [HF m-a-p/YuE2-3B](https://huggingface.co/m-a-p/YuE2-3B); GGUF 版も CC BY-NC 4.0 — [HF ldov/YuE2-GGUF](https://huggingface.co/ldov/YuE2-GGUF); 「CC BY-NC 4.0(非商用)ライセンスのため商用利用は不可」 — [かみもと note 2026-09-13](https://note.com/sepiablue/n/n8f36a9ce81b0)
- **ACE-Step 1.5**: MIT、商用可 — [Techno-Edge 2026-04-13](https://www.techno-edge.net/article/2026/04/13/4986.html); 「コードはMITライセンス」「モデル重みにも商用を禁じる条項は置かれていません」、ただし「著作権・スタイル模倣まわりは自己責任での確認が前提」 — [issoh 2026-02-05](https://www.issoh.co.jp/tech/details/10868/)
- **HeartMuLa**: Apache-2.0(商用可) — [PC Watch 2026-01-29](https://pc.watch.impress.co.jp/docs/column/nishikawa/2081382.html)
- **DiffRhythm2**: Apache License 2.0 — [GitHub ASLP-lab/DiffRhythm2](https://github.com/ASLP-lab/DiffRhythm2)
- **Seed-VC**: オープンソースで無料提供(ライセンス種別は記事に未記載) — [Techno-Edge 2024-10-17](https://www.techno-edge.net/article/2024/10/17/3768.html)

#### 商用サービス
- **Suno**: 無料プラン商用不可、Pro($10/月)・Premier($30/月)商用可。「Pro / Premier 契約期間中に生成した楽曲は、解約後も商用利用権が永続的に保持される」(2026-01-07 声明)。無料時代の楽曲は後から有料化しても商用権は付かない — [AI日本語ラボ(2026年版)](https://web-wing.com/ai-labo/suno/guide); 無料は所有権 Suno 側、Pro/Premier はユーザー所有、オリジナル歌詞の権利はプラン無関係にユーザー、「各国の法律上の著作権保護を自動保証しない」 — [AI Geek 2026-07-25](https://www.aigeek.biz/2026/07/25/suno-tutorial-japanese-lyrics/); Pro 月$10(年払)/$12、Premier 月$30/$36 — [LUTA note 2025-10-23](https://note.com/luta_ai/n/nf60ce4e60683); Studio $30/月、商用利用権付き、月500曲 — [aipicks 比較](https://aipicks.jp/compare/suno-vs-udio)
- **Udio**: 2025-10 の UMG 和解・提携後、ユーザーの楽曲ダウンロードを停止(反発で48時間のみ再開)。2026 年は「ウォールドガーデン」(ストリーミングのみ、外部持ち出し不可)で、ライセンス済み音源で学習した新サービスへ移行予定 — [Digital Music News 2025-10-31](https://www.digitalmusicnews.com/2025/10/31/udio-downloads-disabled-umg-deal/); [Music Business Worldwide](https://www.musicbusinessworldwide.com/universal-music-settles-udio-lawsuit-strikes-deal-for-licensed-ai-music-platform); [RouteNote](https://routenote.com/blog/udio-stops-user-downloads-after-umg-deal-heres-why/); [DMN 2025-11-20](https://www.digitalmusicnews.com/2025/11/20/will-udio-still-exist-in-2026/)。料金 Free / Basic $10 / Pro $30 — [aipicks 比較](https://aipicks.jp/compare/suno-vs-udio)
- **ElevenLabs Music**: 2025-08 発表、商用対応・日本語歌詞対応・Merlin/Kobalt 提携 — [Ledge.ai 2025-08-13](https://ledge.ai/articles/elevenlabs_music_ai_commercial_japan_release)。Music v2(2026-05-26): 「ライセンス取得済みデータのみで学習」(Believe、Merlin、Kobalt)、Free $0・Starter $6 は商用不可、Creator $11 から商用可(Pro $99、Scale $299、Business $990)、API 約$0.40/分(50%値下げ)、3秒〜5分、MP3/WAV、日本語は「他言語に比べて評価が流動的」、インストに歌を追加する機能の記載なし — [AI Revolution 2026-06-13](https://ai-revolution.co.jp/media/elevenlabs-music-v2/)
- **Mureka**: V8 は 2026-01-28 リリース。Pro 月$9(年$86)、Premier 月$27(年$259)、有料プランで商用権付与、ボイスクローニング・リファレンス機能あり、インストへの後付け歌唱機能の明記なし — [WEEL 2026-10-02](https://weel.co.jp/?p=99088)
- **MiniMax-Music3**: 商用条件は記事に記載なし — [GIGAZINE EN 2026-08-14](http://gigazine.net/gsc_news/en/20260814-minimax-music3)

#### 日本固有の論点(JASRAC)
- JASRAC は 2026-06-12 に AI 利用作品の取扱指針を公表。「単純な指示に基づいてAIが自律的に歌詞や楽曲を生成するなど『人間の創作的寄与が認められない作品は、著作物に該当しないため管理しない』」。歌詞・楽曲の一方のみ AI の場合は人間が創作した側のみ管理対象。届け出時に人間の創作的寄与を保証させ、疑義があれば資料提出を求める — [熊本日日新聞 2026-06-12](https://kumanichi.com/articles/2001825)
- 「AI作曲サービスの利用規約上の『商用利用可』と著作権の発生・登録可否は別問題」で、人間の創作的関与を示せないと第三者の無断利用を止められない — [aipicks 用語集(検索結果要約)](https://aipicks.jp/glossary/ai-music-copyright-management)

### Inferences
- ユーザーのアプリの現行パイプラインのうち「YuE2-3B 再生成」経路は、出力を商用利用する用途では使えない(CC BY-NC 4.0)。「ACE-Step 1.5 lego → Demucs → Seed-VC」経路は ACE-Step(MIT)側は問題ないが、Seed-VC の参照音声(声の主)の権利と、Demucs(MIT)自体は問題なし、という整理になる。
- 歌声合成ソフトを組み込む場合、VoiSona 規約の「本サービスを組み込んだサービスを第三者に提供」「ネットワーク越しに第三者に利用させる」禁止条項に注意が必要で、ローカル個人利用の Web アプリであれば本人利用の範囲だが、配布・公開サービス化は事前許諾事項に該当しうる(規約条文からの推論)。
- JASRAC 指針により、生成系で作った歌メロ・歌詞をそのまま使うと「管理対象外(非著作物)」扱いになるリスクがあり、「人間がメロディを書き、歌声合成ソフトで歌わせる」チェーンのほうが権利面でも説明しやすい。

### Gaps
- **Synthesizer V(Dreamtonics)の EULA・商用条件は取得できなかった**(公式サイト 403)。サードパーティ歌声DB(重音テト等)の商用条件も未確認。
- ピアプロ・キャラクター・ライセンス(初音ミク NT2)の 2025–2026 年の商用条件の一次確認は未了。
- VoiSona 規約 第7条3項(3)に「…機能(名称の如何を問いません)を利用することにより得られた追加ボイスライブラリの合成音声は、商用利用することはできません」という条項があるが、抽出テキストで対象機能名が欠落しており(無料お試し系の機能と推測)、要原文確認。
- Udio の 2026 年「新サービス」が 2026-10 時点で開始したか、ダウンロードが再開されたかは未検証(検索上限)。
- MiniMax-Music3 / Mureka のライセンス原文、ElevenLabs の日本語歌唱に関する日本語圏ユーザー評価は未取得。
- JASRAC 指針の原文(JASRAC サイト)は未取得。報道(熊本日日新聞=共同配信とみられる)に依拠。
- 5ch 系・X の権利議論(「Suno 曲を JASRAC 登録できるか」等)は未取得。
