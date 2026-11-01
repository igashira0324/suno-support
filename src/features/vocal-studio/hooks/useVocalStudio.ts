import { useState, useRef, useEffect } from 'react';
import { VocalStudioHealth, VocalStudioState } from '../types';
import { toApiUrl } from '../../../api/client';
import { aceStepApi } from '../../acestep/api/aceStepApi';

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
    midiUrl: null,
    vocalUrl: null,
    mixUrl: null,
    mixWavUrl: null,
    score: [],
    info: null,
    warnings: [],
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

// FastAPI の入力検証エラー (422) は detail が配列で届く。
const errorText = (detail: unknown, fallback: string): string => {
    if (typeof detail === 'string' && detail) return detail;
    if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') return detail[0].msg;
    return fallback;
};

export const useVocalStudio = () => {
    const [state, setState] = useState<VocalStudioState>(initialVocalStudioState);
    const [health, setHealth] = useState<VocalStudioHealth | null>(null);
    const timeoutRef = useRef<any>(null);
    const taskIdRef = useRef<string | null>(null);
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

    useEffect(() => {
        let alive = true;
        fetch(toApiUrl('/svs/health'))
            .then(res => (res.ok ? res.json() : null))
            .then(data => {
                if (alive && data) setHealth(data);
            })
            .catch(() => undefined); // バックエンド未起動なら案内を出さないだけ
        return () => {
            alive = false;
            runRef.current += 1;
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

    const handleFileSelect = (file: File | undefined) => {
        if (file) {
            const url = URL.createObjectURL(file);
            setState(prev => ({ ...prev, instrumentalFile: file, instrumentalUrl: url, error: null }));
        }
    };

    const handleCancel = async () => {
        runRef.current += 1;
        const taskId = taskIdRef.current;
        taskIdRef.current = null;
        clearPolling();
        setState(prev => ({
            ...prev,
            isProcessing: false,
            status: 'キャンセルしました',
            progress: 0
        }));
        if (taskId) {
            try {
                await fetch(toApiUrl(`/svs/cancel/${taskId}`), {
                    method: 'POST'
                });
            } catch (e) {
                console.error("Cancel failed:", e);
            }
        }
    };

    const handleGenerate = async () => {
        const file = state.instrumentalFile;
        if (!file) {
            setState(prev => ({ ...prev, error: "インスト音源をアップロードしてください。" }));
            return;
        }
        if (!state.lyrics.trim()) {
            setState(prev => ({ ...prev, error: "歌詞を入力してください。" }));
            return;
        }

        clearPolling();
        taskIdRef.current = null;
        const run = ++runRef.current;
        const stale = () => runRef.current !== run;
        setState(prev => ({
            ...prev,
            isProcessing: true,
            error: null,
            status: 'アップロード中...',
            progress: 1,
            midiUrl: null,
            vocalUrl: null,
            mixUrl: null,
            mixWavUrl: null,
            score: [],
            info: null,
            warnings: []
        }));

        try {
            // Step 1: Upload file (同じファイルなら前回のアップロードを使う)
            let filePath: string;
            if (uploadedRef.current?.file === file) {
                filePath = uploadedRef.current.path;
            } else {
                const uploadRes = await aceStepApi.uploadSource(file);
                filePath = uploadRes.path;
                uploadedRef.current = { file, path: filePath };
            }
            if (stale()) return;

            setState(prev => ({ ...prev, status: 'タスクを予約中...', progress: 2 }));

            // Step 2: Start SVS Task
            const startRes = await fetch(toApiUrl('/svs/generate'), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    file_url: filePath,
                    lyrics: state.lyrics,
                    melody_source: state.melodySource,
                    bars_per_line: state.barsPerLine,
                    vocal_level_db: state.vocalLevelDb
                })
            });

            if (!startRes.ok) {
                const err = await startRes.json().catch(() => ({}));
                // アップロード先のファイルが消えていた場合に備え、次回は上げ直す。
                uploadedRef.current = null;
                throw new Error(errorText(err.detail, "タスク開始に失敗しました"));
            }

            const { task_id } = await startRes.json();
            if (stale()) {
                // アップロード中・予約中にキャンセルされた。始まってしまったタスクを止める。
                fetch(toApiUrl(`/svs/cancel/${task_id}`), { method: 'POST' }).catch(() => undefined);
                return;
            }
            taskIdRef.current = task_id;

            // Step 3: Polling status
            const pollStatus = async () => {
                try {
                    const statusRes = await fetch(toApiUrl(`/svs/status/${task_id}`));
                    if (stale()) return;
                    if (!statusRes.ok) throw new Error("ステータス取得に失敗しました");

                    const task = await statusRes.json();
                    if (stale()) return;

                    if (task.status === 'completed') {
                        const result = task.result || {};
                        setState(prev => ({
                            ...prev,
                            isProcessing: false,
                            progress: 100,
                            status: '生成完了',
                            midiUrl: result.midi_url ? toApiUrl(result.midi_url) : null,
                            vocalUrl: result.vocal_url ? toApiUrl(result.vocal_url) : null,
                            mixUrl: result.mix_url ? toApiUrl(result.mix_url) : null,
                            mixWavUrl: result.mix_wav_url ? toApiUrl(result.mix_wav_url) : null,
                            score: Array.isArray(result.score) ? result.score : [],
                            info: result.info ?? null,
                            warnings: Array.isArray(result.warnings) ? result.warnings : []
                        }));
                        taskIdRef.current = null;
                        timeoutRef.current = null;
                    } else if (task.status === 'cancelled') {
                        setState(prev => ({
                            ...prev,
                            isProcessing: false,
                            status: 'キャンセルしました',
                            progress: 0
                        }));
                        taskIdRef.current = null;
                        timeoutRef.current = null;
                    } else if (task.status === 'error') {
                        throw new Error(task.error || "生成タスク中にエラーが発生しました");
                    } else {
                        setState(prev => ({
                            ...prev,
                            status: task.stage || STATUS_LABELS[task.status] || '処理中...',
                            progress: typeof task.progress === 'number' ? task.progress : prev.progress
                        }));
                        // Poll again in 1 second (合成は 1 行あたり数秒で進む)
                        timeoutRef.current = setTimeout(pollStatus, 1000);
                    }
                } catch (e: any) {
                    if (stale()) return;
                    setState(prev => ({
                        ...prev,
                        isProcessing: false,
                        error: e.message || "ポーリング中にエラーが発生しました"
                    }));
                    taskIdRef.current = null;
                    timeoutRef.current = null;
                }
            };

            timeoutRef.current = setTimeout(pollStatus, 1000);

        } catch (err: any) {
            if (stale()) return;
            setState(prev => ({
                ...prev,
                isProcessing: false,
                error: err.message || "エラーが発生しました。"
            }));
            timeoutRef.current = null;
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
