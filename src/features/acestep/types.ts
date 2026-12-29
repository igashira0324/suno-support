export type AceStepTaskType = 'text2music' | 'cover' | 'repaint' | 'lego' | 'vocal_overlay' | 'complete' | 'lora';

export interface AceStepState {
    prompt: string;
    lyrics: string;
    thinking: boolean;
    inference_steps: number;
    batch_size: number;
    duration: number;
    language: string;
    model: string;
    sample_mode: boolean;
    sample_query: string;
    isGenerating: boolean;
    jobKind: 'overlay' | 'engine' | null;     // 走らせている生成の種類。画面で選んでいるモードとは限らない
    taskId: string | null;
    status: 'idle' | 'starting' | 'processing' | 'completed' | 'failed' | 'cancelled';
    progress: number;                // サーバーが知らせた進み具合 (0〜100)
    stage: string;                   // いま何をしているか (画面に出す文)
    output_files: any[];
    error: string | null;
    notice: string | null;           // 失敗ではないが知らせておくこと (声質変換だけ失敗した、など)
    imageFile: File | null;
    isAnalyzing: boolean;
    theme: string;
    generatedTitle?: string;
    seed: number;
    task_type: AceStepTaskType;
    coverAudioSourceType: 'upload' | 'url';
    coverAudioUrl: string;
    coverAudioFile: File | null;
    audio_cover_strength: number;
    coverLyricsMode: 'custom' | 'extract';
    isExtractingLyrics: boolean;
    isStructuringLyrics: boolean;
    useAdg: boolean;
    referenceAudioSourceType: 'upload' | 'url';
    referenceAudioUrl: string;
    referenceAudioFile: File | null;
    isDownloadingSource: boolean;
    repainting_start: number;
    repainting_end: number;
    autoTrim: boolean;
    fadeDuration: number;
    useRandomSeed: boolean;
    legoTrackName: string;
    // Vocal-overlay mode: preserve original instrumental exactly, layer AI vocals on top
    vocalLevelDb: number;
    masterOverlay: boolean;
    // Vocal-overlay voice conversion (Seed-VC): replace the AI-drafted vocal's timbre
    // with a user-supplied reference voice, keeping the AI-composed melody/pitch intact.
    useVoiceConversionOverlay: boolean;
    voiceConversionReferenceFile: File | null;
    voiceConversionDiffusionSteps: number;
    voiceConversionPitchShift: number;
    // Japanese lyric preprocessing for 歌付与 (server/lyrics_ja.py): particles は/へ/を → わ/え/お and
    // digits in kana; lyricsScriptOverlay chooses what the model sees (kanji as-is / all kana / romaji).
    normalizeLyricsOverlay: boolean;
    lyricsScriptOverlay: 'auto' | 'kana' | 'romaji';
    // サビが歌詞の 2 倍の長さのとき、同じ歌詞を 2 回歌う (区間ごとに作るときだけ)
    repeatChorusOverlay: boolean;
    // 歌付与は種で出来が大きく変わるので、複数テイクを作ってサーバーが採点し、最良のものをミックスする。
    overlayTakes: number;
    // sections: 歌詞のセクションごとに作って良いテイクをつなぐ (時間はかかるが歌詞を多く歌える)。whole: 曲全体を一度に作る。
    overlayMode: 'sections' | 'whole';
    overlayMaxTakes: number;         // sections のとき、1 区間あたり最大で何テイクまで作り直すか
    overlayResult: OverlayResult | null;
    isSelectingOverlayTake: boolean;
    shift: number;
    guidance_scale: number;
    infer_method: 'ode' | 'sde';
    // Musical metadata locks: constrained decoding injects these into the LM plan.
    // null/empty = auto (model decides). Filled manually or via "曲情報を解析".
    bpm: number | null;
    keyScale: string;
    timeSignature: string;
    isAnalyzingProfile: boolean;
    stylePreset: 'none' | 'suno' | 'realistic' | 'vintage';
    startTime?: number;
    processingTime?: number;
    isAceStepReady: boolean;
    healthError: string | null;
    // ACE-Step が読み込んでいるモデル。読み込んでいないモデルを指定しても断られず、別のモデルで生成される。null = 不明。
    loadedModels: string[] | null;
}

// 履歴の 1 件。歌付与 (overlay) と、そのほかの生成 (engine)。
export interface PastRun {
    kind: 'overlay' | 'engine';
    taskId: string;
    created: number;                 // epoch 秒
    title: string;
    detail: string;
    files: { url: string; label: string; format?: string }[];   // overlay は開くときに取りに行くので空
}

