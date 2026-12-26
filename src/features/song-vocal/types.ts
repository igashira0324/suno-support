/** 「インストに歌を付ける」(ACE Music タブ)。サーバー側は server/song_vocal_service.py。 */

export interface Version {
    number: number;
    title: string;
    about: string;
    default: boolean;
}

/** 歌声。key が空なら標準の歌声、ほかは作った声か、VOICEVOX のキャラクター */
export interface Singer {
    key: string;
    name: string;
    credit: string;                  // 公開するときに書く表記
    terms: string;                   // 規約の URL
    ready: boolean;                  // 選べる (キャラクターは、VOICEVOX が入っているとき)
    minutes: number;                 // 標準の歌ができてから、さらにかかる時間
}

export interface Health {
    ready: boolean;
    missing: string[];
    busy: string;                    // GPU のメモリーが空かないので作れないときの、理由と直し方
    versions: Version[];
    singers: Singer[];
    task_id: string | null;          // いま動いている仕事
}

/** 歌詞を書く前の目安 (server/lead_placement.py melody)。parts = 曲の区切り、lines = その中の 1 行ぶんずつ */
export interface MelodyCounts {
    bars: number;                    // 1 行の小節の数
    seconds: number;                 // 1 行の長さ
    bpm: number;
    duration: number;
    notice: string;                  // 伴奏について知らせたいこと (もう歌が入っている、など)
    audio_url: string;
    parts: { start: number; end: number; lines: { start: number; notes: number; most: number }[] }[];   // notes = 主旋律の音の数、most = 乗せられる文字の上限
}

export interface Check {
    key: string;
    title: string;
    ok: boolean;
    said: string;
    where: string[];
    fix: string;
}

export interface SongResult {
    song: string;
    title: string;
    version: number;
    chorus: boolean;
    singer: string;                                                // Singer の key
    ok: boolean;
    checks: Check[];
    made_at: number;
    audio_url: string;
    vocals_url: string;
    wav_url: string | null;
}

export interface Song {
    song: string;
    title: string;
    lyrics: string;
    caption: string;
    instrumental: string;                                          // 伴奏の、サーバー側の場所
    versions: SongResult[];                                        // 新しい順
    unfinished: { version: number; chorus: boolean; singer: string } | null;       // 途中で止まっている版
    task_id: string | null;
}

export interface Step {
    key: string;
    title: string;
    lane: 'gpu' | 'cpu';
    state: 'done' | 'running' | 'todo';
}

export interface SongTask {
    status: 'processing' | 'completed' | 'failed' | 'cancelled';
    progress?: number;
    stage?: string;
    notice?: string;                                               // 伴奏について知らせたいこと (もう歌が入っている、など)
    error?: string;
    title?: string;
    version?: number;
    minutes_left?: number;
    steps?: Step[];
    result?: SongResult;
}

export type StartParams =
    | { instrumental_url: string; lyrics: string; title: string; caption: string; version: number; chorus: boolean; singer: string }
    | { song: string; version: number; chorus: boolean; singer: string };
