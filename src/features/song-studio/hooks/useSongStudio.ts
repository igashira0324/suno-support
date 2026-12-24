import { useState, useRef, useEffect, useCallback } from 'react';
import { SongStudioState, OverlayResult } from '../types';
import { TaskSnapshot, isFinal, runningTask, watchTask } from '../../../api/client';
import { overlayStage } from '../../acestep/overlayStage';
import { songApi } from '../api/songApi';

const RUNNING_KEY = 'song';

const initialSongStudioState: SongStudioState = {
    instrumentalFile: null,
    instrumentalUrl: '',
    profile: null,
    isAnalyzing: false,
    referenceFile: null,
    referenceUrl: '',
    useVoiceConversion: false,
    vcDiffusionSteps: 50,
    vcPitchShift: 0,
    prompt: '',
    lyrics: '',
    language: 'ja',
    isExtractingLyrics: false,
    takes: 4,
    vocalLevelDb: 3,
    master: false,
    inferenceSteps: 32,
    isProcessing: false,
    progress: 0,
    stage: '',
    status: '',
    taskId: null,
    result: null,
    error: null,
};

/** 生成にかかる想定時間 (秒)。既定の方式 (区間ごとに 4〜16 テイク) で、3 分の曲に 44 分、3 分 45 秒の曲に 65 分かかった (RTX 3060, 2026-11-15)。 */
export const estimateGenerateSeconds = (duration: number | null | undefined): number =>
    Math.max(600, Math.round((duration || 240) * 16));

