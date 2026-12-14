import { useState, useRef, useEffect } from 'react';
import { SongStudioState, MusicProfile, OverlayResult } from '../types';
import { toApiUrl } from '../../../api/client';
import { songApi } from '../api/songApi';

const initialSongStudioState: SongStudioState = {
    instrumentalFile: null,
    instrumentalUrl: '',
    instrumentalPath: null,
    profile: null,
    isAnalyzing: false,
    referenceFile: null,
    referenceUrl: '',
    referencePath: null,
    useVoiceConversion: false,
    vcDiffusionSteps: 50,
    vcPitchShift: 0,
    prompt: '',
    lyrics: '',
    language: 'ja',
    isExtractingLyrics: false,
    takes: 4,
    vocalGain: 0.95,
    master: false,
    inferenceSteps: 8,
    isProcessing: false,
    progress: 0,
    stage: '',
    status: '',
    taskId: null,
    result: null,
    error: null,
};

/** サーバが返す英語 stage を UI 表示用の日本語に変換する。 */
const STAGE_LABELS: Record<string, string> = {
    'Analyzing instrumental (BPM/key)': 'インストを解析中 (BPM/キー)...',
    'Generating vocals with ACE-Step': 'AI が歌声を生成中...',
    'Separating vocal stem': '歌声を分離中...',
    'Converting vocal to reference voice': '参照声に声質変換中...',
    'Mixing onto original instrumental': '元インストにミックス中...',
    Finalizing: '仕上げ中...',
};

/** 生成にかかる想定時間 (秒)。区間ごとに作る既定の方式 (下歌 2 本を含む) で、3 分の曲に 44 分、3 分 45 秒の曲に 65 分かかった (RTX 3060, 2026-11-15)。 */
export const estimateGenerateSeconds = (duration: number | null | undefined): number =>
    Math.max(600, Math.round((duration || 240) * 16));

