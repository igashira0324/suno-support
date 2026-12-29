/** 「インストに歌を付ける」(ACE Music タブ)。サーバー側は server/song_vocal_service.py。 */
import { Moves } from './mixer/moves';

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
    openutau?: boolean;              // OpenUtau (楽譜を直すソフト) が入っている
    task_id: string | null;          // いま動いている仕事
}

/** 同じ高さの短い音の続きを、1 つの長い音にまとめて読んでいるか。at = 聴いて確かめる所 (秒)、seems = 測った見込み (one = のばした音、many = 打ち直した音) */
export interface Hold {
    on: boolean;
    at: number[];
    seems?: 'one' | 'many' | '';
}

/** 歌詞を書く前の目安 (server/lead_placement.py melody)。parts = 曲の区切り、lines = その中の 1 行ぶんずつ */
export interface MelodyCounts {
    bars: number;                    // 1 行の小節の数
    seconds: number;                 // 1 行の長さ
    bpm: number;
    duration: number;
    notice: string;                  // 伴奏について知らせたいこと (もう歌が入っている、など)
    hold?: Hold | null;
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

/** できた歌を混ぜ直したもの (server/song_mix_service.py)。標準の仕上げで、もとの仕上げの隣に並べる */
export interface MixResult {
    audio_url: string;
    vocals_url: string;
    wav_url: string | null;
    made_at: number;
    old: boolean;                    // 混ぜ直したあとで、歌を作り直した
    ok: boolean;
    checks: Check[];
    moves: Moves;                    // ミキサーで動かした内容。空なら、自動のまま
    desk: boolean;                   // ミキサーを開ける (前に作った AI ミックスには、まだ音が置いてない)
    says: { what: string; did: string; why: string }[];                                                     // 曲全体でしたこと
    lines: { at: number; end: number; clock: string; label: string; text: string; did: string; why: string }[];      // 1 行ずつ直した所
    tracks: string | null;           // DAW 用に、トラックごとに書き出したフォルダ
}

/** OpenUtau で開いた楽譜の様子 (server/song_score_service.py) */
export interface ScoreState {
    path: string;
    changed: number;                 // はじめの楽譜から直した音の数
    edits: { at: number; clock: string; kana: string; did: string }[];      // どの音を、どう直したか
    used: boolean;                   // いまの楽譜を使うと決めてある
    sung: boolean;                   // いまの歌が、その楽譜で歌ったもの
    problem: string;                 // このままでは歌えないわけ。無ければ空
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
    mix?: MixResult | null;                                        // AI ミックス。まだなら null
    score?: ScoreState | null;                                     // OpenUtau で開いたことがなければ null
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
    anew?: string;                                                 // 作り直しをすすめるわけ (拍の読み違いが見つかった、前の作り方の曲)。要らなければ空
}

export interface Step {
    key: string;
    title: string;
    lane: 'gpu' | 'cpu';
    state: 'done' | 'running' | 'todo';
}

export interface SongTask extends Partial<Kind> {
    status: 'processing' | 'completed' | 'failed' | 'cancelled';
    song?: string;
    mixing?: boolean;                                              // できた歌の混ぜ直し (AI ミックス)
    progress?: number;
    stage?: string;
    notice?: string;                                               // 伴奏について知らせたいこと (もう歌が入っている、など)
    error?: string;
    missed?: string;                                               // 曲はできたが、AI ミックスだけができなかった
    title?: string;
    minutes_left?: number;
    steps?: Step[];
}

export type StartParams =
    | ({ instrumental_url: string; lyrics: string; title: string; caption: string; key: number } & Kind)
    | ({ song: string } & Kind);