export const useSongStudio = () => {
    const [state, setState] = useState<SongStudioState>(initialSongStudioState);
    const stopWatch = useRef<(() => void) | null>(null);
    const taskIdRef = useRef<string | null>(null);
    const run = useRef(0);                                       // 何回目の生成か。中止した回の続きを捨てる
    const busy = useRef(false);
    const paths = useRef(new WeakMap<File, string>());           // アップロード済みのファイル → サーバ側パス
    const instrumental = useRef<File | null>(null);              // いま選ばれている音源 (解析の途中で選び直されたら結果を捨てる)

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

    const settle = useCallback((task: TaskSnapshot) => {
        runningTask.clear(RUNNING_KEY);
        taskIdRef.current = null;
        busy.current = false;
        setState(prev => ({
            ...prev,
            isProcessing: false,
            stage: '',
            ...(task.status === 'completed'
                ? { progress: 100, status: '生成完了！', result: (task.result ?? null) as OverlayResult | null }
                : task.status === 'cancelled'
                    ? { progress: 0, status: 'キャンセルされました' }
                    : { status: '', error: task.error || '生成中にエラーが発生しました。' }),
        }));
    }, []);

    const follow = useCallback((taskId: string) => {
        stopWatch.current?.();
        busy.current = true;
        taskIdRef.current = taskId;
        runningTask.save(RUNNING_KEY, { taskId });
        setState(prev => ({ ...prev, taskId, isProcessing: true }));
        stopWatch.current = watchTask(`/task/${taskId}`, task => {
            if (isFinal(task.status)) {
                settle(task);
                return;
            }
            const stage = `${overlayStage(task.stage)}...`;
            setState(prev => ({ ...prev, progress: task.progress ?? prev.progress, stage, status: stage }));
        }, { interval: 2500 });
    }, [settle]);

    // ページを開き直したとき、走らせていた生成の続きを追う。画面を離れたら止める
    useEffect(() => {
        const job = runningTask.load<{ taskId: string }>(RUNNING_KEY);
        if (job?.taskId) follow(job.taskId);
        return () => stopWatch.current?.();
    }, [follow]);

    const handleInstrumentalSelect = (file: File | undefined) => {
        if (!file) return;
        instrumental.current = file;
        setState(prev => ({
            ...prev,
            instrumentalFile: file,
            instrumentalUrl: URL.createObjectURL(file),
            // 音源が変わったら解析結果と生成結果は無効化する
            profile: null,
            isAnalyzing: false,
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
            useVoiceConversion: true,
            error: null,
        }));
    };

    /** 未アップロードなら送り、サーバ側のパスを返す (解析・生成で共用)。 */
    const upload = async (file: File): Promise<string> => {
        const known = paths.current.get(file);
        if (known) return known;
        const { path } = await songApi.upload(file);
        paths.current.set(file, path);
        return path;
    };

    /** ① アップロード + 解析: BPM / キー / 尺のロック値を得る。 */
    const handleAnalyze = async () => {
        const file = state.instrumentalFile;
        if (!file) {
            setState(prev => ({ ...prev, error: 'インスト音源をアップロードしてください。' }));
            return;
        }
        setState(prev => ({ ...prev, isAnalyzing: true, error: null, profile: null }));
        try {
            const profile = await songApi.analyze(await upload(file));
            if (instrumental.current !== file) return;            // 解析している間に別の音源が選ばれた
            setState(prev => ({ ...prev, profile, isAnalyzing: false }));
        } catch (e: any) {
            if (instrumental.current !== file) return;
            setState(prev => ({ ...prev, isAnalyzing: false, error: e?.message || '音楽情報の解析に失敗しました。' }));
        }
    };

    /** ② Whisper で音源から歌詞を抽出する (任意。歌入りの音源のとき)。 */
    const handleExtractLyrics = async () => {
        const file = state.instrumentalFile;
        if (!file) {
            setState(prev => ({ ...prev, error: '先に音源をアップロードしてください。' }));
            return;
        }
        setState(prev => ({ ...prev, isExtractingLyrics: true, error: null }));
        try {
            const { lyrics } = await songApi.extractLyrics(await upload(file), state.language);
            if (instrumental.current !== file) return;            // 聞き取っている間に別の音源が選ばれた
            if (!lyrics?.trim()) throw new Error('この音源からは歌詞を聞き取れませんでした（歌の入っていないインストからは抽出できません）。');
            setState(prev => ({ ...prev, lyrics }));
        } catch (e: any) {
            if (instrumental.current !== file) return;
            setState(prev => ({ ...prev, error: e?.message || '歌詞の抽出に失敗しました。' }));
        } finally {
            setState(prev => ({ ...prev, isExtractingLyrics: false }));
        }
    };

    /** 歌付与が各セクションを歌う位置。始める前に確かめる。 */
    const planOverlay = async (lyrics: string) => {
        const file = state.instrumentalFile;
        if (!file) throw new Error('インスト音源をアップロードしてください。');
        try {
            return await songApi.plan(await upload(file), lyrics);
        } catch (e) {
            paths.current.delete(file);                            // 送ったファイルが消されていた場合に備えて送り直す
            throw e;
        }
    };

    const handleCancel = async () => {
        run.current += 1;
        const taskId = taskIdRef.current;
        stopWatch.current?.();
        settle({ status: 'cancelled' });
        if (taskId) await songApi.cancel(taskId).catch(e => console.error('Cancel failed:', e));
    };

    /** ③ 生成: 元インストを保持したまま AI 歌声を生成してミックスする。 */
    const handleGenerate = async () => {
        if (busy.current) return;
        const file = state.instrumentalFile;
        if (!file) {
            setState(prev => ({ ...prev, error: 'インスト音源をアップロードしてください。' }));
            return;
        }
        if (!state.lyrics.trim()) {
            setState(prev => ({ ...prev, error: '歌詞を入力してください。' }));
            return;
        }

        busy.current = true;
        const thisRun = ++run.current;
        const abandoned = () => thisRun !== run.current;
        setState(prev => ({
            ...prev, isProcessing: true, error: null, progress: 0, stage: '音源を送っています...', status: '音源を送っています...', result: null, taskId: null,
        }));

        try {
            const instrumentalPath = await upload(file);
            const reference = state.useVoiceConversion && state.referenceFile ? await upload(state.referenceFile) : null;
            if (abandoned()) return;

            const { task_id: taskId } = await songApi.generateOverlay({
                instrumental_url: instrumentalPath,
                source_name: file.name,
                prompt: state.prompt,
                lyrics: state.lyrics,
                language: state.language,
                takes: state.takes,
                vocal_level_db: state.vocalLevelDb,
                master: state.master,
                inference_steps: state.inferenceSteps,
                guidance_scale: 7.0,
                shift: 3.0,
                infer_method: 'ode',
                seed: -1,
                use_voice_conversion: !!reference,
                reference_audio_path: reference,
                vc_diffusion_steps: state.vcDiffusionSteps,
                vc_pitch_shift: state.vcPitchShift,
            });
            if (abandoned()) {                                     // 送っている間に中止された
                await songApi.cancel(taskId).catch(() => undefined);
                return;
            }
            follow(taskId);
        } catch (err: any) {
            if (abandoned()) return;
            busy.current = false;
            paths.current.delete(file);                            // 送ったファイルが消されていた場合に備えて送り直す
            setState(prev => ({ ...prev, isProcessing: false, stage: '', error: err?.message || 'エラーが発生しました。' }));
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
        planOverlay,
        handleGenerate,
        handleCancel,
        canGenerate,
    };
};
