// 歌メロの元にする旋律。auto は「歌が採譜できていれば歌、無ければ楽器の主旋律」。
export type MelodySource = 'auto' | 'instrumental' | 'vocal';

// 歌詞 1 行ぶんの割り当て結果 (どの時刻に何と歌ったか)。
export interface VocalScoreLine {
    line: number;
    start: number;
    end: number;
    text: string;
}

export interface VocalStudioInfo {
    melody_source: 'instrumental' | 'vocal';
    key: string | null;
    octave_shift: number;
    bars_per_line: number;
    bar_seconds: number;
    lines_total: number;
    lines_sung: number;
    notes_in_melody: number;
    notes_sung: number;
    voice: string;
    vocal_gain: number;
    processing_time: number;
}

// GET /svs/health: 生成前に出す導入状況。
export interface VocalStudioHealth {
    voice_ready: boolean;
    voice_name: string;
    voice_missing: string[];
    sheetsage2_ready: boolean;
    kanji_reader: boolean;
}

export interface VocalStudioState {
    instrumentalFile: File | null;
    instrumentalUrl: string;
    lyrics: string;
    melodySource: MelodySource;
    barsPerLine: number | null; // null = 歌詞の長さとテンポから自動
    vocalLevelDb: number;
    isProcessing: boolean;
    progress: number;
    status: string;
    midiUrl: string | null;
    vocalUrl: string | null;
    mixUrl: string | null;
    mixWavUrl: string | null;
    score: VocalScoreLine[];
    info: VocalStudioInfo | null;
    warnings: string[];
    error: string | null;
}
