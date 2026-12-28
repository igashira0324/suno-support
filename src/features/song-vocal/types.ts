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
    default: boolean;                // はじめに選ばれている
}

/** 伴奏。key が空なら元の伴奏のまま、ほかは新しく作る編成 */
export interface Band {
    key: string;
    name: string;
    about: string;
}

/** 1 つの曲の、作り分け */
export interface Kind {
    version: number;
    chorus: boolean;
    singer: string;                  // Singer の key
    band: string;                    // Band の key。後ろに 2〜9 が付くと同じ編成の別の演奏、_own が付くと元の演奏も重ねる (rock2_own)
}

/** Kind の band の中身 (research/vocal_add_v4/band_song.py の split_band と同じ読み方) */
export const readBand = (band: string) => {
    const found = /^([a-z]+)(\d?)(_own)?$/.exec(band);
    return { style: found?.[1] ?? '', turn: Number(found?.[2] || 1), own: !!found?.[3] };
};

export interface Health {
    ready: boolean;
    missing: string[];
    busy: string;                    // GPU のメモリーが空かないので作れないときの、理由と直し方
    versions: Version[];
    singers: Singer[];
    bands: Band[];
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
    // notes = 主旋律の音の数、most = 乗せられる文字の上限、phrases = 旋律の切れ目で分けた数 (行の分かれ目とは限らない)
    parts: { start: number; end: number; lines: { start: number; notes: number; most: number }[]; phrases?: { start: number; notes: number }[] }[];
}

export interface Check {
    key: string;
    title: string;
    ok: boolean;
    said: string;
    where: string[];
    fix: string;
}

export interface SongResult extends Kind {
    song: string;
    title: string;
    band_name: string;                                             // 新しく作った伴奏の名前。元の伴奏なら空
    credit: string;                                                // 公開するときに書く表記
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
    instrumental: string;                                          // 伴奏の、サーバー側の場所 (キーを変えた曲でも、もとのほう)
    key: number;                                                   // 伴奏ごと変えたキー (半音)。0 はもとのまま
    versions: SongResult[];                                        // 新しい順
    unfinished: Kind | null;                                       // 途中で止まっている版
    task_id: string | null;
}

export interface Step {
    key: string;
    title: string;
    lane: 'gpu' | 'cpu';
    state: 'done' | 'running' | 'todo';
}

export interface SongTask extends Partial<Kind> {
    status: 'processing' | 'completed' | 'failed' | 'cancelled';
    progress?: number;
    stage?: string;
    notice?: string;                                               // 伴奏について知らせたいこと (もう歌が入っている、など)
    error?: string;
    title?: string;
    minutes_left?: number;
    steps?: Step[];
    result?: SongResult;
}

export type StartParams =
    | ({ instrumental_url: string; lyrics: string; title: string; caption: string; key: number } & Kind)
    | ({ song: string } & Kind);
