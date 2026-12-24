export interface SeparationResult {
    vocals_url: string;
    instrumental_url: string;
    vocals_path: string;
    instrumental_path: string;
    original_path?: string;
    vocals_wav_url?: string;
    instrumental_wav_url?: string;
}

export interface TaskState {
    id: string | null;
    status: 'idle' | 'uploading' | 'downloading' | 'processing' | 'completed' | 'failed';
    progress: number;
    stage?: string;
    error: string | null;
    result: SeparationResult | null;
    originalName?: string;
}

export interface VoiceChangeState {
    status: 'idle' | 'converting' | 'done' | 'failed';
    taskId: string | null;
    progress: number;
    newVocalsFile: File | null;
    mergedUrl: string | null;
    error: string | null;
    processingTime?: number;
    // Tuning Parameters
    diffusionSteps: number;
    pitchShift: number;
    f0Condition: boolean;
    autoF0Adjust: boolean;
}

export type TrackType = 'original' | 'vocals' | 'instrumental';

// Audio Analysis Types
export interface AudioSegment {
    start: number;
    end: number;
    intensity: number;      // 0-1, 1 = as loud as the loudest section
    label: string;
    part: string;           // sections with the same letter share their chord progression
}

export interface AudioAnalysis {
    success: boolean;
    duration?: number;
    analyzed?: number;      // seconds that were looked at (long recordings: only the beginning)
    bpm?: number;
    key?: string;
    key_changes?: { time: number; key: string }[];
    segments?: AudioSegment[];
    error?: string;
}

// CLAP Search Types
export interface CLAPResult {
    start: number;
    end: number;
    score: number;
    rank: number;
    label: string;
}

export interface CLAPPreset {
    id: string;
    label: string;
    query: string;
}

export interface CLAPSearchResponse {
    success: boolean;
    query?: string;
    results?: CLAPResult[];
    error?: string;
}
