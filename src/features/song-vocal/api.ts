import { API_BASE_URL, apiClient, ApiError, errorText } from '../../api/client';
import { aceStepApi } from '../acestep/api/aceStepApi';
import { OverlayPlan } from '../acestep/types';
import { Desk, Moves } from './mixer/moves';
import { Opened } from './mixer/player';
import { Health, Kind, MelodyCounts, Song, StartParams } from './types';

/** 音など、文字でないもの */
const bytes = async (path: string): Promise<ArrayBuffer> => {
    const got = await fetch(`${API_BASE_URL}${path}`);
    if (!got.ok) throw new ApiError(errorText(await got.json().catch(() => ({})), '音を読み込めませんでした'), got.status);
    return got.arrayBuffer();
};

export const songVocalApi = {
    health: () => apiClient.get<Health>('/api/song-vocal/health'),
    songs: async () => (await apiClient.get<{ songs: Song[] }>('/api/song-vocal/songs')).songs.map(song => ({ ...song, versions: song.versions.map(v => ({ ...v, band: v.band ?? '' })) })),      // サーバーを起動し直すまでは、band が無い
    start: (params: StartParams) => apiClient.post<{ task_id: string; song: string }>('/api/song-vocal/start', params),
    /** できた歌を、歌い直さずに混ぜ直す (AI ミックス)。moves = ミキサーで動かした内容、tracks = DAW に並べるための、トラックごとの WAV も書き出す */
    mix: (song: string, { version, chorus, singer }: Kind, moves: Moves, tracks: boolean) =>
        apiClient.post<{ task_id: string; song: string }>('/api/song-vocal/mix', { song, version, chorus, singer, moves, tracks }),
    /** ミキサーを開く。音は、鳴らす所だけを、あとから取り寄せる */
    desk: async (song: string, { version, chorus, singer }: Kind): Promise<Opened> => {
        const which = { song, version: String(version), chorus: String(chorus), singer };
        const desk = await apiClient.get<Desk>(`/api/song-vocal/desk?${new URLSearchParams(which)}`);
        const ask = (what: string, more: Record<string, string> = {}) => bytes(`/api/song-vocal/desk/${what}?${new URLSearchParams({ ...which, stamp: desk.stamp, ...more })}`);
        return { desk, power: new Float32Array(await ask('power')), sounds: { chunk: k => ask('sound', { at: String(k) }), take: (line, take) => ask('take', { line, take }) } };
    },
    /** 楽譜を OpenUtau で開く (open)・直した楽譜で歌うことにする (use)・はじめの楽譜に戻す (first)。歌い直しは、そのあとの start */
    score: (song: string, version: number, action: 'open' | 'use' | 'first') => apiClient.post<{ path: string | null }>('/api/song-vocal/score', { song, version, do: action }),
    cancel: (taskId: string) => apiClient.post(`/task/${taskId}/cancel`, {}),

    /** 伴奏を送り、サーバー側の場所を返す */
    upload: async (file: File) => (await aceStepApi.uploadSource(file)).path,

    /** 同じ高さの短い音の続きを、1 つの長い音にまとめて読む (on)・もとの採譜に戻す */
    hold: (path: string, on: boolean) => apiClient.post<{ on: boolean }>('/api/song-vocal/hold', { instrumental_url: path, on }),

    /** 歌詞を書く前に、1 行に何文字入るか */
    melody: (path: string) => apiClient.post<MelodyCounts>('/api/song-vocal/melody', { instrumental_url: path }),

    /** 歌詞の各セクションを、曲のどこで歌うか。作るときと同じ決め方 (server/lead_placement.py) */
    where: (path: string, lyrics: string) => apiClient.post<OverlayPlan>('/api/song-vocal/where', { instrumental_url: path, lyrics }),
};
