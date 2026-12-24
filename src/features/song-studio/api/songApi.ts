import { aceStepApi } from '../../acestep/api/aceStepApi';
import { MusicProfile } from '../types';

/**
 * Song Studio の API ラッパー。
 *
 * 実体は既存の ACE-Step API をそのまま再利用する (新規バックエンドは追加しない)。
 * フロント側の型を Song Studio 用に固定し、呼び出し箇所を 1 か所に集約するのが目的。
 */
export const songApi = {
    /** インスト / 参照声をアップロードし、サーバ側パスを返す */
    upload: (file: File) => aceStepApi.uploadSource(file),

    /** BPM / キー / 尺を解析する (生成モデルへ渡すロック値) */
    analyze: async (audioPath: string): Promise<MusicProfile> => {
        const res = await aceStepApi.analyzeProfile({ audio_path: audioPath });
        return { bpm: res.bpm, key_scale: res.key_scale, duration: res.duration };
    },

    /** インストから歌詞を抽出する (Whisper) */
    extractLyrics: (audioPath: string, language: string) =>
        aceStepApi.extractLyrics({ audio_path: audioPath, language }),

    /** 歌詞の各セクションを、曲のどこで歌うか (始める前に確かめる) */
    plan: (audioPath: string, lyrics: string) =>
        aceStepApi.planOverlay({ instrumental_url: audioPath, lyrics, repeat_chorus: true }),

    /** 元インストを完全保持したまま AI 歌声を生成してミックスする。進み具合は /task/{id} で追う */
    generateOverlay: (params: Parameters<typeof aceStepApi.generateVocalsOverlay>[0]) =>
        aceStepApi.generateVocalsOverlay(params),

    cancel: (taskId: string) => aceStepApi.cancelTask(taskId),
};
