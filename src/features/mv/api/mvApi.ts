import { ApiError, apiClient, errorText, toApiUrl } from '../../../api/client';
import { CLAPPreset, CLAPSearchResponse, AudioAnalysis } from '../types';

export const mvApi = {
    separate: (file: File) => {
        const formData = new FormData();
        formData.append('file', file);
        return apiClient.upload<{ task_id: string }>('/acestep/separate', formData);
    },

    separateUrl: (url: string) =>
        apiClient.post<{ task_id: string }>('/acestep/separate-url', { file_url: url }),

    cancelTask: (taskId: string) => apiClient.post(`/task/${taskId}/cancel`, {}),

    analyzeAudio: (filePath: string) =>
        apiClient.post<AudioAnalysis>('/acestep/analyze', { file_path: filePath }),

    clapSearch: (filePath: string, query: string) =>
        apiClient.post<CLAPSearchResponse>('/acestep/clap/search', {
            file_path: filePath,
            query,
            window_sec: 5.0,
            top_k: 5,
        }),

    getClapPresets: () => apiClient.get<{ presets: CLAPPreset[]; available: boolean }>('/acestep/clap/presets'),

    voiceConvert: (params: {
        instrumental_url: string;
        vocals_url: string;
        original_url?: string;
        reference_audio: File;
        diffusion_steps: number;
        pitch_shift: number;
        f0_condition: boolean;
        auto_f0_adjust: boolean;
    }) => {
        const formData = new FormData();
        for (const [name, value] of Object.entries(params)) {
            if (value === undefined) continue;
            formData.append(name, value instanceof File ? value : String(value));
        }
        return apiClient.upload<{ task_id: string }>('/acestep/voice-convert', formData);
    },

    /** 選んだ範囲を MP3 で受け取る。返るのは JSON ではなく音声なので、共通の窓口は使わない。 */
    trimAudio: async (filePath: string, start: number, end: number): Promise<Blob> => {
        const formData = new FormData();
        formData.append('file_path', filePath);
        formData.append('start_time', String(start));
        formData.append('end_time', String(end));

        const response = await fetch(toApiUrl('/files/trim'), { method: 'POST', body: formData });
        if (!response.ok) {
            const body = await response.json().catch(() => null);
            throw new ApiError(errorText(body, `切り出しに失敗しました (${response.status})`), response.status);
        }
        return response.blob();
    },
};
