/**
 * Song Studio — インスト → AI ボーカル付与機能の型定義。
 *
 * 精度重視の設計: 既存の ACE-Step "LEGO overlay" を主軸に据える。
 *   1. BPM / キー / 尺を解析して生成モデルにロック (vocal が元トラックに追従)
 *   2. 元インストは byte-exact で保持し、抽出した歌声だけを重ねる
 *   3. 任意で Seed-VC による声質変換 (f0_condition=True でメロディは保持)
 *
 * 生成・解析・声質変換はすべて既存の ACE-Step API を再利用する (新規バックエンド不要)。
 */

/** /acestep/analyze-profile の戻り。生成モデルへ渡す拘束値。 */
export interface MusicProfile {
    /** 元インストの BPM。null = 解析不可 (自動) */
    bpm: number | null;
    /** 元インストのキー (例 "C major")。null = 解析不可 (自動) */
    key_scale: string | null;
    /** 元インストの尺 (秒)。生成長のロックに使う */
    duration: number | null;
}

/** ACE-Step overlay 完了時の result (server/routers/acestep.py run_vocal_overlay_task)。 */
export interface OverlayResult {
    /** 元インスト + 歌声の最終ミックス (mp3) */
    merged_url: string | null;
    /** 同 ロスレス (wav) */
    merged_wav_url: string | null;
    processing_time?: number;
    format?: string;
    bitrate?: string;
    /** Seed-VC 声質変換が実際に適用されたか (参照声を指定しても失敗時 false) */
    voice_conversion_applied?: boolean;
    warnings?: string[];
}

export interface SongStudioState {
    // ── 入力: インスト ──────────────────────────────────────────────
    instrumentalFile: File | null;
    /** ブラウザ試聴用の blob URL */
    instrumentalUrl: string;
    /** /acestep/upload-source の戻り (サーバ側パス) */
    instrumentalPath: string | null;
    /** /acestep/analyze-profile の戻り (= ロック値) */
    profile: MusicProfile | null;
    isAnalyzing: boolean;

    // ── 入力: 参照声 (Seed-VC 声質変換) ────────────────────────────
    referenceFile: File | null;
    referenceUrl: string;
    referencePath: string | null;
    useVoiceConversion: boolean;
    vcDiffusionSteps: number;
    vcPitchShift: number;

    // ── 歌詞 / 歌唱スタイル ────────────────────────────────────────
    /** 声質・歌唱スタイルのキャプション (caption) */
    prompt: string;
    lyrics: string;
    language: string;
    isExtractingLyrics: boolean;

    // ── ミックス / 生成パラメータ ──────────────────────────────────
    /** audio_cover_strength (0.1-0.9)。高いほど元インストに追従する */
    coverStrength: number;
    /** 重ねる歌声の相対音量 */
    vocalGain: number;
    /** matchering によるマスタリング (既定 off: 参照がボーカル無しのため) */
    master: boolean;
    /** 生成ステップ数 (サーバ側で base 用に最低 32 へ引き上げられる) */
    inferenceSteps: number;

    // ── 実行状態 ──────────────────────────────────────────────────
    isProcessing: boolean;
    progress: number;
    stage: string;
    status: string;
    taskId: string | null;
    result: OverlayResult | null;
    error: string | null;
}