// 歌付与の 1 テイク分の採点結果 (server/take_scoring.py)。
export interface OverlayTake {
    take: number;
    seed: number;
    score: number;
    lyric_coverage: number | null;   // 歌詞のうち歌声から認識できた割合 (0〜1)。歌詞が無いと null
    matched_lines: number | null;
    total_lines: number | null;
    bleed_db: number;                // 歌以外の成分の大きさ (歌声比 dB)。大きいほど伴奏を鳴らしている
    sung_fraction: number;           // 歌っている時間の割合 (0〜1)
    heard: string;
    flags: string[];
    vocal_url: string | null;        // null: 音声を残していないテイク (区間ごとに上位だけ保存する)
    selected: boolean;
    // 区間ごとに作ったとき (mode = sections) だけ入る。
    section?: number;                // 1 始まりの区間番号
    reference?: boolean;             // 基準の声を参照して作ったテイク
    anchor?: boolean;                // 基準の声に選ばれたテイク
    voice_similarity?: number | null; // 基準の声との近さ (0〜1)
    with_previous?: boolean;         // 前の区間とつなげて作ったテイク
    guide?: boolean;                 // 下歌 (曲全体を一度に作ったテイク) から切り出したもの
    pruned?: boolean;                // 音声を削除済み
    in_key?: number | null;          // 歌の音高が曲の調に乗っている割合 (ミックスに使うテイクだけ)
}

// 歌付与の 1 区間 (server/overlay_sections.py)。
export interface OverlaySection {
    section: number;
    start: number;
    end: number;
    label: string;
    lyrics: string;
    n_lines: number;
    timed: boolean;
    selected_take: number | null;
    score: number | null;
    matched_lines: number | null;
    total_lines: number | null;
    takes_generated: number;
    in_key?: number | null;
}

/** 歌付与が、歌詞の各セクションを歌う位置 (始める前の下調べ)。 */
export interface OverlayPlan {
    placement: 'map' | 'lyrics';     // 曲の構成から / 構成が読めず歌詞の量から
    bpm: number | null;
    duration: number;
    audio_url: string;
    sections: {
        label: string;
        row: number | null;          // このタグが歌詞の何行目か (0 始まり)
        start: number;
        end: number;
        first_line: string;
        n_lines: number;
        times: number;               // 歌詞を何回歌うか
        timed: boolean;              // 時刻がタグで指定してある
        ignored: boolean;            // 指定した時刻が前後の順番に合わず、使わなかった
        unfit?: { line: string; morae: number; least: number; most: number }[];   // 主旋律の音の数と、文字の数が合わない行
        readings?: { line: string; kana: string }[];   // 漢字のある行を、どう読んで歌うか
        literal?: { line: string; better: string }[];  // かなだけの行で、助詞らしい「は・へ」のあるもの。書いたとおりに歌うので、better のように書いてもらう
    }[];
    tuned?: boolean;                 // 主旋律も見て置いたか (主旋律をなぞって歌うときだけ)
    notice?: string;                 // 伴奏について知らせたいこと (もう歌が入っている、など)
    hold?: { on: boolean; at: number[]; seems?: 'one' | 'many' | '' } | null;       // 同じ高さの短い音の続きを、1 つの長い音にまとめて読んでいるか。at = 聴いて確かめる所 (秒)
    key?: { steps: number; now: number } | null;       // 旋律の音域が広すぎるときに勧めるキー (半音)。now = いまのキーで、声の音域から出る時間の割合
}

export interface OverlayResult {
    taskId: string;
    takes: OverlayTake[];
    selectedTake: number | null;
    mode: 'sections' | 'whole';
    sections: OverlaySection[] | null;
    sectionPlacement: 'map' | 'guide' | 'lyrics' | null;   // 区間の位置を曲の構成・下歌・歌詞の量のどれから決めたか
    matchedLines: number | null;
    totalLines: number | null;
}

export interface VoiceChangeState {
    activeIndex: number | null;
    source: string | null;           // 分離した音源の URL。同じ音源で開き直したときは、分離をやり直さない
    status: 'idle' | 'separating' | 'ready' | 'converting' | 'done' | 'failed';
    taskId: string | null;
    progress: number;
    instrumentalUrl: string | null;
    vocalsUrl: string | null;
    originalUrl: string | null;
    newVocalsFile: File | null;
    mergedUrl: string | null;
    error: string | null;
    processingTime?: number;
    // Tuning Parameters
    diffusionSteps: number;
    pitchShift: number;
    f0Condition: boolean;
    autoF0Adjust: boolean;
    songTitle?: string;
}
