import { useState, useRef, useEffect, useCallback } from 'react';
import { VocalStudioHealth, VocalStudioState } from '../types';
import { TaskSnapshot, apiClient, isFinal, runningTask, toApiUrl, watchTask } from '../../../api/client';
import { aceStepApi } from '../../acestep/api/aceStepApi';

const RUNNING_KEY = 'vocal';

const noResult = {
    midiUrl: null,
    vocalUrl: null,
    mixUrl: null,
    mixWavUrl: null,
    score: [],
    info: null,
    warnings: [],
};

const initialVocalStudioState: VocalStudioState = {
    instrumentalFile: null,
    instrumentalUrl: '',
    lyrics: '',
    melodySource: 'auto',
    barsPerLine: null,
    vocalLevelDb: 4,
    isProcessing: false,
    progress: 0,
    status: '',
    ...noResult,
    error: null,
};

// バックエンドは工程名 (stage) を日本語で返す。これは stage が無いときの予備。
const STATUS_LABELS: Record<string, string> = {
    queued: '待機中...',
    planning: '歌詞を旋律に割り当て中...',
    transcribing: '旋律と拍を採譜中...',
    vocal_synthesis: '歌声を合成中...',
    mixing: 'ミックス中...',
};

export const useVocalStudio = () => {
    const [state, setState] = useState<VocalStudioState>(initialVocalStudioState);
    const [health, setHealth] = useState<VocalStudioHealth | null>(null);
    const stopWatch = useRef<(() => void) | null>(null);
    const taskIdRef = useRef<string | null>(null);
    const busy = useRef(false);
    // 生成 1 回ごとの通し番号。キャンセル・再生成のあとに届いた古い応答を捨てるために使う。
    const runRef = useRef(0);
    // 同じファイルで歌詞だけ直して作り直すとき、アップロードをやり直さない。
    const uploadedRef = useRef<{ file: File; path: string } | null>(null);

    useEffect(() => {
        if (state.instrumentalUrl && state.instrumentalUrl.startsWith('blob:')) {
            const url = state.instrumentalUrl;
            return () => {
                URL.revokeObjectURL(url);
            };
        }
    }, [state.instrumentalUrl]);

    const settle = useCallback((task: TaskSnapshot) => {
        runningTask.clear(RUNNING_KEY);
        taskIdRef.current = null;
        busy.current = false;
        const result = task.result ?? {};
        setState(prev => ({
            ...prev,
            isProcessing: false,
            ...(task.status === 'completed' ? {
                progress: 100,
                status: '生成完了',
                midiUrl: result.midi_url ? toApiUrl(result.midi_url) : null,
                vocalUrl: result.vocal_url ? toApiUrl(result.vocal_url) : null,
                mixUrl: result.mix_url ? toApiUrl(result.mix_url) : null,
                mixWavUrl: result.mix_wav_url ? toApiUrl(result.mix_wav_url) : null,
                score: Array.isArray(result.score) ? result.score : [],
                info: result.info ?? null,
                warnings: Array.isArray(result.warnings) ? result.warnings : [],
            } : task.status === 'cancelled'
                ? { status: 'キャンセルしました', progress: 0 }
                : { status: '', error: task.error || '生成タスク中にエラーが発生しました' }),
        }));
    }, []);

    const follow = useCallback((taskId: string) => {
        stopWatch.current?.();
        busy.current = true;
        taskIdRef.current = taskId;
        runningTask.save(RUNNING_KEY, { taskId });
        setState(prev => ({ ...prev, isProcessing: true }));
        // 合成は 1 行あたり数秒で進むので、1 秒ごとに見る
        stopWatch.current = watchTask(`/svs/status/${taskId}`, task => {
            if (isFinal(task.status)) {
                settle(task);
                return;
            }
            setState(prev => ({
                ...prev,
                status: task.stage || STATUS_LABELS[task.status] || '処理中...',
                progress: task.progress ?? prev.progress,
            }));
        }, { interval: 1000 });
    }, [settle]);

    useEffect(() => {
        let alive = true;
        apiClient.get<VocalStudioHealth>('/svs/health')
            .then(data => { if (alive) setHealth(data); })
            .catch(() => undefined); // バックエンド未起動なら案内を出さないだけ
        const job = runningTask.load<{ taskId: string }>(RUNNING_KEY);   // ページを開き直したら、続きを追う
        if (job?.taskId) follow(job.taskId);
        return () => {
            alive = false;
            stopWatch.current?.();
        };
    }, [follow]);

    const handleFileSelect = (file: File | undefined) => {
        if (file) {
            // 前の音源で作った歌は、この音源の結果ではない
            setState(prev => ({ ...prev, instrumentalFile: file, instrumentalUrl: URL.createObjectURL(file), error: null, ...(prev.isProcessing ? {} : noResult) }));
        }
    };

    const cancelTask = (taskId: string) =>
        apiClient.post(`/svs/cancel/${taskId}`, {}).catch(e => console.error('Cancel failed:', e));

    const handleCancel = async () => {
        runRef.current += 1;
        const taskId = taskIdRef.current;
        stopWatch.current?.();
        settle({ status: 'cancelled' });
        if (taskId) await cancelTask(taskId);
    };

    const handleGenerate = async () => {
        if (busy.current) return;
        const file = state.instrumentalFile;
        if (!file) {
            setState(prev => ({ ...prev, error: "インスト音源をアップロードしてください。" }));
            return;
        }
        if (!state.lyrics.trim()) {
            setState(prev => ({ ...prev, error: "歌詞を入力してください。" }));
            return;
        }

        busy.current = true;
        const run = ++runRef.current;
        const stale = () => runRef.current !== run;
        setState(prev => ({ ...prev, isProcessing: true, error: null, status: 'アップロード中...', progress: 0, ...noResult }));

        try {
            if (uploadedRef.current?.file !== file) {
                uploadedRef.current = { file, path: (await aceStepApi.uploadSource(file)).path };
            }
            if (stale()) return;
            setState(prev => ({ ...prev, status: 'タスクを予約中...' }));

            const { task_id } = await apiClient.post<{ task_id: string }>('/svs/generate', {
                file_url: uploadedRef.current.path,
                lyrics: state.lyrics,
                melody_source: state.melodySource,
                bars_per_line: state.barsPerLine,
                vocal_level_db: state.vocalLevelDb
            });
            if (stale()) {
                // アップロード中・予約中にキャンセルされた。始まってしまったタスクを止める。
                await cancelTask(task_id);
                return;
            }
            follow(task_id);
        } catch (err: any) {
            if (stale()) return;
            busy.current = false;
            uploadedRef.current = null;              // アップロード先のファイルが消えていた場合に備え、次回は上げ直す
            setState(prev => ({ ...prev, isProcessing: false, status: '', error: err?.message || "エラーが発生しました。" }));
        }
    };

    return {
        state,
        setState,
        health,
        handleFileSelect,
        handleGenerate,
        handleCancel
    };
};
