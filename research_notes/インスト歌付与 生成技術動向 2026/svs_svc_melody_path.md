# 「メロディ忠実」経路の技術動向(2026-10時点): 楽譜→歌声SVS / 伴奏条件付きボーカル生成 / メロディ採譜・作曲 / 歌声変換SVC

調査日: 2026-10-08。前提ハード: RTX 3060 12GB / Windows 11、歌詞は日本語。
調査手段: Web検索(セッション上限到達後は直接フェッチのみ)+ arXiv / GitHub / Hugging Face / テクノエッジ(CloseBox)等の一次資料。
注意: 2026-06以降の項目(SoulX-Singer-SVC, ACE-Step 1.5 XL/Retake, YuE2, SheetSage2技術報告, MiniMax-Music3, HeartMuLa MuLaCover, Applio 3.6.x, CLASVS, LeVo 2 等)はすべてライブ取得で確認済み。確認できなかった点は各Gapsに明記。

---

## Q1. 2026年時点で、日本語の歌声を「与えたメロディ・タイミング通り」に生成する最高品質のオープン手法は何か。YuE2 / ACE-Step / Suno の歌声と自然さはどう比較されるか

### Takeaway
2026年のオープンSVSで品質・使いやすさの筆頭は **SoulX-Singer**(Soul AI Lab, 2026-02, Apache 2.0, 42k時間学習, MIDI楽譜モードとF0輪郭モードの二系統、SVCモデルも同梱)だが、**公式対応は中国語・英語・広東語のみで日本語音素を持たない**(日本人ユーザーはARPAbetへの写像で「英語訛りの日本語」として運用し、1曲通しでは不安定と評価)。**日本語ネイティブで楽譜厳守のオープン経路は依然 DiffSinger(openvpi)+OpenUtau が実務の中心**で、2026-08の国内事例では約1時間の自前録音をDGX Sparkで数時間学習して1曲通しで使える品質に到達している。SVSとSuno/YuE2/ACE-Stepを同一条件で比べた公開MOSは見つからず(Gaps参照)。

### Cited Findings

