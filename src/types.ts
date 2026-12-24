export enum MediaType {
    NONE = 'NONE',
    IMAGE = 'IMAGE',
    VIDEO = 'VIDEO'
}

export enum GenerationMode {
    AUTO = 'AUTO',
    VOCAL = 'VOCAL',
    INSTRUMENTAL = 'INSTRUMENTAL'
}

export type GeminiModel =
    | 'gemini-2.5-flash'
    | 'gemini-3-flash-preview'
    | 'gemini-4-hydrogen'
    | 'gemini-3.1-pro-preview';

export type LyricsLanguage = 'Japanese' | 'English';

export type SearchEngine = 'google-grounding' | 'none';

export interface MVScene {
    scene_number: number;
    scene_name: string;
    timestamp: string;
    section: string;
    lyrics_excerpt: string;
    prompt_en: string;
    camera: string;
    effect: string;
    color_palette: string;
    genspark_prompt: string;
    continuity_notes: {
        character: string;
        color_shift: string;
        key_object_carry: string;
    };
    mood: string;
}

export interface MVTimeline {
    scenes: MVScene[];
    evaluation_criteria: {
        must_include: string;
        style_consistency: string;
        color_evolution: string[];
        aspect_ratio: string;
        negative_prompt: string;
        quality_threshold: number;
        max_retries: number;
    };
}

export interface SongSelection {
    title: string;
    style: string;
    instrumental: boolean;
    content: string;
    comment?: string;
    timeline?: string | MVTimeline;
    minimaxAudioUrl?: string;
    isMinimaxGenerating?: boolean;
    minimaxError?: string | null;
}

export interface GroundingSource {
    uri: string;
    title: string;
}

export interface SunoResponse {
    analysis: string;
    titleCandidates: string[];
    styleCandidates: string[];
    bestSelection: SongSelection;
    alternativeSelection: SongSelection;
    sources?: GroundingSource[];
    tokenUsage?: {
        promptTokenCount: number;
        candidatesTokenCount: number;
        totalTokenCount: number;
    };
    // For multi-selection flow
    generatedSelections?: Array<SongSelection & { tokenUsage?: { promptTokenCount: number; candidatesTokenCount: number; totalTokenCount: number } }>;
    generatedTitles?: string[];
}

export interface AppState {
    inputText: string;
    youtubeUrl: string;
    mediaFile: File | null;
    mediaType: MediaType;
    generationMode: GenerationMode;
    isLoading: boolean;
    result: SunoResponse | null;
    error: string | null;
    searchEngine: SearchEngine;
    modelName: GeminiModel;
    enableVideoAnalysis: boolean;
    lyricsLanguage: LyricsLanguage;
}