export const useSongStudio = () => {
    const [state, setState] = useState<SongStudioState>(initialSongStudioState);
    const timeoutRef = useRef<any>(null);
    const taskIdRef = useRef<string | null>(null);

    // blob URL を解放 (インスト)
    useEffect(() => {
        const url = state.instrumentalUrl;
        if (url && url.startsWith('blob:')) {
            return () => URL.revokeObjectURL(url);
        }
    }, [state.instrumentalUrl]);

    // blob URL を解放 (参照声)
    useEffect(() => {
        const url = state.referenceUrl;
        if (url && url.startsWith('blob:')) {
            return () => URL.revokeObjectURL(url);
        }
    }, [state.referenceUrl]);

    // unmount 時にポーリングを止める
    useEffect(() => {
        return () => {
            if (timeoutRef.current) {
                clearTimeout(timeoutRef.current);
            }
        };
    }, []);

    const clearPolling = () => {
        if (timeoutRef.current) {
            clearTimeout(timeoutRef.current);
            timeoutRef.current = null;
        }
    };

    const handleInstrumentalSelect = (file: File | undefined) => {
        if (!file) return;
        setState(prev => ({
            ...prev,
            instrumentalFile: file,
            instrumentalUrl: URL.createObjectURL(file),
            // 音源が変わったら解析結果/パス/結果は無効化する
            instrumentalPath: null,
            profile: null,
            result: null,
            error: null,
        }));
    };

    const handleReferenceSelect = (file: File | undefined) => {
        if (!file) return;
        setState(prev => ({
            ...prev,
            referenceFile: file,
            referenceUrl: URL.createObjectURL(file),
            referencePath: null,
            useVoiceConversion: true,
            error: null,
        }));
    };

    /** 未アップロードなら upload-source してサーバ側パスを返す (解析/生成で共用)。 */
    const ensureInstrumentalUploaded = async (): Promise<string | null> => {
        if (state.instrumentalPath) return state.instrumentalPath;
        if (!state.instrumentalFile) return null;
        const up = await songApi.upload(state.instrumentalFile);
        setState(prev => ({ ...prev, instrumentalPath: up.path }));
        return up.path;
    };

    /** ① アップロード + 解析: BPM / キー / 尺のロック値を得る。 */
    const handleAnalyze = async () => {
        if (!state.instrumentalFile) {
            setState(prev => ({ ...prev, error: 'インスト音源をアップロードしてください。' }));
            return;
        }
        setState(prev => ({ ...prev, isAnalyzing: true, error: null, profile: null }));
        try {
            const path = await ensureInstrumentalUploaded();
            if (!path) throw new Error('インスト音源のアップロードに失敗しました。');
            const profile: MusicProfile = await songApi.analyze(path);
            setState(prev => ({ ...prev, profile, isAnalyzing: false }));
        } catch (e: any) {
            setState(prev => ({
                ...prev,
                isAnalyzing: false,
                error: e?.message || '音楽情報の解析に失敗しました。',
            }));
        }
    };

    /** ② Whisper でインストから歌詞を抽出する (任意)。 */
    const handleExtractLyrics = async () => {
        setState(prev => ({ ...prev, isExtractingLyrics: true, error: null }));
        try {
            const path = await ensureInstrumentalUploaded();
            if (!path) throw new Error('インスト音源をアップロードしてください。');
            const res = await songApi.extractLyrics(path, state.language);
            setState(prev => ({
                ...prev,
                lyrics: (res as any)?.lyrics || prev.lyrics,
                isExtractingLyrics: false,
            }));
        } catch (e: any) {
            setState(prev => ({
                ...prev,
                isExtractingLyrics: false,
                error: e?.message || '歌詞の抽出に失敗しました。',
            }));
        }
    };

    const handleCancel = async () => {
        if (taskIdRef.current) {
            try {
                await fetch(toApiUrl(`/task/${taskIdRef.current}/cancel`), { method: 'POST' });
            } catch (e) {
                console.error('Cancel failed:', e);
            }
        }
        clearPolling();
        taskIdRef.current = null;
        setState(prev => ({
            ...prev,
            isProcessing: false,
            status: 'キャンセルされました',
            stage: '',
            progress: 0,
        }));
    };

    /** ③ 生成: 元インストを保持したまま AI 歌声を生成してミックスする。 */
    const handleGenerate = async () => {
        if (!state.instrumentalFile) {
            setState(prev => ({ ...prev, error: 'インスト音源をアップロードしてください。' }));
            return;
        }
        if (!state.lyrics.trim()) {
            setState(prev => ({ ...prev, error: '歌詞を入力してください。' }));
            return;
        }

        clearPolling();
        taskIdRef.current = null;
        setState(prev => ({
            ...prev,
            isProcessing: true,
            error: null,
            progress: 2,
            stage: '準備中...',
            status: '準備中...',
            result: null,
            taskId: null,
        }));

        try {
            // インストをアップロード (未アップロードなら)
            const instPath = await ensureInstrumentalUploaded();
            if (!instPath) throw new Error('インスト音源のアップロードに失敗しました。');

            // 参照声をアップロード (声質変換 ON かつ未アップロードなら)
            let refPath: string | null = state.referencePath;
            if (state.useVoiceConversion && !refPath && state.referenceFile) {
                const up = await songApi.upload(state.referenceFile);
                refPath = up.path;
                setState(prev => ({ ...prev, referencePath: refPath }));
            }

            setState(prev => ({ ...prev, progress: 5, stage: 'ACE-Step に投入中...', status: 'ACE-Step に投入中...' }));

            const res = await songApi.generateOverlay({
                instrumental_url: instPath,
                prompt: state.prompt,
                lyrics: state.lyrics,
                language: state.language,
                takes: state.takes,
                vocal_gain: state.vocalGain,
                master: state.master,
                // サーバ側で base 用に最低 32 へ引き上げられる (turbo 既定だと歌声が出ない)
                inference_steps: state.inferenceSteps,
                guidance_scale: 7.0,
                shift: 1.0,
                infer_method: 'ode',
                seed: -1,
                use_voice_conversion: state.useVoiceConversion && !!refPath,
                reference_audio_path: state.useVoiceConversion ? refPath : null,
                vc_diffusion_steps: state.vcDiffusionSteps,
                vc_pitch_shift: state.vcPitchShift,
            });

            const taskId = res.task_id;
            taskIdRef.current = taskId;
            setState(prev => ({ ...prev, taskId }));

            const pollStatus = async () => {
                try {
                    const task: any = await songApi.getTask(taskId);
                    const status = task?.status as string;
                    const stageRaw = (task?.stage as string) || '';
                    // テイクごとの段階は "… (take 2/4)" の形で届く
                    const takeStage = stageRaw.match(/^(Generating vocals with ACE-Step|Separating and scoring the vocal) \(take (\d+)\/(\d+)\)$/);
                    // 区間ごとに作るときは "… (round 2, section 3/6 [Chorus], take 5/12)" の形
                    const sectionStage = stageRaw.match(/^(Generating vocals with ACE-Step|Separating and scoring the vocal) \(round (\d+), section (\d+)\/(\d+)/);
                    const stage = takeStage
                        ? `${takeStage[1].startsWith('Generating') ? 'AI が歌声を生成中' : '歌声を分離・採点中'} (テイク ${takeStage[2]}/${takeStage[3]})...`
                        : sectionStage
                            ? `${sectionStage[1].startsWith('Generating') ? 'AI が歌声を生成中' : '歌声を分離・採点中'} (${sectionStage[2]} 巡目・区間 ${sectionStage[3]}/${sectionStage[4]})...`
                            : stageRaw.startsWith('Generating a guide take') ? '下歌（区間の位置決め用）を生成中...'
                                : stageRaw.startsWith('Separating and scoring the guide take') ? '下歌を分離・採点中...'
                                    : stageRaw === 'Assembling the sections' ? '区間をつないでいます...'
                                        : (STAGE_LABELS[stageRaw] || stageRaw || '処理中...');

                    if (status === 'completed') {
                        setState(prev => ({
                            ...prev,
                            isProcessing: false,
                            progress: 100,
                            stage: '完了',
                            status: '生成完了！',
                            result: (task.result || null) as OverlayResult | null,
                        }));
                        taskIdRef.current = null;
                        timeoutRef.current = null;
                    } else if (status === 'cancelled') {
                        setState(prev => ({
                            ...prev,
                            isProcessing: false,
                            status: 'キャンセルされました',
                            stage: '',
                        }));
                        taskIdRef.current = null;
                        timeoutRef.current = null;
                    } else if (status === 'failed' || status === 'error') {
                        throw new Error((task?.error as string) || '生成中にエラーが発生しました。');
                    } else {
                        setState(prev => ({
                            ...prev,
                            progress: typeof task?.progress === 'number' ? task.progress : prev.progress,
                            stage,
                            status: stage,
                        }));
                        timeoutRef.current = setTimeout(pollStatus, 2500);
                    }
                } catch (e: any) {
                    setState(prev => ({
                        ...prev,
                        isProcessing: false,
                        error: e?.message || 'ポーリング中にエラーが発生しました。',
                    }));
                    timeoutRef.current = null;
                }
            };

            timeoutRef.current = setTimeout(pollStatus, 2500);
        } catch (err: any) {
            setState(prev => ({
                ...prev,
                isProcessing: false,
                error: err?.message || 'エラーが発生しました。',
            }));
            timeoutRef.current = null;
        }
    };

    const canGenerate = !!state.instrumentalFile && !!state.lyrics.trim() && !state.isProcessing;

    return {
        state,
        setState,
        handleInstrumentalSelect,
        handleReferenceSelect,
        handleAnalyze,
        handleExtractLyrics,
        handleGenerate,
        handleCancel,
        canGenerate,
    };
};
