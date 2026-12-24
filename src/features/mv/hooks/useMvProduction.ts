import { useState, useRef, useEffect, useCallback } from 'react';
import { TaskState, VoiceChangeState, TrackType, AudioAnalysis, CLAPResult, CLAPPreset, SeparationResult } from '../types';
import { mvApi } from '../api/mvApi';
import { TaskSnapshot, isFinal, runningTask, toApiUrl, watchTask } from '../../../api/client';

const RUNNING_KEY = 'mv';

const initialState: TaskState = {
    id: null,
    status: 'idle',
    progress: 0,
    error: null,
    result: null,
};

const initialVoiceChange: VoiceChangeState = {
    status: 'idle',
    taskId: null,
    progress: 0,
    newVocalsFile: null,
    mergedUrl: null,
    error: null,
    diffusionSteps: 50,
    pitchShift: 0,
    f0Condition: true,
    autoF0Adjust: false,
};

const reason = (e: unknown, fallback: string) => (e instanceof Error && e.message) || fallback;

/** 選ばれているトラックの、サーバーに渡すパス。 */
export const trackPath = (result: SeparationResult, track: TrackType): string | undefined =>
    track === 'vocals' ? result.vocals_url : track === 'instrumental' ? result.instrumental_url : result.original_path;

export const useMvProduction = () => {
    const [state, setState] = useState<TaskState>(initialState);
    const [voiceChange, setVoiceChange] = useState<VoiceChangeState>(initialVoiceChange);
    const [activeTrack, setTrack] = useState<TrackType>('original');
    const [audioAnalysis, setAudioAnalysis] = useState<AudioAnalysis | null>(null);
    const [analysisError, setAnalysisError] = useState<string | null>(null);
    const [isAnalyzing, setIsAnalyzing] = useState(false);
    const [clapResults, setClapResults] = useState<CLAPResult[]>([]);
    const [clapError, setClapError] = useState<string | null>(null);
    const [clapPresets, setClapPresets] = useState<CLAPPreset[]>([]);
    const [clapAvailable, setClapAvailable] = useState(true);
    const [isSearching, setIsSearching] = useState(false);

    const stopWatch = useRef<(() => void) | null>(null);
    const stopVoiceWatch = useRef<(() => void) | null>(null);
    const run = useRef(0);                 // 何回目の取り込みか。やめた回の続きを捨てる
    const listening = useRef(0);           // 解析と検索が、どのトラックへの依頼か。切り替えた後に届いた結果を捨てる

    /** 解析と検索の結果は、選んでいるトラックのもの。曲やトラックが変わったら消す。 */
    const clearFindings = useCallback(() => {
        listening.current += 1;
        setAudioAnalysis(null);
        setAnalysisError(null);
        setIsAnalyzing(false);
        setClapResults([]);
        setClapError(null);
        setIsSearching(false);
    }, []);

    /** 取り込みの画面に戻す。声の調整値と参照音声は残す。 */
    const reset = useCallback(() => {
        run.current += 1;
        stopWatch.current?.();
        stopVoiceWatch.current?.();
        runningTask.clear(RUNNING_KEY);
        setState(initialState);
        setTrack('original');
        clearFindings();
        setVoiceChange(prev => ({ ...prev, status: 'idle', taskId: null, progress: 0, mergedUrl: null, error: null }));
    }, [clearFindings]);

    const follow = useCallback((taskId: string, name?: string) => {
        stopWatch.current?.();
        runningTask.save(RUNNING_KEY, { taskId, name });
        setState(prev => ({ ...prev, id: taskId, status: 'processing', originalName: name }));
        stopWatch.current = watchTask(`/task/${taskId}`, (task: TaskSnapshot) => {
            if (task.status === 'cancelled') {
                reset();
                return;
            }
            if (isFinal(task.status)) runningTask.clear(RUNNING_KEY);
            const done = task.status === 'completed';
            setState(prev => ({
                ...prev,
                status: done ? 'completed' : isFinal(task.status) ? 'failed' : 'processing',
                progress: done ? 100 : task.progress ?? prev.progress,
                stage: task.stage,
                error: task.error ?? null,
                result: done ? (task.result as SeparationResult) : null,
            }));
        }, { interval: 1000 });
    }, [reset]);

    // ページを開き直したとき、走らせていた分離の続きを追う。画面を離れたら止める
    useEffect(() => {
        const job = runningTask.load<{ taskId: string; name?: string }>(RUNNING_KEY);
        if (job?.taskId) follow(job.taskId, job.name);
        return () => {
            stopWatch.current?.();
            stopVoiceWatch.current?.();
        };
    }, [follow]);

    const start = async (status: 'uploading' | 'downloading', name: string, request: () => Promise<{ task_id: string }>) => {
        reset();
        const thisRun = run.current;
        setState({ ...initialState, status, originalName: name });
        try {
            const { task_id: taskId } = await request();
            if (thisRun !== run.current) {              // 送っている間に中止された
                await mvApi.cancelTask(taskId).catch(() => undefined);
                return;
            }
            follow(taskId, name);
        } catch (e) {
            if (thisRun !== run.current) return;
            setState(prev => ({ ...prev, status: 'failed', error: reason(e, '音源を取り込めませんでした') }));
        }
    };

    const handleFileSelect = (file: File) => start('uploading', file.name, () => mvApi.separate(file));

    const handleUrlImport = (url: string) => {
        const address = url.trim();
        if (!address) return;
        const name = address.split(/[?#]/)[0].split('/').filter(Boolean).pop() || address;
        void start('downloading', name, () => mvApi.separateUrl(address));
    };

    const handleCancel = () => {
        const taskId = state.id;
        reset();
        if (taskId) mvApi.cancelTask(taskId).catch(e => console.error('Cancel failed:', e));
    };

    const setActiveTrack = (track: TrackType) => {
        if (track === activeTrack) return;
        setTrack(track);
        clearFindings();
    };

    const analyzeCurrentTrack = async () => {
        const path = state.result && trackPath(state.result, activeTrack);
        if (!path) return;
        const asked = ++listening.current;
        setIsAnalyzing(true);
        setAnalysisError(null);
        try {
            const data = await mvApi.analyzeAudio(path);
            if (asked !== listening.current) return;
            if (data.success === false) throw new Error(data.error);
            setAudioAnalysis(data);
        } catch (e) {
            if (asked === listening.current) setAnalysisError(reason(e, '解析できませんでした'));
        } finally {
            if (asked === listening.current) setIsAnalyzing(false);
        }
    };

    const handleClapSearch = async (query: string) => {
        const path = state.result && trackPath(state.result, activeTrack);
        if (!path || !query.trim() || isSearching) return;
        const asked = listening.current;
        setIsSearching(true);
        setClapResults([]);
        setClapError(null);
        try {
            const data = await mvApi.clapSearch(path, query);
            if (asked !== listening.current) return;
            if (!data.success) throw new Error(data.error);
            setClapResults(data.results ?? []);
            if (!data.results?.length) setClapError('当てはまる箇所が見つかりませんでした。');
        } catch (e) {
            if (asked === listening.current) setClapError(reason(e, '検索できませんでした'));
        } finally {
            if (asked === listening.current) setIsSearching(false);
        }
    };

    const presetsLoaded = useRef(false);
    const loadClapPresets = useCallback(async () => {
        if (presetsLoaded.current) return;
        presetsLoaded.current = true;
        try {
            const data = await mvApi.getClapPresets();
            setClapPresets(data.presets || []);
            setClapAvailable(data.available);
        } catch (e) {
            presetsLoaded.current = false;
            console.error(e);
        }
    }, []);

    const handleConvertAndMerge = async () => {
        const result = state.result;
        if (!result?.instrumental_url || !result.vocals_url || !voiceChange.newVocalsFile || voiceChange.status === 'converting') return;
        const thisRun = run.current;
        setVoiceChange(prev => ({ ...prev, status: 'converting', progress: 0, mergedUrl: null, error: null }));
        try {
            const { task_id: taskId } = await mvApi.voiceConvert({
                instrumental_url: result.instrumental_wav_url || result.instrumental_url,
                vocals_url: result.vocals_wav_url || result.vocals_url,
                original_url: result.original_path,
                reference_audio: voiceChange.newVocalsFile,
                diffusion_steps: voiceChange.diffusionSteps,
                pitch_shift: voiceChange.pitchShift,
                f0_condition: voiceChange.f0Condition,
                auto_f0_adjust: voiceChange.autoF0Adjust,
            });
            if (thisRun !== run.current) {              // 送っている間に別の曲へ移った
                await mvApi.cancelTask(taskId).catch(() => undefined);
                return;
            }
            setVoiceChange(prev => ({ ...prev, taskId }));
            stopVoiceWatch.current?.();
            stopVoiceWatch.current = watchTask(`/task/${taskId}`, task => {
                setVoiceChange(prev => {
                    if (task.status === 'completed') {
                        return {
                            ...prev,
                            status: 'done',
                            progress: 100,
                            mergedUrl: toApiUrl(task.result?.merged_url),
                            processingTime: task.result?.processing_time,
                        };
                    }
                    if (isFinal(task.status)) {
                        return {
                            ...prev,
                            status: 'failed',
                            error: task.status === 'cancelled' ? '声の変換を中止しました。' : task.error || '声を変換できませんでした。',
                        };
                    }
                    return { ...prev, progress: task.progress ?? prev.progress };
                });
            });
        } catch (e) {
            if (thisRun !== run.current) return;
            setVoiceChange(prev => ({ ...prev, status: 'failed', error: reason(e, '声の変換を始められませんでした') }));
        }
    };

    return {
        state,
        voiceChange,
        setVoiceChange,
        activeTrack,
        setActiveTrack,
        audioAnalysis,
        analysisError,
        isAnalyzing,
        clapResults,
        clapError,
        clapPresets,
        clapAvailable,
        isSearching,
        handleFileSelect,
        handleUrlImport,
        handleCancel,
        reset,
        analyzeCurrentTrack,
        handleClapSearch,
        loadClapPresets,
        handleConvertAndMerge,
    };
};
