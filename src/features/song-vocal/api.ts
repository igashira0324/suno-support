import { apiClient } from '../../api/client';
import { aceStepApi } from '../acestep/api/aceStepApi';
import { OverlayPlan } from '../acestep/types';
import { Health, MelodyCounts, Song, StartParams } from './types';

export const songVocalApi = {
    health: () => apiClient.get<Health>('/api/song-vocal/health'),
    songs: async () => (await apiClient.get<{ songs: Song[] }>('/api/song-vocal/songs')).songs.map(song => ({ ...song, versions: song.versions.map(v => ({ ...v, band: v.band ?? '' })) })),      // サーバーを起動し直すまでは、band が無い
    start: (params: StartParams) => apiClient.post<{ task_id: string; song: string }>('/api/song-vocal/start', params),
    cancel: (taskId: string) => apiClient.post(`/task/${taskId}/cancel`, {}),

    /** 伴奏を送り、サーバー側の場所を返す */
    upload: async (file: File) => (await aceStepApi.uploadSource(file)).path,

    /** 歌詞を書く前に、1 行に何文字入るか */
    melody: (path: string) => apiClient.post<MelodyCounts>('/api/song-vocal/melody', { instrumental_url: path }),

    /** 歌詞の各セクションを、曲のどこで歌うか。作るときと同じ決め方 (server/lead_placement.py) */
    where: (path: string, lyrics: string) => apiClient.post<OverlayPlan>('/api/song-vocal/where', { instrumental_url: path, lyrics }),
};
