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
    taskId: string | null;
    status: 'idle' | 'starting' | 'queued' | 'running' | 'completed' | 'failed' | 'processing';
    progress: number;
    output_files: any[];
    error: string | null;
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
    vocalGain: number;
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

export interface OverlayResult {
    taskId: string;
    takes: OverlayTake[];
    selectedTake: number | null;
    mode: 'sections' | 'whole';
    sections: OverlaySection[] | null;
    sectionPlacement: 'guide' | 'lyrics' | null;   // 区間の位置を下歌から決めたか、歌詞の量から割り振ったか
    matchedLines: number | null;
    totalLines: number | null;
}

export interface VoiceChangeState {
    activeIndex: number | null;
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
