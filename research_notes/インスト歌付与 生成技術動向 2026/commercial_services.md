# 商用(クローズド)AI音楽サービスの「インスト歌付与」対応と歌声品質の到達点 — 2026年10月8日時点のファクトシート

調査日: 2026-10-08。本メモの筆者(リサーチ担当)の学習知識は2026年6月頃までのため、2026年7月〜10月の動向はすべてWeb検索・取得で確認した。確認できなかった事項は各節の Gaps に明記。日付は原則「出典が示す日付」。価格・仕様は取得日(2026-10-08)時点のページ内容。

---

## 0. サービス別ファクトシート(2026年10月時点・日付付き)

### Takeaway
2026年10月時点で「**自分のインストをアップロードし、原曲を保ったまま歌を載せる**」を公式機能として持つ商用サービスは **Suno の Add Vocals(ベータ、Pro/Premier限定)** だけが確認できた。他社(ElevenLabs / MiniMax / Mureka / Google Lyria系 / Udio / Stable Audio / Kling / Alibaba HappyShrimp)は「テキスト→フル楽曲」生成が中心で、参照音声は「スタイル参照(音を複製しない)」か「カバー(再レンダリング)」に留まる。

### Cited Findings

#### Suno(米)
- **v6 ファミリー(2026-09-09)**: v6(「reliable, precise and consistently delivers polished music」)、v6-wild、v6-mini(無料含む全員)。Warner Music Group・BMG・Believe と共同開発、「Create with text, audio, images and video」、セクション単位の自然言語編集、マッシュアップ、音素材のサンプリング — [Suno blog: Introducing v6](https://suno.com/blog/introducing-v6)
- v6 の学習データは「trained from scratch on a new set of data that is not the same data that previous models were trained on」(CPO Jack Brody)。**旧モデル(v4.5/v5/v5.5)は全て退役**。レーベルとの「revenue share」開始 — [Music Ally 2026-09-09](https://musically.com/2026/09/09/suno-launches-its-v6-ai-music-models-heres-what-you-need-to-know/)
- 1生成の最大長は v6/v6-wild/v6-mini とも **8分** — [Suno Help: song length](https://help.suno.com/en/articles/13924929); [Suno Help: What's new in v6](https://help.suno.com/en/articles/13924801)
- リリースノート(抜粋): 2026-10-05 Albums / 2026-10-01 **Speech(beta)**(語りとBGMを同時生成)/ 2026-09-17 Studio MIDI改善 / 2026-09-09 v6 / 2026-08-13 **Studio 2.0**(ブラウザDAW、MIDI・エフェクト・自動化、Premier)/ 2026-08-07 Voices をモバイル展開 / 2026-07-20 Web に Duration スライダー(V5.5) — [Suno release notes](https://suno.com/release-notes)
- **v5.5(2026-03-26)**: Voices(自分の歌声を登録、Pro/Premier)、Custom Models(自作曲でパーソナライズ、最大3つ)、My Taste — [Suno blog v5-5](https://suno.com/blog/v5-5)
- v5 と Suno Studio は 2025年9月、v4.5 は 2025年5月、v4 は 2024-11-19 — [Wikipedia: Suno (platform)](https://en.wikipedia.org/wiki/Suno_(platform)); Studio 公式発表は 2025-09-25(「generative audio workstation」、Premier限定、マルチトラック、ステム/MIDI書き出し、音声アップロード)— [Suno blog: Suno Studio](https://suno.com/blog/suno-studio)
- **Add Vocals / Add Instrumental は 2025-07(v4.5+)導入** — [Music Ally 2025-07-18](https://musically.com/2025/07/18/sunos-latest-update-lets-users-add-vocals-and-instrumentals/)
- 公式ヘルプ(Add Vocals): 「Add Vocals will layer on a custom vocal based on lyrics you provide」「Upload an instrumental, generate one using the Instrumental toggle in the create form, or use stems to create one from an existing song」「This beta feature is currently available exclusively to Pro and Premier users」「adjusting the 'Audio Strength' slider in advanced options—it will determine how much the new song adheres to the old instrumental」 — [Suno Help: Add Vocals](https://help.suno.com/en/articles/6882817)
- 出力形式: MP3 は全プラン、**WAV は Pro/Premier(suno.com)**、ステムは曲にステムが存在する場合に個別DL可(DL枠を消費しない)、MIDI は Premier の Studio 曲のみ — [Suno Help: downloads](https://help.suno.com/en/articles/13926081)。サンプルレートは公式記載なし(Gaps)。
- **ダウンロード上限(2026-09-03 発効)**: Pro 20曲/月、Premier 60曲/月、無料はトライアルDLのみ。ライブラリ全体に遡及。Studio のワークフローは対象外。商用利用は「permitted download」を得た出力に限る(規約) — [Jack Righteous 2026-09](https://jackrighteous.com/en-us/blogs/guides-using-suno-ai-music-creation/suno-premier-60-song-download-limit-september-3-2026); [AI Musicpreneur](https://www.aimusicpreneur.com/ai-tools-news/suno-download-caps-free-pro-premier-september-2026/)
- 料金ページ(2026-10-08取得): Free $0(50クレジット/日、DL不可、商用不可、v6-mini)、Pro **$8/月**($6.40 年払)2,500クレジット、20DL/月、商用可、v6/v6-wild、Premier **$24/月**($19.20 年払)10,000クレジット、60DL/月、Studio、「30-min audio upload」。Free は「basic upload (8 min)」 — [Suno pricing](https://suno.com/pricing)。※他媒体は Pro $10 / Premier $30 と記載([Undetectr 2026-09-25](https://undetectr.com/blog/mureka-ai-review))。地域・キャンペーン差の可能性(Gaps)。
- アップロード仕様の公式ヘルプ(古い記事): 「between 6 and 60 seconds」(標準)、Pro/Premier は「up to 120 seconds」、権利を自分が保有する旨の同意が必要 — [Suno Help: Upload Audio](https://help.suno.com/en/articles/2477633)。料金ページの「8分/30分」と矛盾(ヘルプ側が古い可能性。Gaps)。
- **公式API**: 2026-07-01 に CPO が「We're exploring a developer API」「start with a curated group of partners」と表明、Typeform で受付、時期未定 — [MBW 2026-07-02](https://www.musicbusinessworldwide.com/suno-explores-developer-api-seeking-apps-that-unlock-experiences-generative-music-makes-possible-for-the-first-time/); [Digital Music News 2026-07-03](https://www.digitalmusicnews.com/2026/07/03/suno-is-opening-an-api-partner-program/)。2026年9月時点でも公開セルフサーブAPI・価格表は無し(第三者API業者の記述) — [MusicGPT](https://musicgpt.com/blog/suno-api); [GPTProto(「2026-09-03 に公式API入口あり」との記述は未検証)](https://gptproto.com/blog/suno-api)
- 事業規模(2026-02): 有料会員200万、ARR $3億、累計1億ユーザー超、2026-06 Series D $4億超・評価額 $54億 — [MBW 2026-07-02](https://www.musicbusinessworldwide.com/suno-explores-developer-api-seeking-apps-that-unlock-experiences-generative-music-makes-possible-for-the-first-time/)

#### Udio(米)
- 2025-10-29 UMG と和解し、2026年にライセンス済み新プラットフォームを共同開発と発表 — [MBW 2025-10](https://www.musicbusinessworldwide.com/universal-music-settles-udio-lawsuit-strikes-deal-for-licensed-ai-music-platform/); [Billboard](https://www.billboard.com/pro/ai-music-udio-settles-lawsuit-universal-music-group/)
- **2025-10-29 以降、音声・動画・ステムのダウンロードを全プランで停止**(2026年9月時点も継続、復活日未定)。出力 48 kHz ステレオ、32秒/130秒生成+Extend、Sessions エディタ、inpainting、Voices(2025-09)。料金 Free / Standard $10(2,400クレジット)/ Pro $30(6,000クレジット) — [Undetectr: Udio review 2026(2026-09)](https://undetectr.com/blog/udio-review-2026)
- 新プラットフォームは 2026年前半予定→2026-07-11 時点で未公開、2026-08-20 時点で「neither company has officially confirmed the platform's public launch」。UMG 契約は「per-generation royalty of $0.002 to $0.005」「walled-garden」(報道) — [Chartlex lawsuits tracker(2026-08-20更新)](https://www.chartlex.com/blog/business/music-industry-ai-lawsuits-tracker-2026); [Chartlex walled garden](https://www.chartlex.com/blog/business/udio-umg-walled-garden-explained-2026)
- 2026年9月: 「downloads are still off」、WMG・Merlin・Kobalt とも契約、BuyDRM によるストリーム暗号化・透かし・フィンガープリントを採用予定(MBW 2026-07 報道の引用) — [Jack Righteous: Udio licensing 2026](https://jackrighteous.com/en-us/blogs/music-creation-process-guide/udio-ai-music-licensing-2026-creator-future); [Undetectr: Udio download](https://undetectr.com/blog/udio-download)
- 公式APIなし。第三者経由の推定単価 $0.045–0.175/曲 — [APIFrame 2026-09-11](https://apiframe.ai/blog/ai-music-api-pricing-2026)

#### ElevenLabs(Eleven Music / ElevenMusic)
- **Music v2(2026-05-27)**: 区間 inpainting(「leaving the rest of the song bit-for-bit unchanged」)、セクション構成、曲中ジャンル転換、速いラップ、SFX 埋め込み。対応言語に「English, Spanish, German, and Japanese among others」。Believe・Merlin・Kobalt 等のライセンス済みデータで学習、「cleared for commercial use from day one」。評者は「Suno v5 still wins on raw vocal realism」 — [BuildFastWithAI review](https://blog.buildfastwithai.com/elevenlabs-music-v2-review-2026); [MBW: section-by-section editing](https://www.musicbusinessworldwide.com/elevenlabs-adds-section-by-section-song-editing-to-elevenmusic-as-suno-udio-and-google-build-out-rival-tools/)
- **Music v2.5(2026-09-11 公開)**: 「The instruments sound real. Songs have more layers, more movement」、ボーカル主体ジャンルで改善、**47,885 プロンプト対の社内ブラインド比較で v2 より多数派に選好**、ロスレスDL(Free 5/日、Pro 400/月)。UMG 契約(2026-09-10)とは「separate from Music 2.5, and no UMG artist music was used to train this model」 — [MBW 2026-09](https://www.musicbusinessworldwide.com/elevenlabs-launched-music-v2-5-shortly-after-announcing-its-umg-licensing-deal/); [Music Ally 2026-09-14](https://musically.com/2026/09/14/elevenlabs-unveils-music-v2-5-but-umg-wasnt-involved/)
- API 仕様: `model_id` = music_v1 / music_v2 / music_v2_5、`music_length_ms` 3,000–600,000、`force_instrumental`、`composition_plan`(v2/v2.5 は chunk 単位で `conditioning_ref` による音声コンディショニング、強度 low〜xhigh)、出力は mp3(22.05–48 kHz, 32–320 kbps)/PCM(8–48 kHz)/opus 等、歌詞は1セクション30行×200字、「Use English language for best result」 — [ElevenLabs API: compose](https://elevenlabs.io/docs/api-reference/music/compose)
- 能力ドキュメント: 「minimum duration of 3 seconds and a maximum duration of 5 minutes」、MP3「44.1kHz, 128-192kbps」と WAV、**Audio Reference は約30秒までのアップロードで「guide the style and sound」し「does not copy or remix the uploaded audio, and the result remains a newly generated composition」** — [ElevenLabs docs: Music](https://elevenlabs.io/docs/overview/capabilities/music)
- **Vocals(2026-07-22)**: 自分の声や Vocal Library の声で一貫したボーカル、Voice-to-Song(声の録音→楽曲) — [ElevenLabs blog: Vocals](https://elevenlabs.io/blog/introducing-vocals-a-consistent-voice-for-your-elevenmusic-songs); Styles / Finetunes(自作曲でモデル微調整)— [ElevenLabs blog: Finetunes](https://elevenlabs.io/blog/introducing-music-finetunes-in-elevencreative); ステムは Creator 2–4、Pro 最大6、「Music v2 supports … English, Spanish, French, German, Japanese and many more」 — [elevenlabs.io/music](https://elevenlabs.io/music)
- ElevenMusic iOS アプリ(2026-04-02): 無料 7曲/日、Pro $9.99/月で 500曲/月 — [TechCrunch 2026-04-02](https://techcrunch.com/2026/04/02/elevenlabs-releases-a-new-ai-powered-music-generation-app/)
- UMG との複数年契約(2026-09-10): ファン向けのライセンス済み新プラットフォーム(既存の Music API / ElevenMusic とは「distinct and offered separately from」) — [MBW](https://www.musicbusinessworldwide.com/elevenlabss-11b-valuation-is-more-than-twice-the-size-of-sunos-its-just-struck-a-global-ai-music-deal-with-umg/); [Variety](https://variety.com/2026/music/news/umg-elevenlabs-ai-powered-music-platform-licensing-1236857240/)

#### MiniMax Music(中国)
- **Music 2.5(2026-01-28)**: 「smooth, continuous pitch transitions, naturally evolving vibrato, and flexible shifts between chest and head resonance」、14種の構造タグ、100+楽器 — [MiniMax news](https://www.minimax.io/news/minimax-music-25)。Replicate のモデル説明: 歌詞 1–3,500字、sample_rate 16k/24k/32k/44.1k(既定44.1k)、mp3/wav/pcm、「Up to ~5 minutes per generation」、**「English and Mandarin Chinese have the strongest support. Other languages work but with less consistent pronunciation」** — [Replicate: minimax/music-2.5](https://replicate.com/minimax/music-2.5); fal.ai 単価 $0.15/生成 — [fal.ai](https://fal.ai/models/fal-ai/minimax-music/v2.5)
- Music 2.6 は 2026-04-10 公開(非公式まとめサイト) — [minimax-music.com](https://www.minimax-music.com/minimax-music-2-6)
- **Music 3(3.0)(2026-08-13)オープンウェイト**: 8B Global LLM + 0.6B Local LLM + 2.4B Flow Matching + 123M Flow-VAE、「32 kHz, 16-bit stereo WAV」、「up to five minutes」 — [ComfyUI blog](https://blog.comfy.org/p/minimax-music-3-state-of-the-art); HF カード: 24GB+ VRAM 推奨、CPU オフロードで「fits even 8 GB video cards」、参照音声入力の記載なし — [HF: MiniMaxAI/MiniMax-Music3](https://huggingface.co/MiniMaxAI/MiniMax-Music3)
- ライセンス: 「MiniMax-Music3 COMMUNITY LICENSE」(2026-08-06 改訂)。年間売上 $2,000万超の事業者は事前の書面許諾が必要、商用製品UIに「MiniMax-Music3」表示義務、地域制限なし — [HF LICENSE 原文](https://huggingface.co/MiniMaxAI/MiniMax-Music3/raw/main/LICENSE); [NYU Shanghai RITS 解説](https://rits.shanghai.nyu.edu/ai/minimax-opens-music-3-0-weights-no-territorial-carve-out-this-time/)。※[mer.vin](https://mer.vin/news/minimax-music-3-is-open-weight-but-not-open-for-business/) は「CC BY-NC 4.0」と記載しており**矛盾**。一次資料(LICENSE ファイル)を優先。
- **公式API**: 「Starting August 20, 2026, the paid APIs (Music Generation and Lyrics Generation) will no longer be available to new users; existing paying users can continue」。現行モデル music-3.0 / music-cover、歌詞 10–1,000字、`is_instrumental`、`audio_url` はカバー生成用、出力 44.1 kHz MP3 256 kbps — [MiniMax platform docs](https://platform.minimax.io/docs/guides/music-generation)。API 単価は「$0.15 per generation of up to five minutes」(API 提供は 2026-07-16 から) — [NYU Shanghai RITS](https://rits.shanghai.nyu.edu/ai/minimax-opens-music-3-0-weights-no-territorial-carve-out-this-time/)
- MiniMax 自身の統制されたリスニングテストは「MiniMax has published no controlled listening test for Music 3.0 — no MOS scores, no A/B comparison」 — [NYU Shanghai RITS](https://rits.shanghai.nyu.edu/ai/minimax-opens-music-3-0-weights-no-territorial-carve-out-this-time/)

#### Mureka(昆仑万维 Kunlun Tech / Skywork、中国)
- モデル系譜: mureka-7 + o1(2025-07-29)、7.5(2025-09-25)、7.6 + o2(2025-12-09)、**V8(API 2026-03-02、消費者向けは 2026-01-28 報道)**、**V9(API 2026-04-09)**、**V9.5(2026-07、O3「reflective reasoning」+ MuCo エージェント、報道ベース)**。MusiCoT(Music Chain-of-Thought)。ボイスクローン、5/12ステム分離、ファインチューニングAPI、インスト専用エンドポイント — [invideo: Mureka explained(2026-08)](https://invideo.io/blog/mureka-ai-music-generator/); V8 発表 — [AIbase](https://www.aibase.com/news/25052)
- Web 料金(2026-09-25時点): Free(4曲/日、DL不可)、Pro $10/月($8 年払)「unlimited MP3 downloads, full commercial rights …, extend, section editing, reference tracks and remix」、Premier $30/月($24 年払)「WAV, splitting into up to 12 stems, MIDI and DAW session downloads, Mureka Studio, and professional voice cloning」。**対応10言語: 中・英・日・韓・葡・西・独・仏・伊・露** — [Undetectr: Mureka review(2026-09-25更新)](https://undetectr.com/blog/mureka-ai-review)
- API: `POST /v1/song/generate`(自作歌詞)、`/v1/instrumental/generate`、`ref_id`(スタイル参照トラック)、`vocal_id`(アップロードした歌声)、`motif_id`(メロディ動機) — [dev.to/useapi](https://dev.to/useapi/how-to-generate-ai-music-with-the-mureka-api-suno-udio-alternative-32aj); [APIFrame Mureka guide](https://apiframe.ai/guides/mureka-api-guide); 公式ドキュメント入口 — [platform.mureka.ai/docs](https://platform.mureka.ai/docs/)
- API 単価(第三者記載): V7.6 $0.03/曲、O2・V8・V9 $0.045/曲、V9.5 $0.15/曲(ベータ $0.045、2026-08-28 まで) — [Undetectr](https://undetectr.com/blog/mureka-ai-review)(検索要約経由); 別推定 ~$0.07/曲 — [APIFrame 2026-09-11](https://apiframe.ai/blog/ai-music-api-pricing-2026)。公式価格ページは取得できず(Gaps)。
- 学習データの出所は「undisclosed」 — [invideo](https://invideo.io/blog/mureka-ai-music-generator/)

#### Stability AI(Stable Audio 2.5 / 3.0)
- **Stable Audio 2.5(2025年)**: 最大3分、H100 で2秒未満、audio inpainting、**歌声は「vocal-like melodies without intelligible words」(インスト特化)** — [The Decoder](https://the-decoder.com/stability-ai-releases-stable-audio-2-5-for-faster-and-more-complex-ai-generated-music/); [Stability AI 公式](https://stability.ai/news-updates/stability-ai-introduces-stable-audio-25-the-first-audio-model-built-for-enterprise-sound-production-at-scale)
- **Stable Audio 3.0(2026-05-20)**: Small/Small-SFX 459M・Medium 1.4B はオープンウェイト、Large 2.7B は API/企業向けのみ、Medium は「up to 6:20 minutes」、UMG/WMG との提携でライセンス済みデータのみ、年商 $100万超は企業ライセンス必須 — [The Decoder 2026-05-20](https://the-decoder.com/stability-ai-launches-stable-audio-3-0-with-up-to-six-minute-tracks-and-open-weights/); **歌声は生成しない**(「currently does not generate vocals」) — [Dubspot review](https://blog.dubspot.com/stable-audio-3-review)

#### Google(Lyria 3 / 3 Pro / 3.5、Flow Music、ProducerAI)
- **Lyria 3(2026-02-18)**: Gemini アプリで30秒曲、歌詞言語は「English, German, Spanish, French, Hindi, **Japanese**, Korean and Portuguese」、テキスト/写真/動画入力、SynthID、18歳以上全員(AI Plus/Pro/Ultra は上限増) — [Google blog](https://blog.google/innovation-and-ai/products/gemini-app/lyria-3/)
- **Lyria 3 Pro(2026-03-25)**: 最大3分、構成(intro/verse/chorus/bridge)理解、Gemini API・Vertex AI(public preview)・Google Vids・Gemini アプリ・ProducerAI で提供 — [Google blog](https://blog.google/innovation-and-ai/technology/ai/lyria-3-pro/)
- **ProducerAI(旧 Riffusion)を Google が買収(2026-02-24)**、Google Labs 配下、Lyria 3 + Gemini + Veo + Nano Banana — [MBW](https://www.musicbusinessworldwide.com/google-acquires-ai-music-platform-and-suno-challenger-producerai/); [Music Ally 2026-02-25](https://musically.com/2026/02/25/google-buys-ai-music-startup-producerai-formerly-riffusion/)
- **Flow Music(2026-04-18, flowmusic.app)**: Lyria 3、Replace(区間編集)/Extend、Veo で MV、無料の日次クレジット — [CreativeAI News](https://www.creativeainews.com/blog/google-flow-music-launch-lyria-3-ai-studio/)
- **Lyria 3.5(2026-07-29)**: Flow Music で提供、歌詞の文脈・ボーカルの「表現力や発音の自然さが向上」、30秒〜約3分の可変長、テンポ/長さ/ボーカル/ドラム/ベースの編集コントロール — [AI速報 2026-07-31](https://aisokuho.com/2026/07/31/google-announces-lyria-3-5-music-generation-ai/); DeepMind モデルページ「Our latest model with improved vocals, musicality, and variable song lengths」「up to 3 minutes long」、入力はテキストと画像 — [DeepMind: Lyria](https://deepmind.google/models/lyria/)
- Gemini API 価格: **Lyria 3.5(Full Song)$0.08/曲、Lyria 3 Clip Preview(30秒)$0.04/曲、Lyria 3 Pro Preview $0.08/曲**、無料枠なし — [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing); 出力「44.1 kHz high-fidelity stereo」MP3(3.5 は WAV も可)、自作歌詞可([Verse] 等のタグ)、**音声入力なし**、「Multi-turn editing」非対応 — [Gemini API: music generation](https://ai.google.dev/gemini-api/docs/music-generation)
- Flow Music 料金(日本語媒体): Starter 約$8/月、Plus 約$24/月、Member 約$64/月、Google AI Pro 加入者は Plus 相当が追加費用なし。商用利用権は「各種メディアで報じられていますが、Google公式ヘルプでの明文表現までは確認できていません」 — [AI Revolution(2026-07)](https://ai-revolution.co.jp/media/google-lyria-3-5/); ProducerAI 側は Free/Starter $6/Plus $18/Member $48、3分上限、「non-English lyrics are frequently mispronounced or garbled」 — [fast.io review 2026](https://fast.io/resources/producer-ai-review-2026/)

#### 中国勢ほか
- **Kling 3.0(快手、2026-02-07)**: 動画生成のネイティブ音声(台詞・ナレーション・**歌・ラップ**・環境音・音楽)を一括生成、言語は中・英 — [Flowith: Kling 3 FAQ](https://flowith.io/blog/kling-3-faq-lip-sync-audio-4k/); [HowAIWorks: Kling 2.6](https://howaiworks.ai/blog/kling-ai-video-2-6-native-audio-2025)。音楽単体サービスではない。
- **Alibaba HappyShrimp 1.0(2026-08-17 ベータ)**: 感情・物語・ジャンルの指示から「melodies, arrangements, lyrics and vocals」を生成、自作歌詞可、中国風/ポップ/ロック/EDM/ジャズ、太合音楽と提携。言語・地域・価格・API は未記載 — [The Star 2026-08-18](https://www.thestar.com.my/tech/tech-news/2026/08/18/alibaba-launches-ai-music-generation-model-happyshrimp-in-beta)
- **ByteDance**: Seed-Music(2024-09-18、歌声クローン含む統合フレームワーク)、豆包アプリの作曲機能(2024-09)、海绵音乐(Haimian)アプリ — [MBW](https://www.musicbusinessworldwide.com/bytedance-has-been-building-an-ai-music-beast-with-a-little-help-from-the-beatles-and-michael-jackson/); 2026-08 時点で ByteDance の攻勢が Tencent Music の会員・広告を圧迫 — [Caixin 2026-08-12](https://www.caixinglobal.com/2026-08-12/tencent-music-leans-on-parent-ecosystem-as-rivals-surge-102473405.html)
- **Tencent Music「Lingyin Engine」**: 歌手の声を複製して「any style and language」で楽曲化、2022-09 までに1,000曲超、AI歌手曲「Today」が1億再生超(2022年の記事) — [MBW 2022](https://www.musicbusinessworldwide.com/over-1000-songs-human-mimicking-ai-vocals-have-been-released-by-tencent-music-in-china-one-of-them-has-over-100m-streams/)
- **Sonauto → Treblo(2026年に改称)、モデル Melodia v3**: BPM 指定・構造指定・複数スタイル参照、ステム書き出し — [TuneSona: Sonauto review](https://www.tunesona.com/blog/sonauto-ai-review/); AA ボーカル・リーダーボードで Elo 978(最下位) — [Artificial Analysis](https://artificialanalysis.ai/music/leaderboard/vocals)
- **「インストに歌を付ける」をうたう第三者Webツール**(Vocuno「Add Vocals to Instrumental」、Melodusk、MusicWave、muapi「Suno Add Vocals」プレイグラウンド、docs.sunoapi.org の「Add Vocals」エンドポイント)は、非公式 Suno API の再販・ラッパーと見られる — [muapi Suno Add Vocals](https://muapi.ai/playground/suno-add-vocals); [sunoapi.org docs(非公式)](https://docs.sunoapi.org/suno-api/add-vocals); [Vocuno](https://vocuno.com/add-vocals-to-song)

### Inferences
- 2026年に主要各社は「ライセンス済みデータでの再学習」(Suno v6、ElevenLabs、Stable Audio 3)か「囲い込み(walled garden)」(Udio)へ舵を切り、**出力の持ち出し(ダウンロード)制限がプロダクト差別化の主軸**になった。ローカル生成に DL 上限が無いことは、商用サービスに対する実用面での相対的優位になりうる。
- Suno の「Create with text, audio …」(v6)と Studio 2.0 のステム生成は、Add Vocals 以外にも「インストをタイムラインに置いて歌ステムを生成」という経路を示唆するが、公式に「アップロードしたインストに時間同期した歌を生成する」と明記した資料は見つからなかった(推測)。

### Gaps
- Suno の出力サンプルレート・ビット深度の公式記載、Add Vocals のクレジット消費(第三者 [UlazAI](https://ulazai.com/docs/suno-api/) は「12 credits」と記載、未検証)、v6 で Add Vocals が動作するかの公式確認(v6 ヘルプの機能一覧に Add Vocals の記載なし)。
- Suno 料金ページで観測した Pro $8 / Premier $24 が恒常価格かキャンペーン/地域価格か。
- Udio の新プラットフォームが 2026-10-08 時点で公開されたかの確認(2026-08-20 時点の「未確認」が最新の裏付け)。
- Mureka の公式 API 価格ページ、最大長・サンプルレート。MiniMax 2.6 の一次ソース(公式ニュースは取得できず)。
- Lyria 3.5 の Google 公式ブログ(日本語メディアと DeepMind ページで代替)。Flow Music の国別提供状況と商用利用規約の公式明文。
- Kling 以外の中国勢(NetEase 等)、HappyShrimp の言語対応と API。

---

## 1. 「自分のインストに歌を付ける」ワークフローを本当に提供しているのはどこか/同期・ミックス品質と既知の失敗モード

### Takeaway
公式に「インストをアップロード→歌詞を与えて歌を重ねる」を提供するのは **Suno Add Vocals(2025-07〜、ベータ、Pro/Premier)のみ**。ただし Suno はインストを「保持」するのではなく **Audio Strength スライダーで元音源への追従度を調整しつつ全体を再生成**する方式で、ユーザー報告では「インストが変わる・リフが差し替わる」「高強度でリロールを繰り返す」といった失敗モードが常態化している。ElevenLabs(Audio Reference は30秒・スタイルのみ)、MiniMax(カバー=再レンダリング)、Mureka(ref/vocal/motif 参照)、Google(音声入力なし)、Udio(DL不可)は該当しない。

### Cited Findings
- Suno 公式: 「Add Vocals will layer on a custom vocal based on lyrics you provide」、入力は「Upload an instrumental, generate one using the Instrumental toggle …, or use stems」、**「'Audio Strength' slider … will determine how much the new song adheres to the old instrumental」**、スタイル欄には「describe the instrumental+vocal you want to hear out the other side. This might involve describing the existing instrumental as best you can」、Pro/Premier 限定ベータ — [Suno Help: Add Vocals](https://help.suno.com/en/articles/6882817)
- Suno は Add Vocals を「upload any full song or instrumental track and replace the original vocal performance with new vocals」とも説明され、「Use it when the instrumental already has the groove, harmony or arrangement you want」。既知の問題として「The vocal does not sit naturally on the instrumental」「The new instrumental crowds the vocal」が列挙され、アップロード長・クレジット・対応モデルは意図的に未記載(「Feature placement, eligibility and labels can change」) — [Jack Righteous v4.5+ guide(2025-07-17、2026-09 更新)](https://jackrighteous.com/blogs/guides-using-suno-ai-music-creation/suno-v45-plus-features-guide)
- **ユーザー報告(Reddit r/SunoAI、2026-03-27)**: BandLab のインストを Add Vocals にかけたところ「suno change it. re work the patther or change the inturmental or complete change the song」。回答者の助言は Audio Strength「0,0,85-100 percent and reroll till lucky hit」、Cover を試す、ペルソナ作成、モデル(4.5〜5.5)を変える — [Reddit snapshot](https://reddit.sentinel-team.org/posts/1s4u94k/snapshots/2026-03-27T18%3A20%3A17.4177Z)
- 別のユーザーは「making instrumentals with sliders set to 0 to prevent melody changes, but found that half the riffs were still different」(検索要約、同スレッド群) — [Reddit snapshot 2](https://reddit.sentinel-team.org/posts/1s4rc92/snapshots/2026-03-27T18%3A20%3A17.4177Z)
- **日本語ユーザーの実演(2025-08-01、v4.5+)**: Add Vocals では Audio Strength 50% で「大きなアレンジはほとんどなく、自然にボーカルが追加されています」「生成する度にインストのメロディラインはほとんど変わりがないんですが、ボーカルは様々な生成がされて面白いです」。逆方向の Add Instrumental(アカペラ→伴奏)は「自分の歌声がそのまま反映されることはありませんでした」「音質が不安定になりがちでした」、歌詞は自動抽出で要修正 — [lilys.ai 日本語ノート](https://lilys.ai/ja/notes/suno-ai-song-20251209/suno-v4-5-add-instrumentals-acapella)
- Suno 生成物を DAW に取り込んだ際のテンポ・ドリフト事例: 「AI-generated audio starting in sync but drifting over time against a vocal track」、Logic の Time and Pitch Machine で補正 — [AudioSupport UK](https://audiosupport.co.uk/suno-ai-logic-pro-sync-fix-audio-drift-tempo-issues/)
- Suno Studio(2025-09-25)は「Audio upload capability」「Instant generation of unlimited stem variations including vocals, drums, and synths」「Export … stems as both audio and MIDI files」。Premier 限定、デスクトップ — [Suno blog: Suno Studio](https://suno.com/blog/suno-studio); Studio 2.0(2026-08-13)で MIDI 入力/録音、チャットバー生成、エフェクト、Premier 向け — [Suno release notes](https://suno.com/release-notes)
- Suno 無料プランの「basic upload (8 min)」、Premier の「30-min audio upload」 — [Suno pricing](https://suno.com/pricing)(一方、公式ヘルプの Upload Audio 記事は「between 6 and 60 seconds」「up to 120 seconds」と記載 — [Suno Help: Upload Audio](https://help.suno.com/en/articles/2477633))
- **ElevenLabs**: Audio Reference は「a short audio track to guide the style and sound」(約30秒まで)、「does not copy or remix the uploaded audio, and the result remains a newly generated composition」 — [ElevenLabs docs: Music](https://elevenlabs.io/docs/overview/capabilities/music)。inpainting は「a specific section of a **generated** song」が対象 — 同上。Voice-to-Song は「Start with a voice recording and generate an original track with your own voice」(歌→伴奏の逆方向) — [ElevenLabs blog: Vocals](https://elevenlabs.io/blog/introducing-vocals-a-consistent-voice-for-your-elevenmusic-songs)
- **MiniMax**: 公式 API の音声入力は `audio_url`/`audio_base64` を使う **music-cover(カバー生成)** のみ — [MiniMax platform docs](https://platform.minimax.io/docs/guides/music-generation); Music 3 の HF カードに参照音声入力の記載なし — [HF: MiniMax-Music3](https://huggingface.co/MiniMaxAI/MiniMax-Music3)
- **Mureka**: 参照は `ref_id`(スタイル参照)、`vocal_id`(歌声)、`motif_id`(メロディ動機)の3種 — [dev.to/useapi](https://dev.to/useapi/how-to-generate-ai-music-with-the-mureka-api-suno-udio-alternative-32aj)
- **Google Lyria 3.5 API**: 入力はテキストと画像(最大10枚)、「No mention of audio/reference audio input」、「Multi-turn editing」非対応 — [Gemini API: music generation](https://ai.google.dev/gemini-api/docs/music-generation); 「Music generation is a single-turn process. Iterative editing… is not supported」 — [invideo: Lyria explained(2026-08)](https://invideo.io/blog/lyria-ai-music-generator/); Flow Music は Replace/Extend(生成曲の区間編集)— [CreativeAI News](https://www.creativeainews.com/blog/google-flow-music-launch-lyria-3-ai-studio/)
- **Udio**: 2026年版レビューに「No stem export or audio upload capabilities mentioned」、かつ 2025-10-29 以降ダウンロード不可 — [Undetectr: Udio review 2026](https://undetectr.com/blog/udio-review-2026)
- **Stable Audio 2.5/3.0** は歌声非対応(前節参照)、**Kling** は動画内の歌唱(中・英)に限られる — [Flowith: Kling 3 FAQ](https://flowith.io/blog/kling-3-faq-lip-sync-audio-4k/)

### Inferences
- Suno Add Vocals は本質的に「音声条件付きの全体再生成(Cover の派生)」であり、ユーザーのローカル構成(元インストをそのまま残し、歌ステムだけを重ねる)とは設計思想が異なる。**元インストの完全保持**という点では、商用側に明確な優位は無い(むしろ Suno は保持を保証しない)。
- 一方で Suno はボーカルと伴奏を同一モデルで同時生成するため、ミックスの馴染み(「ボーカルが自然に乗る」)は構造的に有利。ローカル構成の「Demucs 抽出→オーバーレイ」は馴染み(リバーブ・EQ・サイドチェイン)で劣後しやすい(推測、Reddit の「does not sit naturally」報告の裏返し)。
- 2026年の各社の方向性(セクション編集・inpainting・ボイス固定)は「生成曲の編集」であって「持ち込み音源への追従」ではない。持ち込みインストへの時間同期を保証する商用ワークフローは、2026-10 時点で空白領域。

### Gaps
- Suno Add Vocals の**同期精度(拍ズレ・ドリフト)を定量評価したレビュー**は見つからなかった(体験談のみ)。v6 世代での Add Vocals の挙動変化も未確認。
- Suno Studio で「アップロードしたインストに合わせて歌ステムを生成」した実例・レビューは未発見。
- Mureka の Web アプリ側に「インストに歌を付ける」モードがあるかは未確認(API 仕様からは無いと推定)。
- Udio の Add Vocals 相当機能の有無(DL 不可のため実用性は無いが、機能の存在自体は未確認)。

---

## 2. 2026年の「歌声品質」のリーダーは誰か/最良のオープンウェイトとの差はどの程度か(測定可能な証拠)

### Takeaway
人手ブラインド比較(Artificial Analysis Music Arena、2026-10-08 取得)では **Suno v6(Elo 1142)が首位**、Mureka V9.5(1103)、Lyria 3.5(1052)、Eleven Music v2.5(1012)、MiniMax Music 3.0(1000、オープンウェイト)が続く。自動指標ベンチ WildSongBench(2026-09-12、中英のみ、YuE 開発元 m-a-p 作成)では YuE2(best-of-8)が Suno v5 と同等以上、ACE-Step 1.5 は Suno 各版より明確に下。**人手評価で商用首位と最良オープンウェイト(MiniMax Music 3.0)の差は約140 Elo(≒対戦勝率7割)**で、YuE2/ACE-Step は人手アリーナに未掲載のため直接比較できない。

### Cited Findings
- **Artificial Analysis AA-Music-Vocal v1.1(2026-10-08 取得、更新日の表示なし)**: 1. Suno v6 1142(CI 1127–1157, n=2,077) / 2. Suno v6-mini 1116 / 3. Mureka V9.5 1103 / 4. Mureka V9 1052 / 5. Lyria 3.5 1052 / 6. Lyria 3 Pro 1046 / 7. Eleven Music v2.5 1012 / 8. Eleven Music 1001 / 9. Eleven Music v2 1001 / 10. MiniMax Music 2.6 1001 / 11. MiniMax Music 3.0 1000(基準) / 12. MiniMax Music 2.5+ 987 / 13. Melodia v3(Sonauto)978。「Models are ranked using an Elo rating system derived from blind comparisons judged by our recruited human panel」 — [Artificial Analysis: Vocals leaderboard](https://artificialanalysis.ai/music/leaderboard/vocals)
- 同インスト部門でも Suno v6 1140、v6-mini 1109、Eleven Music 1021 — [Artificial Analysis: Instrumental leaderboard](https://artificialanalysis.ai/music/leaderboard/instrumental)
- AA の過去スナップショット(日付不明): Suno V5.5 1163、Mureka V8 1141、Suno V5 1089、MiniMax Music 2.6 1086、MiniMax 2.5+ 1086 — [BenchmarkList(AA music vocals)](https://benchmarklist.com/arenas/artificial_analysis_music_vocals/); 2025-07 の初回公開時は「Suno v4.5 is the leading Music Generation model followed by Riffusion's FUZZ-1.1 Pro … Udio's v1.5 Allegro places third in our Vocals」 — [Artificial Analysis on X(2025-07)](https://x.com/ArtificialAnlys/status/1950555928014844415)
- **WildSongBench(m-a-p、結果更新 2026-09-12、192プロンプト=中国語94+英語98、日本語なし)** SongBench Avg(↑)/ PER(↓): YuE2 best-of-8 6.9632 / 9.79%、Mureka 9 6.9377 / 11.69%、Suno v5 6.8721 / 8.10%、YuE2 6.7316 / 8.44%、Suno v5.5 6.7150 / 5.96%、Suno v4.5 6.6995 / 5.80%、**Suno v6 6.5562 / 7.58%**、Suno v6 Wild 6.4195 / 7.45%、LeVo 2 6.3247 / 26.12%、MiniMax Music 2.6 6.3222 / 24.55%、MiniMax Music 3 6.2830 / 6.27%、HeartMuLa 6.2483 / 10.71%、Muse 6.0349 / 33.42%、**ACE-Step 1.5 6.0118 / 7.46%**、DiffRhythm 2 5.2428 / 18.41%、YuE 1 4.9165 / 36.38%、SongBloom 4.2350 / 19.19%。「this is not a matched-compute comparison」 — [WildSongBench results.md](https://huggingface.co/datasets/m-a-p/WildSongBench/blob/main/benchmark/results.md); [WildSongBench dataset card](https://huggingface.co/datasets/m-a-p/WildSongBench)
- WildSongBench の解釈(2026-09-16): YuE2 は SongBench Avg と AudioBox PQ で首位だが、Suno v6 は SongEval・PER・AllMusicCaps で上回る。「The small gaps between the highest means do not establish statistical significance」「Scoring is automatic, not human preference」、YuE2 のローカル実行は「a 24 GB card」 — [Promptus: YuE2 vs Suno v6](https://www.promptus.ai/blog/yue2-vs-suno-v6-benchmark)
- **CMU Music Arena(学術、Sony AI/LMArena 共同)**: 2025-07-28〜08-31 の1,051票でのボーカル部門: riffusion-fuzz-1-0 1172.5、riffusion-fuzz-1-1 1087.3、preview-ocelot 1045.7、preview-jerboa 1034.4、**acestep 660.1(+75.5/−121.3、178票)**。Suno/Udio/ElevenLabs/Lyria/MiniMax/Mureka は未参加 — [arXiv 2507.20900v2](https://arxiv.org/html/2507.20900v2); [GCLef blog 2025-09-19](https://gclef-cmu.org/blog/posts/250919_MusicArena/)。データセットの最新サブセットは「2025_07-08」で、以後の更新は確認できない — [HF: music-arena-dataset](https://huggingface.co/datasets/music-arena/music-arena-dataset)
- ElevenLabs 社内ブラインド: v2.5 対 v2 で「47,885 prompt pairs」、v2.5 が「the majority of the time」選好 — [MBW 2026-09](https://www.musicbusinessworldwide.com/elevenlabs-launched-music-v2-5-shortly-after-announcing-its-umg-licensing-deal/)
- 一般聴取者の識別力: Deezer × Ipsos(8か国9,000人、2025-11 発表)で「97% of respondents couldn't distinguish between fully AI-generated tracks and human-made music in a blind listening test」、Deezer への完全AI曲は 2025-11 時点で日量50,000曲(全アップロードの34%) — [MBW 2025-11](https://www.musicbusinessworldwide.com/50000-ai-tracks-flood-deezer-daily-as-study-shows-97-of-listeners-cant-tell-the-difference-between-human-made-vs-fully-ai-generated-music/); 2026-07 には日次アップロードの50%超が AI — [Deezer newsroom 2026-07](https://newsroom-deezer.com/2026/07/ai-music-exceeds-50-percent-daily-uploads-deezer/)
- 評者の定性評価: 「Suno v5 still wins on raw vocal realism」(対 ElevenLabs Music v2) — [BuildFastWithAI](https://blog.buildfastwithai.com/elevenlabs-music-v2-review-2026); Udio は「vocal performances that capture vibrato, pitch glide and tone shading」で「raw audio quality still sits at the top of the AI music field alongside Suno」 — [Undetectr: Udio review 2026](https://undetectr.com/blog/udio-review-2026); 日本語評者「ボーカルのリアルさやミックスではMureka V8がSuno V5/V6を上回る」 — [note: GRAPHITE 2026-02-04](https://note.com/rosy_puma1215/n/n7de975cca604); ProducerAI は「Suno v5.5 has superior vocals」 — [fast.io](https://fast.io/resources/producer-ai-review-2026/)
- Suno v6 への日本人ユーザー評価は割れる: 「音がかなり綺麗」「日本語歌詞の破綻の少なさ」(2026-09-13) — [茉白トキ](https://mashirotoki.substack.com/p/suno-v6); 「音がグッと前に出てくる安定感」、女性ボーカルは「ニュアンスがとても豊か」(2026-09-14) — [tk](https://tkrock.substack.com/p/suno-v6); 一方「こもっている」、V4.0 相当に退行、カスタムボイスの声質が変わった(2026-09-10) — [Moonlit Vox Records](https://note.com/moonlitvox/n/n8437826c50cf)
- **オープンウェイトのローカル実測(RTX 3060 12GB、2026-08-14)**: MiniMax Music 3 は「音質的には、まあ…まだまだですね。Sunoでいうと4.5より少し下」、30 steps で17分/曲、50 steps で「割と実用レベルに近づくかも」 — [note: cityedge](https://note.com/sora_papa/n/n258b032cf7ad)
- ACE-Step 1.5 の既知アーティファクト(第三者レビュー): 「metallic timbre, sibilance distortion, and occasional pitch glitches during sustained notes … most prominent in higher registers and falsetto」、品質は「matches or exceeds Suno v4.5 … approaches Suno v5」と主張 — [AI Films Studio](https://studio.aifilms.ai/blog/ace-step-1-5-music-generation-open-source)(宣伝色のある二次情報)

### Inferences
- Elo 差から勝率を換算すると、Suno v6(1142)対 MiniMax Music 3.0(1000)は約69%(1/(1+10^(−142/400)))、対 Eleven Music v2.5(1012)は約68%、対 Mureka V9.5(1103)は約56%。**商用首位と最良オープンウェイトの差は「明確だが圧倒的ではない」**水準。
- WildSongBench は作成者(m-a-p)が YuE2 の開発元であり、自動指標・中英限定・候補選択プロトコル不揃いという制約がある。YuE2 が Suno と「同等」という結論は、人手評価で裏付けられていない。
- ACE-Step 1.5 は PER(7.46%)が Suno v6(7.58%)並みで**歌詞の明瞭さは商用級**だが、総合的な音楽性(SongBench 6.01 対 6.56)と音色アーティファクトで差がある。「歌詞は聞き取れるが声が人工的」というプロファイル。
- ユーザー環境(RTX 3060 12GB)では、YuE2 推奨の 24GB 級 GPU や MiniMax Music 3 の 24GB 推奨に届かず、オフロード運用で生成時間が十数分になる(MiniMax 実測)。品質差に加えて**反復回数(リロール)の差**が商用との体感差を広げる。

### Gaps
- YuE2 / ACE-Step 1.5 / DiffRhythm 2 / SongBloom を**人手ブラインド**で商用モデルと比較したリーダーボードは見つからなかった(AA は未掲載、CMU Arena は 2025-08 の ACE-Step 旧版のみ)。
- 日本語歌唱に限定した定量ベンチマーク(PER/CER)は商用・OSS を問わず未発見。
- Udio v2 以降の人手評価(AA にも Udio の現行モデルは見当たらない)。

---

## 3. API 単価と商用利用条件(プラン別)/学習データ訴訟の2026年状況

### Takeaway
公式 API があるのは ElevenLabs($0.15/分、44.1 kHz)、Google Lyria 3.5($0.08/曲)、Mureka(第三者記載で $0.045–0.15/曲)、MiniMax($0.15/曲だが **2026-08-20 以降新規受付停止**)。Suno と Udio に公式 API は無い。商用利用は各社とも「有料プラン」が条件で、Suno はさらに「月次ダウンロード枠内の正規ダウンロード」が条件(2026-09-03 規約)、Udio は出力の持ち出し自体が不可。訴訟は 2025-10〜11 の UMG×Udio・WMG×Suno 和解で「訴訟→ライセンス」へ転換したが、**UMG/Sony 対 Suno は継続し 2026-09-18 に v6 を狙った第2訴訟(60,202曲、理論上最大 $90億超)**が提起され、GEMA 対 Suno は 2026-07-31 にミュンヘン地裁で Suno 敗訴。

### Cited Findings

#### 価格・商用条件
- **Suno**: Free $0(50クレジット/日、DL不可、商用不可)、Pro $8/月(2,500クレジット、20DL/月、商用可、WAV)、Premier $24/月(10,000クレジット、60DL/月、Studio、30分アップロード) — [Suno pricing(2026-10-08取得)](https://suno.com/pricing)。規約(2026-09-03): 「A user may commercially exploit qualifying Output only if the Output satisfies Suno's Conditions of Access and Use and the user has obtained a permitted download in accordance with the allocation for the applicable service tier」。追加DLは購入可(価格未公表) — [Jack Righteous](https://jackrighteous.com/en-us/blogs/guides-using-suno-ai-music-creation/suno-premier-60-song-download-limit-september-3-2026)。公式APIなし、第三者経由 ~$0.055/曲 — [APIFrame 2026-09-11](https://apiframe.ai/blog/ai-music-api-pricing-2026)
- **Udio**: Standard $10 / Pro $30、DL 停止中のため商用持ち出し不可 — [Undetectr](https://undetectr.com/blog/udio-review-2026); UMG 契約の報道値「per-generation royalty of $0.002 to $0.005, higher for commercial distribution」 — [Chartlex tracker](https://www.chartlex.com/blog/business/music-industry-ai-lawsuits-tracker-2026)
- **ElevenLabs**: API **$0.15/分**(全ティア同一)、含有分: Free 3分、Starter $6→40分、Creator $22→147分、Pro $99→660分、Scale $299→1,993分、Business $990→6,600分、「Commercial use licensing on Starter+ plans」、「44.1kHz, 128-192kbps」、「5 minute duration limit」、Finetune $1.50/回 — [ElevenLabs API pricing](https://elevenlabs.io/pricing/api)。Web の Music ページは「Commercial rights vary by subscription tier」 — [elevenlabs.io/music](https://elevenlabs.io/music)。Music Terms(2026-05-26 更新)は銃器・たばこ・処方薬・アダルト・宗教団体・政治活動での利用、アーティスト名/曲名/歌詞の入力、実在歌手の声の模倣を禁止、「Output you generate using Music may not be unique」 — [ElevenLabs Music Terms](https://elevenlabs.io/music-terms)。v2 時に API 価格を50%引き下げ — [createwith](https://www.createwith.com/tool/elevenlabs/updates/elevenlabs-launches-music-v2-with-better-vocals-and-50-price-cut)
- **MiniMax**: 公式 API $0.15/曲(最大5分)、新規ユーザーは 2026-08-20 以降利用不可 — [MiniMax platform docs](https://platform.minimax.io/docs/guides/music-generation); [NYU Shanghai RITS](https://rits.shanghai.nyu.edu/ai/minimax-opens-music-3-0-weights-no-territorial-carve-out-this-time/); 第三者ホスト fal.ai $0.15/生成 — [fal.ai](https://fal.ai/models/fal-ai/minimax-music/v2.5)。オープンウェイトは Community License(年商 $2,000万超は要許諾、UI 表示義務) — [HF LICENSE](https://huggingface.co/MiniMaxAI/MiniMax-Music3/raw/main/LICENSE)
- **Mureka**: Pro $10/月(年払 $8)で「unlimited MP3 downloads, full commercial rights」、Premier $30/月(年払 $24)で WAV・12ステム・ボイスクローン。「Full commercial rights for all songs, new and past creations, on both paid plans」 — [Undetectr 2026-09-25](https://undetectr.com/blog/mureka-ai-review); API 単価 V7.6 $0.03、O2/V8/V9 $0.045、V9.5 $0.15(ベータ $0.045 は 2026-08-28 まで) — 同上(検索要約経由)、~$0.07/曲 — [APIFrame](https://apiframe.ai/blog/ai-music-api-pricing-2026); 学習データは非開示 — [invideo](https://invideo.io/blog/mureka-ai-music-generator/)
- **Google**: Gemini API Lyria 3.5 $0.08/曲、Lyria 3 Clip $0.04、無料枠なし — [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing); 利用条件は「Terms of Service」「Gen AI prohibited use policies」、全出力に SynthID — [Google blog: Lyria 3 Pro](https://blog.google/innovation-and-ai/technology/ai/lyria-3-pro/); Flow Music の商用権は公式ヘルプで未確認(日本語媒体) — [AI Revolution](https://ai-revolution.co.jp/media/google-lyria-3-5/); ProducerAI は Free 含め「commercial rights」と記載(二次) — [fast.io](https://fast.io/resources/producer-ai-review-2026/)
- **Stability AI**: Stable Audio 3.0 は「Users own the audio files they generate and can use them commercially」、年商 $100万超は企業ライセンス — [The Decoder 2026-05-20](https://the-decoder.com/stability-ai-launches-stable-audio-3-0-with-up-to-six-minute-tracks-and-open-weights/)
- 第三者 API 業者の総括: 「every provider quotes cost differently」、Suno/Udio は「lack official APIs; access runs through third-party aggregators」、ElevenLabs Music は ~$0.11–1.09/曲(長さ依存) — [APIFrame 2026-09-11](https://apiframe.ai/blog/ai-music-api-pricing-2026)

#### 訴訟・ライセンス(2026年)
- WMG×Suno 和解 2025-11-25(2026-01-28 訴え却下登録、Suno が Songkick 取得)、UMG×Udio 和解 2025-10-29、WMG×Udio 2025-11、Merlin×Udio 2026-01(報道)、Kobalt×Udio 2026-04(報道) — [Chartlex tracker(2026-08-20更新)](https://www.chartlex.com/blog/business/music-industry-ai-lawsuits-tracker-2026)
- Sony v. Suno(D. Mass.)は UMG と Sony が「still active plaintiffs」、dispositive motions 2027-04-09 期限。Sony v. Udio(SDNY)は 2026-07-20 に **30,117曲を追加する第2訴訟**。独立アーティストの集団訴訟(Justice v. Suno/Udio、Kim v. Udio 2026-01、Woulard v. Udio)も係属 — 同上
- **GEMA v. Suno(ミュンヘン地裁 I、2026-07-31)**: GEMA 勝訴、6作品の学習・出力での使用を禁止、「immediately enforceable」、損害賠償責任あり — 同上; [Wikipedia](https://en.wikipedia.org/wiki/Suno_(platform))
- **UMG・Sony v. Suno 第2訴訟(2026-09-18、ボストン連邦地裁)**: 60,202 録音、v6 は旧モデルとのユーザー選好データで「knowledge distillation」されたと主張、法定損害は最大 $150,000/曲(理論上 $90億超)+ YouTube の DL 防止回避 $2,500/件(約 $1.5億)。Suno 側は「v6 was trained entirely from scratch, from the ground up」、Universal/Sony のデータは含まないと反論。2024年の原訴訟は560曲、2026-08 に Saylor 判事が 61,026曲の追加を却下したため別訴に — [MBW 2026-09](https://www.musicbusinessworldwide.com/universal-and-sony-sue-suno-for-a-second-time-claiming-platforms-v6-models-are-the-fruit-of-the-same-poisoned-tree/); [Digital Music News 2026-09-18](https://www.digitalmusicnews.com/2026/09/18/universal-music-suno-lawsuit-second/)
- Suno のレーベル契約: WMG(2025-11)、BMG(2026-08-12)、Believe(2026-09-08) — [MBW 2026-09](https://www.musicbusinessworldwide.com/universal-and-sony-sue-suno-for-a-second-time-claiming-platforms-v6-models-are-the-fruit-of-the-same-poisoned-tree/)
- 2026年のハッキングで Suno の学習データに YouTube Music(約114,000時間・152,000時間のデータセット)、Genius、Deezer 等が含まれていたと報じられた — [Wikipedia: Suno](https://en.wikipedia.org/wiki/Suno_(platform))
- ElevenLabs は Merlin・Kobalt・Believe とライセンス、2026-09-10 に UMG と複数年契約 — [MBW](https://www.musicbusinessworldwide.com/elevenlabs-launched-music-v2-5-shortly-after-announcing-its-umg-licensing-deal/); Stable Audio 3.0 は AudioSparx 806,284 件 + Freesound 472,618 件(CC-0/CC-BY/CC Sampling+)で学習 — [mindstudio](https://www.mindstudio.ai/blog/what-is-stable-audio-3-stability-ai)
- アップロード素材の権利: Suno は Upload Audio 時に「agree to the terms stating that we own the material」の同意が必須 — [Suno Help: Upload Audio](https://help.suno.com/en/articles/2477633); ElevenLabs は「Every uploaded voice and music sample is screened for copyright compliance」 — [ElevenLabs blog: Vocals](https://elevenlabs.io/blog/introducing-vocals-a-consistent-voice-for-your-elevenmusic-songs)

### Inferences
- 1曲あたりの実効コストは、API 系で **$0.08(Lyria 3.5)〜$0.15(MiniMax/Mureka V9.5)〜$0.45–0.75(ElevenLabs、3〜5分)**。Suno は Pro で 20DL/月 → **$0.40〜0.50/ダウンロード曲**(クレジットは余るが持ち出せない)。ローカル生成の限界費用は電力のみだが、12GB GPU での生成時間(十数分/曲)が実質コスト。
- 「商用可」の意味が各社で異なる: Suno は DL 枠+規約条件、ElevenLabs は業種制限付き、Google は商用権の明文が弱い、Udio は不可。**権利面で最も単純なのはローカル(ACE-Step/YuE2 のライセンス次第)**という逆転が起きている(ただし OSS 側のライセンスは別担当の調査範囲)。
- Suno v6 への第2訴訟は「ライセンス済みモデル」でも係争が終わらないことを示し、商用サービス依存のワークフローには 2027年まで法的不確実性が残る。

### Gaps
- Suno の追加ダウンロード購入価格、Mureka の公式 API 価格表、Flow Music/ProducerAI の商用利用規約原文、Udio 新プラットフォームの料金。
- 2026-08-20 以降の最新訴訟状況(Sony v. Udio の 2026-09-18 会議の結果、GEMA 控訴の有無、Justice v. Suno の却下申立て判断)。

---

## 4. 日本語歌詞(発音・アクセント・漢字の読み)を良好に扱えるのはどこか — 日本語ユーザー報告

### Takeaway
日本語ユーザーの報告が最も多く、かつ「J-POP として自然」と評価されるのは一貫して **Suno**(v5 以降)。ただし Suno でも助詞「は/へ/を」の字面読み、漢字の読み誤り、数字の英語読み、促音・長音の崩れは v5.5 でも残り、ユーザーは「漢字熟語=カタカナ、送り仮名付き=ひらがな」等の表記ハックで回避している。v6(2026-09)では「破綻がかなり減った」との報告がある一方、男性ボーカルの「90年代アニソン」寄りの癖、濁音/半濁音・抑揚のズレは指摘が続く。Mureka(10言語に日本語を含む)は「英語訛り・アクセント不自然」、Google Lyria 3/3.5(日本語を公式サポート)は「BGM/SNS 用途なら実用、聴かせる曲には粗が残る」、ProducerAI は「メロディー→メロジー」、MiniMax は「英語・中国語が最強で他言語は発音が不安定」(2.5 公式説明)/Music 3 ローカルは「日本語ボーカルはまだまだ」、ElevenLabs は日本語対応を明記するが日本語歌唱の詳細レビューは乏しい。

### Cited Findings
- **Suno v5(2025-09)への日本の肯定評価**: 「日本語の発音に全く違和感のない楽曲」「本物のような日本語ボーカル」「J-POPやロック、ヒップホップ、演歌など幅広いジャンル」(YouTube 解説者の評) — [ライブドアニュース 2025-09-25](https://news.livedoor.com/article/detail/29645416/)
- **Suno の日本語5大問題(2026年版、v3.5〜v5.5 を対象)**: ①漢字の読み分け(空=そら/くう/から をランダムに誤読) ②助詞「は→ha」「へ→he」「を→wo」 ③数字の英語化(「2026年」→ twenty twenty-six nen) ④英単語・略語の読み ⑤促音・長音・拗音の崩れ。対策は「漢字熟語＝カタカナ／送り仮名付き＝ひらがな」のハイブリッド、「ない」の前にスペース、ルビ括弧を避ける、[Verse][Chorus] タグ — [AI日本語ラボ](https://web-wing.com/ai-labo/suno/guide)
- **Suno v5.5(2026-03-29)**: 「Suno AIは、日本語の文脈を読み取って助詞を発音するのがまだ苦手です」、二字熟語を一字ずつ別読みする誤り、対策として助詞の「カタカナ表記」で「100%思い通りの発音に成功」、ただし「適度に漢字を交えた方が発音がより自然に聞こえる」 — [note: shinnexus](https://note.com/shinnexus/n/n5ac251994f5a)
- **Suno v6(2026-09)**: 「日本語歌詞の破綻の少なさ」、従来の「漢字の読み方がおかしい」「歌詞を飛ばす」「突然違う言葉になる」が「かなり少なかった」 — [茉白トキ 2026-09-13](https://mashirotoki.substack.com/p/suno-v6); 女性ボーカルは「ニュアンスがとても豊か」だが男性ボーカルは「90年代の熱いアニソン」に着地しがち — [tk 2026-09-14](https://tkrock.substack.com/p/suno-v6); v6 は「こもっている」とする否定的報告 — [Moonlit Vox Records 2026-09-10](https://note.com/moonlitvox/n/n8437826c50cf); 2026-08 の業務活用ガイドは「濁音・半濁音のニュアンスが微妙にズレる」「日本語特有の抑揚がフラットになりやすい」「アクセントの位置が意図と異なる」を列挙(検索要約) — [genai-ai.co.jp](https://genai-ai.co.jp/ai-kanri/blog/cc-suno-ai-japanese-music/)
- **Mureka**: 対応10言語に日本語 — [Undetectr](https://undetectr.com/blog/mureka-ai-review); 2026-02-04 のレビュー「発音がやや外国人っぽく（英語訛り気味）なったり、アクセントが不自然になるケースが多いです」「日本語特化の自然さではまだSunoが優勢」、一方「ボーカルのリアルさやミックスではMureka V8がSuno V5/V6を上回る」 — [note: GRAPHITE](https://note.com/rosy_puma1215/n/n7de975cca604); 2024-12〜2025-03 の体験では「日本語の歌をまともに歌えたのはSunoだけで、Murekaは日本語の歌詞を渡しても英語で歌ってしまいました」(旧版) — [note: あまり外に出たくないマン](https://note.com/oniku_daisuki_29/n/ncd9a14011bfe); 中国語歌唱では「Mureka clearly beat Suno」 — [Undetectr](https://undetectr.com/blog/mureka-ai-review)
- **Google Lyria**: Lyria 3 は日本語を公式サポート言語に明記(2026-02-18) — [Google blog](https://blog.google/innovation-and-ai/products/gemini-app/lyria-3/); Lyria 3.5 の日本語ボーカルは「BGM・SNS用途なら実用水準。ただし発音の粗が残り、聴かせる楽曲では追い込みが必要」 — [AI Revolution](https://ai-revolution.co.jp/media/google-lyria-3-5/); 公開レビューには「速い曲、非英語歌唱、リズム、ノイズ、操作性への不満」、「日本語別の品質保証は確認できません」(2026-09-10/19) — [keieiax](https://keieiax.jp/blog/lyria-35-review/); ProducerAI(Lyria 3 Pro)は「『メロディー』が『メロジー』になったり、母音の伸ばし方が不自然」で Suno に劣る(2026-04-03) — [note: soundwitches](https://note.com/soundwitches/n/n59f522227778); 「non-English lyrics are frequently mispronounced or garbled」 — [fast.io](https://fast.io/resources/producer-ai-review-2026/)
- **MiniMax**: Music 2.5 の説明「English and Mandarin Chinese have the strongest support. Other languages work but with less consistent pronunciation」 — [Replicate](https://replicate.com/minimax/music-2.5); Music 3 は日本語ボーカル対応と日本語媒体が報道、X 上では「日本語もミスなくいけてる」の声(検索要約) — [aifriends.jp](https://aifriends.jp/minimax-music3-open-weight-free-music-ai/); [BigGo 2026-08](https://finance.biggo.jp/news/167d747a-e351-4f88-9fac-c96173f30aca); RTX 3060 12GB での J-POP 実測は「日本語ボーカルはまだまだ」「Sunoでいうと4.5より少し下」 — [note: cityedge 2026-08-14](https://note.com/sora_papa/n/n258b032cf7ad)
- **ElevenLabs**: 「Music v2 supports … Japanese」 — [elevenlabs.io/music](https://elevenlabs.io/music); API ガイドは「Use English language for best result」 — [ElevenLabs API: compose](https://elevenlabs.io/docs/api-reference/music/compose); 日本語比較(2025-08-17、v1 世代)は「音のバランスは、SUNOのほうがよい（特にボーカルとボーカル以外のバランス）」「『生っぽさ』…はSUNOのほうが圧倒的にこなれていた」 — [note: Minimal Order](https://note.com/minimalorder/n/n620b61f824f5); 「生成される歌詞と画面上の表示が完全には一致しないケース」「英語ボーカルの方が安定している」(検索要約、日付・一次確認なし) — [MusicSeed](https://www.musicseed.ai/jp/reviews/elevenlab-ai-music-reviews)
- **Udio**: 「日本語運用は可能だが曲調で品質差が出る」、対策は「短尺で複数案を作り、違和感の少ないテイクを採用」(2026-02-20) — [AI Reboot](https://ai-reboot.io/academy/blog/ai-music-generation-2026)
- **Kling** の歌唱は中・英のみ — [Flowith](https://flowith.io/blog/kling-3-faq-lip-sync-audio-4k/); **HappyShrimp** の言語対応は未記載 — [The Star](https://www.thestar.com.my/tech/tech-news/2026/08/18/alibaba-launches-ai-music-generation-model-happyshrimp-in-beta)

### Inferences
- 日本語の「読み」問題(助詞・漢字・数字)は、商用首位の Suno ですら**歌詞前処理(表記正規化)で回避するのが 2026年の実務**。ローカル構成でも、かな化・カタカナ化・スペース挿入などの前処理層を持つことは商用と同等の対策になり、差別化にはならないが必須条件。
- 「発音は合っているがアクセント/抑揚が不自然」は Mureka・Lyria・ProducerAI に共通し、Suno もフラット化が指摘される。日本語ピッチアクセントを明示的に扱う商用サービスは見当たらない(推測: 日本語向けの SVS 的制御は商用でも未解決)。
- 日本語品質の序列(ユーザー報告ベース、2026年): Suno > (Mureka ≈ Lyria 3.5) > ProducerAI/MiniMax Music 3(ローカル) > Udio(DL 不可で評価対象外)/ElevenLabs(報告不足)。定量根拠は無い。

### Gaps
- 日本語歌唱に特化したブラインド比較・PER/CER 計測は商用・OSS とも未発見。
- ElevenLabs Music v2/v2.5 の日本語歌唱に関する詳細な日本語レビュー(取得できた記事は TTS の評価か v1 世代の比較)。
- Udio の 2026年版モデルでの日本語評価、HappyShrimp・Kling の日本語対応。
- Suno v6 の日本語改善を裏付ける定量データ(ユーザーの印象のみ)。