#### SoulX-Singer(Soul AI Lab)— 2026年の最有力ゼロショットSVS
- arXiv 2602.07803 は 2026-02-08 投稿(2026-03-16 改訂)。「symbolic musical scores (MIDI) または melodic representations のいずれかを条件にした制御可能な歌声生成」をうたい、対応言語は Mandarin / English / Cantonese。SoulX-Singer-Eval ベンチマークも公開 — [arXiv abs](https://arxiv.org/abs/2602.07803)
- 公式READMEの時系列: 2026-02-06 推論コード+モデル公開、02-08 MIDI Editor公開、02-09 HF Spaces デモ、02-12 評価セット公開、**2026-03-16 SoulX-Singer-SVC 公開**。ライセンス Apache 2.0。入力は (a) メロディ条件: F0輪郭+歌詞+音色参照音声、(b) 楽譜条件: MIDIノート+歌詞+音色参照音声、(c) SVC: 対象歌唱波形+F0。前処理パイプラインは MSS(Lead Vocal分離)→ASR(Paraformer/Parakeet-tdt-0.6b-v2)→RMVPE(F0)。既知の制約として「自動前処理では歌声と歌詞・ノートの整合が完全でない場合があり、MIDI Editorでの手修正を推奨」 — [GitHub README](https://raw.githubusercontent.com/Soul-AILab/SoulX-Singer/main/README.md)
- 学習データは 42,000時間超(約20k Mandarin, 20k English, 2k Cantonese)。楽譜モードでは「note type / note pitch / text token の埋め込みを各ノートの長さに合わせて length regulator で展開」= **タイミングは入力MIDIの長さに完全従属**。メロディモードは「参照音声から抽出した連続F0輪郭」を主入力とし、参照が歌声である必要があるとは記されていない — [arXiv HTML](https://arxiv.org/html/2602.07803)
- 評価(Table 1, GMO-SVS): Mandarin で SoulX-Singer(Score) WER 0.069 / SIM 0.905 / FFE 0.122 / SingMOS 4.445(Ground Truth 4.624)に対し、TCSinger 0.270 / 0.855 / 0.315 / 3.977、StyleSinger 3.938、YingMusic-Singer(Melody) 4.145、Vevosing(Melody) 4.355。English で SoulX(Score) WER 0.149 / SingMOS 4.303(GT 4.441)、TCSinger 0.410 / 3.662。クロスリンガル(Table 3)では SoulX(Score) WER 0.110 に対し Vevosing は 0.717 に劣化 — [arXiv HTML](https://arxiv.org/html/2602.07803)
- HFリポジトリ: model.pt 2.82GB、model-svc.pt 2.79GB(計5.61GB)。パラメータ数・VRAM要件は未記載。HFカードの言語表記は English / Chinese — [HF tree](https://huggingface.co/Soul-AILab/SoulX-Singer/tree/main); [HF card](https://huggingface.co/Soul-AILab/SoulX-Singer)
- 商用システムや end-to-end 歌モデル(Suno/YuE/ACE-Step)との比較は論文中に無い — [arXiv HTML](https://arxiv.org/html/2602.07803)

#### SoulX-Singer を日本語で使った国内事例(松尾公也 / CloseBox)
- 2026-07-29: 「元々のモデルは広東語、中国語、英語だけ」で日本語音素が無いため、著者は **日本語を英語音素体系(ARPAbet)へ写像**して歌わせ、「英語訛りの日本語」になった。代替案として「英語で歌詞を書けば訛らない」。DGX Spark 上で **10秒の歌唱生成に約2.5秒**、**1分半を超えると発音が怪しくなる**。MIDI+歌詞から内蔵合成 / DiffSinger / SoulX を切り替えて試聴する自作ブラウザアプリ「Vox Score Workbench」を構築 — [テクノエッジ 2026-07-29](https://www.techno-edge.net/article/2026/07/29/5344.html)
- 2026-08-02: SoulX-Singer は「10〜20秒の歌声データ」で結果が出る一方「まだまだ不安定で、1曲まるごとこれだけで聴かせられる段階ではありません」として DiffSinger へ移行 — [テクノエッジ 2026-08-02](https://www.techno-edge.net/article/2026/08/02/5356.html)

#### DiffSinger(openvpi)+ OpenUtau — 日本語ネイティブの楽譜厳守経路
- 国内事例(2026-08): DiffSinger は「およそ1時間分の歌声データで、必要な音素が最低でも20回以上は収録されなければなりません」。2日間で収録し DGX Spark で学習、「数時間経つと」チェックポイントが出始め、自身の声は 64,000 ステップ、妻の声モデル(Tori v2)は 22,000 ステップ(音域11.2半音)。音域拡張のため収録済み音源を +5 / +10 半音にピッチ変換して追加学習。学習素材作りに RVC(自分の声→妻の声)を併用し、RVC は「これからもフル活用するつもり」。アルゴリズム作曲「黄昏バラードジェネレータ」と統合して生成曲→DiffSinger歌唱→動画書き出しまで自動化。商用代替として Suno / ACE Studio / ReSing を列挙 — [テクノエッジ 2026-08-02](https://www.techno-edge.net/article/2026/08/02/5356.html); [GameBusiness 転載 2026-08-04](https://www.gamebusiness.jp/article/2026/08/04/27608.html)
- openvpi/DiffSinger: Apache 2.0。Variance モデル(duration / pitch / energy / breathiness 予測)+ Acoustic モデル、ONNX 書き出しで OpenUtau 連携 — [openvpi/DiffSinger](https://github.com/openvpi/DiffSinger)
- Best Practices: 言語タグは ISO 639、**日本語はローマ字表記を推奨**、複数データセット/多言語を1モデルで学習可、音素の言語間マージ可。ピッチ抽出は RMVPE を推奨。コミュニティ製の汎用 NSF-HiFiGAN ボコーダ(約50MB)があり微調整推奨。AMPでVRAM節約可。**推奨データ量・VRAM・学習時間の明記は無い** — [BestPractices.md](https://raw.githubusercontent.com/openvpi/DiffSinger/main/docs/BestPractices.md)
- OpenUtau の DiffSinger サポート(wiki 最終更新 2025-05-04、DiffSinger v2.3.0 までを参照): 既定はCPUレンダリング、Windows は DirectML、macOS は CoreML で GPU 利用可。既定 speedup 50x。nsf_hifigan ボコーダの導入が必要。表情カーブは PITD / DYN / GENC / VELC / ENE / BREC / TENC / VOIC / PEXP / SHFC 等 — [OpenUtau wiki DiffSinger-support](https://github.com/openutau/OpenUtau/wiki/DiffSinger-support)
- 日本語 DiffSinger 音源は増加中で、例として「波音リツ」「戯白メリー」「水音ラル」「黒昴宿」。日本語のほか英語・韓国語など多言語モデルもあり、OpenUtau が必要 — [pixiv百科事典 DiffSinger](https://dic.pixiv.net/a/DiffSinger)(※直接取得は403のため検索抜粋に基づく)
- SOME(Singing-Oriented MIDI Extractor, openvpi, MIT): 歌声→MIDI(非整数MIDI値、DiffSinger の variance ラベリング向け)。i5-12400 CPU で実時間の9倍、3080Ti で300倍、学習データ3時間でも良好。入力は歌声を想定 — [openvpi/SOME](https://github.com/openvpi/SOME)

#### NNSVS / ENUNU と日本語データセット
- NNSVS: MIT、ICASSP 2023 論文(arXiv 2210.15987, 2022-10-28 投稿)。「Sinsy の再現実装および他のベースラインを有意に上回る」 — [arXiv](https://arxiv.org/abs/2210.15987); リリース: v0.0.1 2022-03-11, v0.0.2 2022-04-29, v0.0.3 2022-10-15, v0.1.0 / v0.1.1(拡散ベース音響モデル対応、Python 3.10/3.11)— [Releases](https://github.com/nnsvs/nnsvs/releases)
- ENUNU v1.0.0 は **2024-12-14** 公開(SimpleEnunu 0.6.0 ベース、HN-uSFGAN 等のボコーダ対応、Enunu Training Kit 2.0.0 以降のモデルに対応)— [ENUNU v1.0.0](https://github.com/oatsu-gh/ENUNU/releases/tag/v1.0.0)。NNSVS/ENUNU 入門ガイドは 2022-10-23 が最終更新 — [nnsvs.carrd.co](https://nnsvs.carrd.co/)
- 東北きりたん歌唱データベース: 50曲、アカペラ+音素ラベル。**非商用研究利用のみ**、©SSS クレジット必須、再配布禁止、**学習モデルの公開には配布元の事前承認が必要**。配布元 SSS合同会社・森勢将雅(明治大学) — [zunko.jp/kiridev](https://zunko.jp/kiridev/login.php)。サーベイ論文の表では Kiritan 3.5時間/1歌手/50曲、PJS 0.5時間/100文 — [Synthetic Singers survey HTML](https://arxiv.org/html/2601.13910)
- GTSinger(NeurIPS 2024 Spotlight): 80.59時間、20歌手、9言語(中・英・**日**・韓・露・西・仏・独・伊)、6技法の音素レベル注釈、musicxml 楽譜、TextGrid 整合、独自ライセンス(同意必須)。データ公開 2024-09、処理済みデータ 2025-02 — [AaronZ345/GTSinger](https://github.com/AaronZ345/GTSinger)

#### その他の学術SVS(2025–2026)と日本語対応
- **TCSinger 2**(ACL 2025 Findings, arXiv 2505.14910): 9言語(**日本語含む**)、学習 258h 歌唱+31h 音声(Opencpop, M4Singer, OpenSinger, PopBuTFy, GTSinger ほか)、105Mパラメータ。BBC Encoder が duration を予測するため音素境界注釈への依存が小さい。MOS-Q 4.13 / MOS-S 4.27 / FFE 0.21(TCSinger 3.94 / 4.01 / 0.26、VISinger 2 3.79 / 3.88 / 0.31) — [arXiv HTML](https://arxiv.org/html/2505.14910v1)。コードは 2025-07 公開(MIT)だが**事前学習済みチェックポイントは配布されず自前学習が必要**(HiFi-GAN, FLAN-T5, VAE, duration predictor が別途必要) — [AaronZ345/TCSinger2](https://github.com/AaronZ345/TCSinger2)
- **TechSinger**(AAAI 2025, arXiv 2502.12572): 対応5言語は 中・英・西・独・仏で**日本語なし**。コード公開(gwx314/TechSinger)。MOS-Q 3.89(DiffSinger 3.59, VISinger2 3.52, StyleSinger 3.69)、FFE 0.245 — [arXiv HTML](https://arxiv.org/html/2502.12572v1)
- **YingMusic-Singer**(GiantNetwork+ASLP, 2025-12-04, arXiv 2512.04779): **Mandarin のみ**(3.7k時間)、CC BY 4.0、0.3B、参照歌唱音声から学習済みエンコーダでメロディを抽出し注釈不要、文レベルのタイムスタンプのみで duration を自動配分。WER 1.28%(Vevo 9.83%, TCSinger 3.47%)、N-CMOS 0.00 vs Vevo −0.75 — [arXiv HTML](https://arxiv.org/html/2512.04779v1)
- **Vevo2**(Amphion, arXiv 2508.16332; HF公開 2025-08-22): SVS は MIDI を**ピアノ波形にレンダリングしてクロマグラムから 6.25Hz のプロソディトークン**を得る方式(記譜不要の代償としてノート単位の厳密タイミングではない)。評価は英・中。SVS 英語で WER 24.77(TCSinger 40.83)だが **Melody-MOS 2.29 vs TCSinger 2.55**(中: 2.44 vs 2.58)とメロディ忠実度は劣る。構成: Prosody tokenizer 38M、Content-Style tokenizer 44M、AR(Qwen2.5-0.5B)、FM 350M、Vocoder 250M。学習 Emilia-101k + SingNet-7k — [arXiv HTML](https://arxiv.org/html/2508.16332); [HF card](https://huggingface.co/RMSnow/Vevo2)。ライセンス表記は HF カードが CC-BY-NC-ND-4.0、論文が CC BY-NC-SA 4.0 で不一致。前世代 Vevo1.5(ICLR 2025)の README は英・中・**日**・韓・仏・独の6言語を明記 — [Amphion vevosing README](https://raw.githubusercontent.com/open-mmlab/Amphion/main/models/svc/vevosing/README.md)
- **CoMelSinger**(TASLP, arXiv 2509.19883, 2025-09-24/2026-04-11): 歌詞+ピッチトークン入力の離散トークン型ゼロショットSVS。コード/重みの言及なし — [arXiv](https://arxiv.org/abs/2509.19883)
- **Speech LM → SVS**(NeurIPS 2025 WS AI for Music, arXiv 2512.14657, 2025-12-16): 1.7B の TTS 言語モデルを ACE-Opencpop 135h(ACE Studio で合成した Mandarin コーパス)で SVS に適応 — [arXiv](https://arxiv.org/abs/2512.14657); ACE-Opencpop / ACE-KiSing は Interspeech 2024、ESPnet-Muskits で公開 — [arXiv](https://arxiv.org/abs/2401.17619)
- **CLASVS**(arXiv 2608.03253, 2026-08-04): 既存歌唱の「タイミング・歌手性・自然さを保ったまま歌詞だけ差し替える」メロディ保存型リリック編集。Mandarin。離散AR の Vevo2 より macro-PER 46.2% 削減。コード言及なし — [arXiv](https://arxiv.org/abs/2608.03253)
- SVS サーベイ「Synthetic Singers」(arXiv 2601.13910, 2026-01-20, IJCNLP-AACL 2025 oral): 直近のゼロショットSOTAとして TCSinger / TCSinger2 / ExpressiveSinger / StyleSinger を挙げ、**システム横断の MOS 表は提供していない**。評価指標として FFE / MCD / MOS / SingMOS / MOS-S / MOS-C を整理。未解決課題はデータ不足、品質と制御性のトレードオフ、音素継続長アライメントの頑健性 — [arXiv HTML](https://arxiv.org/html/2601.13910)
- 「ACE-Singer」という名のオープンSVSモデルは確認できず。ACE Studio は商用製品で、ACE-Opencpop / ACE-KiSing はその合成歌声で作ったデータセット — [arXiv 2401.17619](https://arxiv.org/abs/2401.17619); [Sound On Sound ACE Studio review](https://www.soundonsound.com/reviews/ace-studio)
- Seed-Music(ByteDance): 「score-to-song, 制御生成, 歌詞編集, 低コスト声クローン」をうたうが、検索で得られる ByteDance のオープン公開は Seed-OSS(LLM)のみで、**Seed-Music の重み公開は確認できず** — [MBW](https://musicbusinessworldwide.com/bytedance-has-been-building-an-ai-music-beast-with-a-little-help-from-the-beatles-and-michael-jackson); [theservitor 2026-03-25](https://theservitor.com/bytedance-seed/)

#### 歌モデル側の品質指標(間接比較用)
- YuE2-3B(2026-09-12, CC BY-NC 4.0): WildSongBench 192プロンプトで best-of-8 SongBench 平均 6.9632、Suno v5 は 6.8721 — [HF m-a-p/YuE2-3B](https://huggingface.co/m-a-p/YuE2-3B)。論文(2026-09-27)では単発 6.73、専門家評価で Suno v4.5 より選好、Suno v5 とはほぼ拮抗 — [arXiv 2609.33757](https://arxiv.org/abs/2609.33757)
- LeVo 2(2026-06-30, CC BY 4.0, デュアルトラック出力)は Suno / MiniMax / YuE / ACE-Step / DiffRhythm / SongGen / LeVo v1 と比較 — [arXiv PDF](https://arxiv.org/pdf/2606.30642)
- HeartMuLa(arXiv 2601.10547, 2026-01-15): 「Suno級の商用品質を学術規模のデータとGPUで再現」を主張 — [arXiv](https://arxiv.org/abs/2601.10547)

### Inferences
- **「日本語×楽譜厳守×オープン×12GB」の交点を満たす現実解は DiffSinger(openvpi)+OpenUtau 一択に近い**。ゼロショット系(SoulX-Singer / Vevo2 / YingMusic-Singer)は日本語音素を持たず、TCSinger 2 は日本語対応だが配布チェックポイントが無い。
- SoulX-Singer は「数十秒の参照で音色、MIDIで厳密タイミング」という理想形に最も近いが、日本語は ARPAbet 近似(訛り)+1.5分超での崩れが報告されており、日本語の実運用品質は未達。将来の多言語版や日本語ファインチューン(Apache 2.0 で可能)が出れば最有力候補。
- DiffSinger の品質は自前録音量(目安1時間、各音素20回以上)と学習環境に依存。DGX Spark で数時間なので RTX 3060 12GB では AMP/小バッチで長時間化するが、BestPractices が AMP と分割学習を「資源制約時」の手段として挙げており実行可能と推定(ただし公式VRAM要件は未記載)。
- SVS vs 歌モデルの自然さは、SingMOS 等の自動MOSで SoulX-Singer が GT の 96% 水準(4.445/4.624)に達する一方、歌モデル側は SongBench(音楽性・ミックス込み)で評価されており**指標が異なるため直接比較不能**。国内実務者は「SoulX は1曲通しで不安定」「自前DiffSingerは実用」と定性評価。

### Gaps
- SVS(SoulX-Singer / DiffSinger / TCSinger2)と Suno / YuE2 / ACE-Step の**同一曲・同一条件の公開MOS**は見つからなかった。
- SoulX-Singer のパラメータ数・VRAM 要件は README/HF カードに記載なし(ファイルは 2.8GB)。RTX 3060 12GB での動作可否は未確認(国内事例は DGX Spark)。
- DiffSinger の公式な推奨データ量・VRAM・学習時間は BestPractices に無い(国内事例の「1時間 / 数時間 / DGX Spark」のみ)。
- 日本語 DiffSinger 音源の網羅的な一覧・ライセンスは取得できず(pixiv 百科 403、vocalsynth fandom 402)。
- Vevo2 の対応言語一覧(日本語可否)は論文・README とも明記なし(Vevo1.5 は日本語を含む6言語)。
- NNSVS v0.1.0/v0.1.1 の公開年は取得ページの表記が欠落(v0.0.3 が 2022-10-15 なので 2023 以降と推定)。
- Seed-Music のオープン部分の有無は公式一次情報で確認できず(検索結果に重み公開の形跡なし)。

---

## Q2. 伴奏(インスト)音声を入力して、楽譜なしで時間同期したボーカルトラックを直接生成するオープンモデルは存在するか

### Takeaway
2026-10時点で「インスト音声+歌詞 → 伴奏に同期した新規ボーカルトラック」を公式機能として持つ**実行可能なオープン実装は ACE-Step 1.5 の Lego タスク(base モデル限定、track=vocals、MIT)のみ**。学術系では AutoSing(NeurIPS 2024 WS)、Freestyler(ラップ, 2024)、VersBand(EMNLP 2025)が同課題を扱うが、重み非公開またはボーカル部のコード未公開。YuE2 / HeartMuLa / MiniMax-Music3 / LeVo 2 は伴奏固定の条件付けを持たず、YuE2 のカバー機能は**伴奏を再生成する**ため原曲と時間整合しない(ユーザー観測と一致)。「メロディ音声→歌声」なら Vevo2 の Instrument-to-Singing と SoulX-Singer の F0 モードが存在する。

### Cited Findings

#### ACE-Step 1.5(ACE Studio / StepFun)— 唯一の実用的「Lego: vocals」
- 公開: HF カードは 2026-01-31、GitHub リリース: v0.1.6(2026-04-03)で **XL 系 4B DiT** 追加、v0.1.7(2026-04-24)で DCW、v0.1.8(2026-05-18)で Retake と ghcr.io コンテナ。ライセンス MIT — [HF Ace-Step1.5](https://huggingface.co/ACE-Step/Ace-Step1.5); [GitHub Releases](https://github.com/ace-step/ACE-Step-1.5/releases)
- モデル: DiT 2B(base / sft / turbo)、XL 4B(bf16 約9GB)、LM 0.6B / 1.7B / 4B(Qwen3 ベース)。VRAM 目安: ≤6GB は 2B turbo+LM無効、8–16GB は 2B turbo/sft+0.6B/1.7B LM、**XL は ≥12GB(オフロード+量子化)または ≥20GB**。歌詞は 50+ 言語、ドキュメントに日本語版あり — [README](https://raw.githubusercontent.com/ace-step/ACE-Step-1.5/main/README.md)
- Tutorial: **lego =「既存トラックに基づいて新しいトラックを知的に追加」**、「新トラックは元トラックとリズム・ハーモニーで協調」し、出力は元トラックに時間整合して重畳。complete =「単一トラックにミックストラックを追加」(アカペラ→フル伴奏)。cover = LM が生成した semantic codes で旋律・リズム・コード・編成を保ちつつスタイル変更(audio_cover_strength 0–1)。repaint = 3〜90秒区間の局所再生成。lego / complete / extract は **base モデル限定** — [Tutorial.md](https://raw.githubusercontent.com/ace-step/ACE-Step-1.5/main/docs/en/Tutorial.md)
- INFERENCE.md: lego の入力は src_audio(バッキングトラック)、instruction(例「Generate the guitar track...」)、caption、repainting_start/end。**選択可能トラック: vocals, backing_vocals, drums, bass, guitar, keyboard, percussion, strings, synth, fx, brass, woodwinds**。vocal_language に ja 指定可。cover / repaint / extract では LM が自動スキップ。VRAM 不足時は offload_to_cpu=True(<20GB 推奨)、int8_weight_only 量子化 — [INFERENCE.md](https://raw.githubusercontent.com/ace-step/ACE-Step-1.5/main/docs/en/INFERENCE.md)
- 性能主張: A100 で 2 秒未満、RTX 3090 で 10 秒未満、10秒〜10分の生成 — [README](https://raw.githubusercontent.com/ace-step/ACE-Step-1.5/main/README.md)

#### 学術的「伴奏条件付きボーカル生成」(開放度は低い)
- **AutoSing**(Streich, Lanzendörfer, Grötschla, Wattenhofer; NeurIPS 2024 Workshop Audio Imagination): 「歌詞と伴奏から多様で高品質な歌声を生成」。semantic token ベース TTS に伴奏を追加条件として与え「伴奏のリズムと旋律のニュアンスに歌声を同期」。評価は主観聴取のみ。ML Anthology は「コード公開」と記すがリポジトリURLは取得できず — [ML Anthology](https://mlanthology.org/neuripsw/2024/streich2024neuripsw-generating); [OpenReview(要ブラウザ検証で取得不可)](https://openreview.net/pdf?id=nlMNHCh901)
- **Freestyler**(arXiv 2408.15474, 2024-08-28): 歌詞+伴奏から**ラップ**ボーカルを生成(LMトークン生成→CFM→ボコーダ、3秒プロンプトで音色制御)。RapBank データセット。「伴奏ビートとの強い整合」を主張。コード配布リンクは要約中に確認できず — [arXiv](https://arxiv.org/abs/2408.15474)
- **VersBand**(arXiv 2504.19062, EMNLP 2025): 論文は伴奏→ボーカル生成とメロディ/MIDI 誘導を含むと記述 — [arXiv PDF](https://arxiv.org/pdf/2504.19062)。しかし README では **2025-08 に AccompBand のコードのみ公開、VocalBand は「他のSVSと類似」として非公開、事前学習済み VersBand チェックポイントの配布なし** — [AaronZ345/VersBand README](https://raw.githubusercontent.com/AaronZ345/VersBand/main/README.md)
- **SongEcho**(ICLR 2026, arXiv 2602.19976, 2026-02-23): ACE-Step 上の IA-EiLM(学習パラメータ 49.1M)で、RVMPE 由来の 100Hz ボーカル F0 列+テキストから**新ボーカルと新伴奏を同時生成**。「生成ボーカルは元メロディの時間整合とピッチ輪郭を厳密に保持」。学習は Suno70k(AI生成曲 69,469曲 約3,000h、英語中心)。RPA 0.708(ベースライン 0.621)、MOS 3.819(3.104)。コード・データ公開 — [arXiv HTML](https://arxiv.org/html/2602.19976v1)。**伴奏を固定する用途ではない**(伴奏も再生成)。
- 逆方向(ボーカル→伴奏)は研究が厚い: SingSong(2023)、FastSAG(IJCAI 2024)、AnyAccomp(2025-09, chromagram VQ ボトルネック、SingSong より30倍以上高速)、LaDA-Band(2026-04)、S2Accompanist(2026-05)、MIDI-Informed SAG(2026-02)— [AnyAccomp](https://www.alphaxiv.org/abs/2509.14052); [LaDA-Band](https://arxiv.org/pdf/2604.11052); [S2Accompanist](https://arxiv.org/pdf/2605.17414); [MIDI-Informed SAG](https://arxiv.org/html/2602.22029v1)

#### 「メロディ音声 → 歌声」(楽譜不要だが単旋律音声が必要)
- **Vevo2 Instrument-to-Singing / Humming-to-Singing**: 入力は歌詞+楽器(フルート・ヴァイオリンで評価)またはハミングの旋律音声+歌手参照。旋律はクロマグラムの 6.25Hz プロソディトークンで表現され、ノート厳密ではない — [arXiv HTML](https://arxiv.org/html/2508.16332); [HF card](https://huggingface.co/RMSnow/Vevo2)
- **SoulX-Singer メロディモード**: 「参照音声から抽出した連続F0輪郭+歌詞+音色参照」。F0 抽出は RMVPE — [GitHub README](https://raw.githubusercontent.com/Soul-AILab/SoulX-Singer/main/README.md)

#### 伴奏条件付けを持たない 2026 年の歌モデル(背景)
- **YuE2-3B**(2026-09-12, CC BY-NC 4.0, 4B BF16): 「melody+chords / melody-only / direct のいずれかの計画(ABC)→音声」。カバー手順は ①SheetSage2 で**コード記号なしのメロディABC**を保存 ②歌詞収集 ③cot="melody" で再生成。**原曲の伴奏は保持されず全編成を再生成**。時間整合オプション・参照音声条件付け・MIDI 入力は未記載。対応言語は英語・中国語が確認済みで日本語は記載なし。VRAM は「24GB GPU minimum」と「RTX 4090 でピーク約11.18GiB」が併記 — [HF m-a-p/YuE2-3B](https://huggingface.co/m-a-p/YuE2-3B)
- YuE リポジトリの covers.md: melody-only(cot="melody")は「伴奏により自由度を与えるためスタイル変更に推奨」、full(cot="full")は旋律と和声構造を保持。いずれも伴奏は再生成 — [covers.md](https://raw.githubusercontent.com/multimodal-art-projection/YuE/main/docs/covers.md)
- YuE(v1)の dual-track ICL は「参照曲のボーカルと伴奏の両トラック(約30秒)」で**スタイル転写・声クローン**を行う機能で、与えた伴奏に同期した新ボーカル生成ではない — [YuE arXiv HTML](https://arxiv.org/html/2503.08638v1); [YuE GitHub mirror](https://github.com/Musibe/YuE)
- **HeartMuLa**(heartlib): 2026-01-14 初回公開(3B)、01-23 RL版、**2026-09-16 MuLaCover(カバー/リミックス、参照音声)**。Apache 2.0。入力は歌詞+スタイルタグ(+MuLaCover の参照音声)。**伴奏入力・メロディ制御の記載なし**。既定最大 240,000ms、RTF≈1.0 — [HeartMuLa/heartlib](https://github.com/HeartMuLa/heartlib)。論文 HTML は歌詞の多言語対応に**日本語**を含む(英・中・日・韓・西) — [arXiv HTML v2](https://arxiv.org/html/2601.10547v2)
- **MiniMax-Music3**(2026-08-13): Global LLM 8B(Qwen3-8B 初期化)+Local LLM 0.6B+FM 2.4B+Flow-VAE 123M。VRAM 24GB+(CPUオフロード約22GB、層ストリーミングで8GB)。入力は歌詞(セクションタグ)+構造化説明文のみ。**参照音声・インスト専用・ボーカル専用・カバー/延長/インペイント・旋律/伴奏条件付けの記載なし**。CUDA 必須、非ストリーミングのみ — [HF MiniMaxAI/MiniMax-Music3](https://huggingface.co/MiniMaxAI/MiniMax-Music3); [ComfyUI wiki 2026-08-13](https://comfyui-wiki.com/news/2026-08-13-minimax-music3)。ライセンスは CC BY-NC 4.0 と報道 — [mer.vin](https://mer.vin/news/minimax-music-3-is-open-weight-but-not-open-for-business/)
- **LeVo 2**(arXiv 2606.30642, 2026-06-30, CC BY 4.0): デュアルトラック(ボーカル+伴奏)出力だが既存伴奏や楽譜を条件にはしない — [arXiv PDF](https://arxiv.org/pdf/2606.30642)

### Inferences
- 「インスト固定で歌を乗せる」をオープンで今すぐ回せるのは ACE-Step 1.5 base の **Lego(vocals)** だけで、ユーザーのアプリが採用している経路は 2026-10 時点でも妥当。ただし Lego の文書上の保証は「リズム・ハーモニーの協調」であり、**旋律・歌詞タイミングの明示指定(メロディ条件)は無い** → 旋律は毎回モデル任せになる。
- 旋律まで固定したい場合、オープン実装では「伴奏→(メロディ採譜/作曲)→SVS(SoulX-Singer F0/MIDI, DiffSinger)→オーバーレイ」の二段構えが必要。SongEcho の IA-EiLM(49.1M)は ACE-Step に F0 条件を後付けできることを示しており、原理上は Lego+F0 条件の組合せが将来の解になりうる(現状は伴奏も再生成するため未達)。
- YuE2 のカバー機能は設計上伴奏を再生成するため、原曲伴奏との時間整合はユーザー側では解決できない(cot="full" でも同様)。
- 学術系の伴奏条件付きボーカル生成(AutoSing/Freestyler/VersBand)は実装・重みの非公開により、12GB 環境での再現は現実的でない。

### Gaps
- ACE-Step 1.5 Lego(vocals)で**歌詞テキストが入力に取れるか、生成ボーカルが歌詞を歌うか**は Tutorial / INFERENCE に明記がなく未確認(text2music には lyrics パラメータあり)。
- AutoSing のコード/重み URL、学習言語・データは取得できず(OpenReview はブラウザ検証で遮断)。Freestyler のコード公開有無も未確認。
- HeartMuLa MuLaCover(2026-09-16)の入力仕様(伴奏固定の可否)は README 要約に無く未確認。
- MiniMax-Music3 の対応歌詞言語(日本語)と公式ライセンス表記は HF カードから確認できず。
- YuE2 の VRAM 表記の矛盾(24GB minimum vs 11.18GiB peak)は解消できず。

---

## Q3. ボーカルの無いインストから、どうやって歌メロを得るか(主旋律楽器の採譜 vs AI作曲)。ツール・精度・落とし穴

### Takeaway
SheetSage2 は設計上**メロディを「Vocal(Track 0)」と「Ins(Track 1)」の2ストリームに分け、純インストでは Vocal を空にして旋律を Ins 側へ書く**(技術報告で明記)。Vocal 側へ強制するフラグは無く、**melody_instrumental.mid / ABC の Ins 声部をそのまま歌メロとして採る**のが正攻法。汎用採譜では YourMT3+(多楽器+ボーカル直接採譜, GPL-3.0)、Basic Pitch(軽量, Apache 2.0, 単一楽器向き)、単旋律には PESTO / CREPE / RMVPE(混合音から歌声F0)。AI 作曲側は SongComposer(ACL 2025, 中英)、ROC(歌詞+コード→旋律, 2026-10-01 アーカイブ)、YuE2 の ABC プランなど**日本語歌詞対応のオープン作曲モデルは見当たらず**、LLM で ABC を書く(Libretto 等)か手編集が現実解。

### Cited Findings

#### SheetSage2(m-a-p)の挙動
- 出力: score.abc(編集可能)、transcription.mid、**melody_vocal.mid / melody_instrumental.mid / chords.mid**、events.json / *.lab。「モデルはボーカル旋律と楽器旋律を別々に予測し、ABC では Vocal と Ins の2譜表に統合」。melody_only=True はコード記号と伴奏を省くだけで両旋律は保持。ベンチ: RWC-Pop Melody(Vocal) F1 82.51%、Melody(Full) 75.29%、Rock Corpus Vocal 67.08%、Beat F1 93.01%。CC BY-NC 4.0、57.2M パラメータ、MERT-v2-FullSong ベース、Python 3.10/3.11+FFmpeg 6.1、PyTorch 2.8。更新履歴 2026-09-21/24/26 — [HF README](https://huggingface.co/m-a-p/SheetSage2/raw/main/README.md); [HF card](https://huggingface.co/m-a-p/SheetSage2)
- 技術報告(arXiv 2610.05336): 「2つの旋律ストリーム(vocal=Track 0, instrumental=Track 1)。学習時のソースヒントで区別。**インスト専用音楽ではボーカルストリームは空のまま、旋律は楽器トラックに現れる**」。Melody(Full)=両ストリーム、Melody(Vocal)=ボーカルのみ。SheetSage1 の RWC vocal F1 は 62.71%。制約: 「ノートは16分音符グリッド上にあり、3連符やより細かい分割は近似のみ」、オクターブ混同 11.71%(前版 34.83%)、12平均律・西洋ポップ前提。Prober(フレーム予測+構造化デコーダ)と AR(蒸留、推論時DP不要)の2変種 — [arXiv HTML 2610.05336](https://arxiv.org/html/2610.05336)
- README の API に旋律を Vocal 声部へ振り向けるパラメータは存在しない(melody_only / export_logits / export_scores / export_embeddings / render_audio / render_score / preset のみ) — [HF README](https://huggingface.co/m-a-p/SheetSage2/raw/main/README.md)
- YuE2 カバー手順は SheetSage2 の「コード記号なしメロディABC」を YuE2 に渡す設計で、「bring your own ABC score」(自前の ABC 供給)も可 — [HF m-a-p/YuE2-3B](https://huggingface.co/m-a-p/YuE2-3B)

#### 汎用採譜・ピッチ推定
- **YourMT3+**(MLSP 2024, arXiv 2407.04822): 多楽器・多トラック採譜で「**ボーカル分離前処理なしの直接ボーカル採譜**」能力を明記。10公開データセットで評価。GPL-3.0、HF Space デモあり — [arXiv](https://arxiv.org/abs/2407.04822); [mimbres/YourMT3](https://github.com/mimbres/YourMT3)。Slakh2100 のリーダーボードで YourMT3+(YPTF.MoE+M) note F 0.8456 に対し Basic Pitch 0.43 — [hyper.ai leaderboard](https://hyper.ai/en/sota/tasks/music-transcription/benchmark/music-transcription-on-slakh2100)
- **Basic Pitch**(Spotify, ICASSP 2022, Apache 2.0): ポリフォニック・楽器非依存・ピッチベンド検出。制約: モノラルにダウンミックス、22,050Hz に再サンプル、「ポリフォニック対応だが**一度に1楽器が最も良好**」 — [spotify/basic-pitch](https://github.com/spotify/basic-pitch)
- **PESTO**(ISMIR 2023; v2 arXiv 2508.01488, 2025): **単旋律**ピッチ推定。2分51秒の音声を CPU で約13秒(CREPE は約12分)、CREPE の 1/800 のパラメータで同等精度。LGPL-3.0 — [SonyCSLParis/pesto](https://github.com/SonyCSLParis/pesto)
- **RMVPE**(Interspeech 2023, arXiv 2306.15412): 「ポリフォニック音楽から**分離なしで歌声ピッチを直接抽出**」、全 SNR で頑健。SoulX-Singer・SongEcho・DiffSinger の推奨 F0 抽出器 — [arXiv](https://arxiv.org/abs/2306.15412)
- **SOME**(openvpi, MIT): 歌声→MIDI(非整数MIDI、DiffSinger variance ラベリング向け)、CPU で実時間9倍 — [openvpi/SOME](https://github.com/openvpi/SOME)
- SoulX-Singer は生音声→メタデータ(歌詞・音高・長さ)の採譜パイプラインと**手修正用 Web MIDI Editor** を同梱し、「自動前処理は完全には整合しない」ため手修正を推奨 — [GitHub README](https://raw.githubusercontent.com/Soul-AILab/SoulX-Singer/main/README.md)
- MulTTiPop(arXiv 2607.08756, 2026-07): ポップ音楽のマルチトラック採譜データセット(タイトルのみ確認) — [arXiv PDF](https://arxiv.org/pdf/2607.08756)

#### メロディ作曲(トップライン生成)モデル
- **SongComposer**(ACL 2025, Apache-2.0): 歌詞↔旋律の単語レベル整合タプル形式、lyric-to-melody / melody-to-lyric / 継続 / text-to-song。重みは HF(pretrain / sft)、対応は**中国語・英語**、データセット 2025-05-31 公開。GPT-4 を上回ると主張 — [GitHub](https://github.com/pjlab-songcomposer/songcomposer); [arXiv](https://arxiv.org/abs/2402.17645v2)。伴奏音声を条件にはしない。
- **ROC**(Microsoft Muzic, arXiv 2022): 「歌詞+コード進行→旋律」を検索ベースで生成、「言語非依存」(数行の変更で他言語対応)。**リポジトリは 2026-10-01 にアーカイブ(読み取り専用)**、コード進行の手動指定が必要 — [microsoft/muzic/roc](https://github.com/microsoft/muzic/tree/main/roc)
- 伴奏条件付きの歌詞+旋律生成は Melistas (NLP4MusA 2021) が初期研究 — [ACL Anthology](https://aclanthology.org/2021.nlp4musa-1.3.pdf)
- LLM×記号音楽(2026): Libretto(2026-06)は「onset スロット・声部・小節単位の LLM 向け文法」でエージェントが生成・改訂しコーパス統計で評価 — [HF papers 2606.22708](https://huggingface.co/papers/2606.22708.md); LLM の記号音楽内部表現の分析(LREC 2026)はメロディ/コード/ベース/リズム4トラックMIDIをテキスト指示で生成 — [arXiv 2507.12808](https://arxiv.org/abs/2507.12808v1); Text2midi は LLM エンコーダ+AR デコーダでコード・キー・テンポを反映 — [arXiv 2402.16153](https://www.arxiv-vanity.com/papers/2402.16153)
- YuE2 自体が「旋律とコードを ABC で先に書き、編集してからレンダリング」する編集可能な記号層を持つ — [ComfyUI wiki 2026-09-11](https://comfyui-wiki.com/news/2026-09-11-yue2-3b); [HF m-a-p/YuE2-3B](https://huggingface.co/m-a-p/YuE2-3B)
- MelodyT5(ISMIR 2024)の GitHub(sander-wood/melodyt5)は取得時 404 で**未確認**。

### Inferences
- ユーザー観測「SheetSage2 が純インストで Vocal 声部を全休符にする」は技術報告の仕様どおり。対処は (a) ABC の **V:Ins 声部または melody_instrumental.mid を歌メロとして採用**し、ABC の声部名を Vocal に書き換えて YuE2 / SVS に渡す、(b) Melody(Full) の精度(RWC-Pop F1 75.29%)は Vocal(82.51%)より低く、16分グリッド・オクターブ誤り(11.7%)を前提に手修正工程を置く。
- 主旋律楽器の採譜で歌メロを得る場合の典型的落とし穴: ①楽器旋律は音域・跳躍・音価が声に不向き(SoulX の MIDI Editor や OpenUtau での手直し前提) ②日本語は1モーラ≒1ノートの対応付けが必要で、SongComposer 型の自動整合は中英のみ ③ピッチ推定器(PESTO/CREPE)は単旋律前提なので Demucs 等で主旋律ステムを分離してから適用、RMVPE は「歌声」を学習しており楽器旋律への適用は保証外 ④Basic Pitch は混合音で精度が落ちる(「一度に1楽器」)。
- AI 作曲でトップラインを新規に書く場合、日本語歌詞対応のオープン専用モデルが無いため、LLM に ABC(YuE2 互換)を書かせて SheetSage2 由来のコード進行・拍に合わせる方式が最も現実的。ROC はアーカイブ済みで将来性に乏しい。

### Gaps
- 2025–2026 の「ポリフォニック主旋律抽出(predominant melody)」専用の新モデルは検索上限により未調査(SheetSage2 の Ins ストリームと YourMT3+ が代替)。
- YourMT3+ のチェックポイント・VRAM 要件、MulTTiPop の内容は未確認。
- MelodyT5 の現状(重み・タスク)は取得失敗。
- 楽器旋律→歌メロ変換(音域調整・音価合併)の自動化ツールは見つからなかった。

---

## Q4. SVC: ピッチ/メロディを保ったまま音色だけ変える最良のオープンモデルは何か。アーティファクトは何か。Seed-VC は 2026 年でも実用的な選択か

### Takeaway
Seed-VC(v1 の 44.1kHz・F0条件付き歌声モデル、200M、GPL-3.0)は 2026 年も**12GB 環境で最も手軽な歌声SVC**で、RVCv2 比で F0 相関はほぼ同等(0.9375 vs 0.9404)、話者類似・明瞭度は上回るが「音質はやや劣る」と自己評価。2025-12 の **YingMusic-SVC**(Seed-VC の DiT を基盤に歌声特化・RL 学習、MIT、重み公開、分離器同梱)が Seed-VC を CMOS 4.26 vs 3.98 で上回り、ハモリ混入や分離後のボーカルでも優位。**SoulX-Singer-SVC(2026-03, Apache 2.0)** も登場。Vevo2 は話者類似で Seed-VC を上回るが**メロディ忠実度(Melody-MOS 2.24 vs 2.89)は劣る**。RVC 系は Applio が 2026-09 まで活発に更新(リアルタイム、RMVPE 高音域補正)、RVC v3 は予告のみ。SVCC 2025 は「話者性は GT 同等に達したが歌唱スタイル(ビブラート・グリッサンド)の変換は未解決」と総括。

### Cited Findings

#### Seed-VC(Plachtaa)
- 更新履歴: 2024-09-22 歌声モデルを NVIDIA BigVGAN に更新、2024-10-24/28 Whisper エンコーダの 44kHz 歌声変換モデル(微調整版で音質向上)、2024-10-27 リアルタイム GUI、2024-11-19 論文(arXiv 2411.09943)、2024-11-26 tiny モデル更新+one/few-shot 微調整、「2024-04-16: V2(音声・アクセント変換、話者匿名化強化)」(README 表記ママ、年は 2025 の誤記の可能性)、2025-03-03 Apple Silicon 対応 — [README raw](https://raw.githubusercontent.com/Plachtaa/seed-vc/main/README.md); [README blob](https://github.com/Plachtaa/seed-vc/blob/main/README.md)
- モデル表: seed-uvit-tat-xlsr-tiny(22.05kHz, 25M, リアルタイム)、seed-uvit-whisper-small-wavenet(22.05kHz, 98M, オフライン)、**seed-uvit-whisper-base(44.1kHz, 200M, 歌声変換, F0条件付き)**、V2 hubert-bsqvae-small(22.05kHz, 67M+90M, 音声/アクセント)。歌声の推奨設定: 拡散ステップ 30〜50、f0-condition=True、auto-f0-adjust は通常 False、半音ピッチシフトは F0 モデルのみ有効。V2 に歌声変換の記載なし。GPL-3.0 — [README raw](https://raw.githubusercontent.com/Plachtaa/seed-vc/main/README.md); [GitHub](https://github.com/Plachtaa/seed-vc)
- リアルタイム: RTX 3060 Laptop で総遅延 430ms(アルゴリズム約300ms+デバイス約100ms)、チャンク推論 150ms、10 拡散ステップ推奨。微調整は 1 発話(1〜30秒)から、最小100ステップ、T4 で2分。TODO: ストリーミング推論、ノイズ耐性、Whisper の置換 — [README raw](https://raw.githubusercontent.com/Plachtaa/seed-vc/main/README.md); [README blob](https://github.com/Plachtaa/seed-vc/blob/main/README.md)
- EVAL(M4Singer、4話者、男女間は±12半音): RVCv2 F0CORR 0.9404 / F0RMSE 30.43 / SECS 0.7264 / CER 28.46 に対し Seed-VC 0.9375 / 33.35 / **0.7405** / **19.70**。「話者類似と明瞭度で優位だが音質はやや劣る」。音声VCでは SECS 0.8676(OpenVoice 0.7547, CosyVoice 0.8440)、話者特化の so-vits-svc 4.0 モデル(Tokai Teio 等)も上回る — [EVAL.md](https://github.com/Plachtaa/seed-vc/blob/main/EVAL.md)
- 国内レビュー(テクノエッジ 2024-10-17, 松尾公也): 1〜30秒の参照でゼロショット、息継ぎや母音の揺れなど表現を保持し、「RVC がロボット的になる場面で Seed-VC が上回る」。一方「息遣いと高域が強調されるため EQ 補正が必要」、参照は先頭25秒まで、原曲キーにするには pitch shift を「2」にする必要があった(バグの可能性)。Suno 生成歌声・ChatGPT 音声への適用で良好 — [テクノエッジ](https://www.techno-edge.net/article/2024/10/17/3768.html)

#### Seed-VC を超える 2025–2026 の歌声SVC
- **YingMusic-SVC**(GiantNetwork+清華+UCL, arXiv 2512.04793, 2025-12-04): Seed-VC の DiT(17 blocks, 768 dim)を基盤に、歌声学習済み「RVC Timbre Shifter」でコンテンツ抽出、F0-aware Timbre Adaptor、エネルギー均衡 Flow Matching 損失、Flow-GRPO 強化学習。BigVGAN v2、44.1kHz。学習約1,730h(Emilia 英中各1,000h、公開歌声約230h、社内マルチトラック500h)。自前 Band RoFormer 分離器で伴奏付き入力に対応。結果: クリーンボーカルで CMOS **4.26 vs Seed-VC 3.98**、CER 9.26 vs 10.89、LogF0PCC 98.12 vs 98.29、SPK-SIM 0.800 vs 0.801;ハモリ混入で CMOS 3.31 vs 2.93、LogF0PCC 86.47 vs 84.02;分離後ボーカルで CMOS 3.91 vs 3.46。FreeSVC は大きく劣後 — [arXiv HTML](https://arxiv.org/html/2512.04793v1)。GitHub は MIT、2025-11-25 にモデル公開、11-26 に分離器 CLI・Gradio、重み「YingMusic-SVC-full」と BR 分離器を HF で配布。VRAM・言語は未記載 — [GitHub README](https://raw.githubusercontent.com/GiantAILab/YingMusic-SVC/main/README.md)
- **SoulX-Singer-SVC**(2026-03-16, Apache 2.0, model-svc.pt 2.79GB): 入力は対象歌唱波形+F0、採譜不要 — [GitHub README](https://raw.githubusercontent.com/Soul-AILab/SoulX-Singer/main/README.md); [HF tree](https://huggingface.co/Soul-AILab/SoulX-Singer/tree/main)
- **Vevo2 SVC**: SIM 0.601(英)/0.623(中)で SeedVC 0.508/0.550 を上回るが、**Melody-MOS 2.24/2.38 で SeedVC 2.89/2.93 に劣る**。FM のみの Vevo2-FM は Melody-MOS 2.91/2.90 と旋律保持が良い(WER は 29.82/22.54 と悪化) — [arXiv HTML](https://arxiv.org/html/2508.16332)
- **R2-SVC**(arXiv 2510.20677, 2025-10-23): F0 摂動・分離アーティファクト(残響・エコー)の模擬、DNSMOS 選別した分離ボーカルによる話者表現強化、NSF 統合。**コード・重みの公開は確認できず** — [arXiv](https://arxiv.org/abs/2510.20677)
- **伴奏付き音声に分離なしで SVC**(ICASSP 2025, arXiv 2502.04722, 2025-02-07): 自己教師あり表現ベースの旋律特徴で、分離アーティファクトを避けつつ旋律精度を大幅改善と主張。コード有無は不明 — [arXiv](https://arxiv.org/abs/2502.04722)
- **SVCC 2025 総括**(arXiv 2509.15629, 2025-09-19 / 改訂 2026-05-28; Violeta, Zhang, Shi, Yasuda, Huang, Wu, Toda): 33 システム、課題は「歌手同一性の変換」と「歌唱スタイルの変換」の2タスク。「上位システムの歌手同一性スコアは GT と同等」だが「歌唱スタイル(ビブラート・グリッサンド等の動的要素)のモデル化は依然課題」。客観指標は主観評価の代替にはまだならない — [arXiv](https://arxiv.org/abs/2509.15629)

#### RVC 系(Applio)と so-vits-svc 後継
- **Applio**(MIT): 3.6.5(**2026-09-19**)で新 CLI、バッチ変換トースト通知、**RMVPE の高音域(約1040Hz超)オクターブ誤り補正(opt-in)**;3.6.4(2026-07-27)TensorBoard タブ・位相ボコーダでクロスフェード改善;3.6.3(2026-06-28)CUDA Docker・ASIO;3.5.0 でリアルタイムモードと Swift f0 抽出器 — [Applio Releases](https://github.com/IAHispano/Applio/releases)。ドキュメント: ローカル学習は「Nvidia RTX 20 系以降」推奨、推論は「大半の現代的PCで可」 — [docs.applio.org](https://docs.applio.org/)。GitHub トピックに RMVPE / Swift / FCPE、プリトレ Applio V2 / TITAN / Ov2Super、埋め込み ContentVec / SPIN — [IAHispano/Applio](https://github.com/IAHispano/Applio)
- **RVC v3**: RVC-Project のリリースノートに「より大きなパラメータ・データで高品質、推論速度不変、少データで学習可能な RVCv3 プリトレを予定」との告知があるのみで、公開は確認できず — [newreleases.io (RVC updated0814v2)](https://newreleases.io/project/github/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/release/updated0814v2)
- **DDSP-SVC** 6.3(MIT): Rectified-flow 版、「so-vits-svc よりハードウェア要件が大幅に低く、学習速度は RVC に近い」、リアルタイム GUI あり、既定設定は RTX 4060・44.1kHz(日付の記載なし) — [yxlllc/DDSP-SVC](https://github.com/yxlllc/DDSP-SVC)
- so-vits-svc 4.0 は Seed-VC の EVAL で話者特化学習済みでもゼロショット Seed-VC に劣る — [EVAL.md](https://github.com/Plachtaa/seed-vc/blob/main/EVAL.md)
- RVC ベースのリアルタイム変換(VCClient)は本ワークスペースの既存資産(`RVC/dist/main/`)として別途存在(ワークスペース CLAUDE.md 記載、調査対象外)。

#### 関連: 歌声の後処理
- 東京大学猿渡研「Sidon」による AI 歌声超解像(100年前の歌も高精細化)が 2026-10-02 に国内紹介 — [テクノエッジ一覧](https://www.techno-edge.net/special/784/recent/RVC)(記事 /article/2026/10/02/5546.html)

### Inferences
- **実用順位(12GB・日本語・オフライン)**: ①YingMusic-SVC(Seed-VC 互換アーキで品質上積み、分離器同梱、MIT。ただし VRAM・日本語は未検証) ②Seed-VC v1 44k(枯れていて RTX 3060 で実績、GPL-3.0) ③SoulX-Singer-SVC(新しいが要件不明) ④Applio/RVC(学習が必要だが音質とリアルタイム性、2026 年も活発)。Vevo2 は「音色は似るが旋律が崩れやすい」ため**メロディ忠実が目的なら不向き**(FM のみ経路なら可)。
- Seed-VC/RVC はコンテンツ特徴(Whisper/HuBERT/ContentVec)ベースで言語非依存のため日本語で問題なく動く(国内レビューで実証)。YingMusic-SVC は英中データで学習しており日本語は追試が必要。
- 典型アーティファクト: Seed-VC は息・高域強調(EQ 要)、音質がやや劣る、ピッチシフト既定値の挙動不審;RVC はロボット的破綻と RMVPE の高音域オクターブ誤り(Applio 3.6.5 が補正を追加);全般にハモリ混入・分離残渣で CER/F0 相関が悪化(YingMusic-SVC の Mix Vocal 条件で LogF0PCC 86 台)。
- 「Seed-VC は 2026 年でも実用的か」→ **Yes(手軽さ・実績・12GB 適合)だが最良ではない**。品質を取るなら YingMusic-SVC を第一候補に試験し、同一パイプライン(f0 条件・分離→変換→重畳)で差し替え可能。

### Gaps
- YingMusic-SVC / SoulX-Singer-SVC の VRAM 要件・RTX 3060 での実測・日本語歌唱での品質は未確認。
- Seed-VC V2 の正確な公開年(README の 2024-04-16 表記)は未確定。
- R2-SVC、ICASSP 2025 の分離不要 SVC のコード公開有無は未確認。
- Applio の VRAM 最小値・推奨学習データ長は公式ドキュメントに記載がなかった。
- SVCC 2025 のベースライン(Seed-VC / RVC が含まれるか)と上位システムの具体数値は取得できず。
