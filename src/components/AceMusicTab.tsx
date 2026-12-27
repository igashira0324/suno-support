import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Download, Music, SquareSlash, Wand2 } from 'lucide-react';
import { apiClient, isFinal, runningTask, toApiUrl, watchTask } from '../api/client';
import { SongVocalPanel } from '../features/song-vocal/components/SongVocalPanel';
import DownloadButton from './DownloadButton';

interface Result {
    audio_url: string;
    audio_seconds: number;
    processing_time: number;
    seed: number;
}

interface TaskState {
    status: 'processing' | 'completed' | 'failed' | 'cancelled';
    progress?: number;
    stage?: string;
    error?: string;
    result?: Result;
}

const field = 'w-full bg-slate-900 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 focus:outline-none focus:border-cyan-500';

const RUNNING_KEY = 'acemusic';

type Mode = 'compose' | 'vocal';
const MODE_KEY = 'suno.acemusic.mode';
const MODES: { key: Mode; label: string }[] = [{ key: 'compose', label: '曲を作る' }, { key: 'vocal', label: 'インストに歌を付ける' }];

const AceMusicTab: React.FC = () => {
    const [mode, setMode] = useState<Mode>(() => {
        try {
            return window.localStorage.getItem(MODE_KEY) === 'vocal' ? 'vocal' : 'compose';
        } catch {
            return 'compose';
        }
    });

    const change = (next: Mode) => {
        setMode(next);
        try {
            window.localStorage.setItem(MODE_KEY, next);
        } catch {
            /* 覚えられなくても、次に開いたとき初めの画面に戻るだけ */
        }
    };

    return (
        <div className="max-w-3xl mx-auto space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div role="group" aria-label="ACE Music でできること" className="inline-flex rounded-lg overflow-hidden border border-white/10">
                    {MODES.map(m => (
                        <button key={m.key} type="button" aria-pressed={mode === m.key} onClick={() => change(m.key)}
                            className={`px-4 py-2 text-sm font-bold ${mode === m.key ? 'bg-cyan-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-slate-200'}`}>
                            {m.label}
                        </button>
                    ))}
                </div>
                {/* このモデルを使うアプリを人に渡すときは、曲を作る画面にこのリンクが要る (ACE Music v1 Flash の規約の 3)。できた曲のほうには要らない */}
                <p className="text-xs text-slate-300">
                    使っている生成 AI: <a href="https://acemusic.ai" target="_blank" rel="noreferrer" className="text-cyan-400 underline">ACE Music</a>
                </p>
            </div>
            {/* 切り替えても入力が消えないように、隠すだけにする */}
            <div className={mode === 'compose' ? '' : 'hidden'}><ComposePanel /></div>
            <div className={mode === 'vocal' ? '' : 'hidden'}><SongVocalPanel /></div>
        </div>
    );
};

/** 説明と歌詞から曲を作る。 */
const ComposePanel: React.FC = () => {
    const [caption, setCaption] = useState('');
    const [lyrics, setLyrics] = useState('');
    const [duration, setDuration] = useState('');
    const [seed, setSeed] = useState('');
    const [abc, setAbc] = useState(false);
    const [taskId, setTaskId] = useState<string | null>(null);
    const [starting, setStarting] = useState(false);
    const [task, setTask] = useState<TaskState | null>(null);
    const [error, setError] = useState<string | null>(null);
    const stopWatch = useRef<(() => void) | null>(null);

    const follow = useCallback((id: string) => {
        stopWatch.current?.();
        setTaskId(id);
        runningTask.save(RUNNING_KEY, { taskId: id });
        stopWatch.current = watchTask<TaskState>(`/task/${id}`, state => {
            setTask(state);
            if (!isFinal(state.status)) return;
            runningTask.clear(RUNNING_KEY);
            setTaskId(null);
        });
    }, []);

    // ページを開き直したとき、作りかけの曲の続きを追う。画面を離れたら止める
    useEffect(() => {
        const job = runningTask.load<{ taskId: string }>(RUNNING_KEY);
        if (job?.taskId) follow(job.taskId);
        return () => stopWatch.current?.();
    }, [follow]);

    const generate = async () => {
        if (starting) return;
        setStarting(true);
        setError(null);
        setTask(null);
        try {
            const { task_id } = await apiClient.post<{ task_id: string }>('/api/acemusic/generate', {
                caption,
                lyrics,
                duration: duration ? Number(duration) : null,
                seed: seed ? Number(seed) : null,
                abc,
            });
            follow(task_id);
        } catch (e) {
            setError(e instanceof Error ? e.message : String(e));
        } finally {
            setStarting(false);
        }
    };

    const cancel = () => {
        if (taskId) apiClient.post(`/task/${taskId}/cancel`, {}).catch(() => undefined);
    };

    const busy = starting || taskId !== null;
    const result = task?.status === 'completed' ? task.result : undefined;

    return (
        <div className="space-y-5">
            <div>
                <h2 className="flex items-center gap-2 text-lg font-black text-slate-100">
                    <Music className="w-5 h-5 text-cyan-400" />
                    ACE Music v1 Flash
                </h2>
                <p className="text-xs text-slate-400 mt-1">
                    説明と歌詞から 48kHz の曲を作ります。ACE-Step や ComfyUI が GPU を使っている間は動きません。
                    できた曲を公開するときの表記は要りません。
                </p>
            </div>

            <label className="block space-y-1">
                <span className="text-xs font-bold text-slate-400">曲の説明</span>
                <textarea className={field} rows={3} value={caption} onChange={e => setCaption(e.target.value)}
                    placeholder="例: Warm jazz piano trio, slow tempo, female vocal" />
            </label>

            <label className="block space-y-1">
                <span className="text-xs font-bold text-slate-400">歌詞（任意。空ならモデルが判断します）</span>
                <textarea className={field} rows={8} value={lyrics} onChange={e => setLyrics(e.target.value)}
                    placeholder={'[verse]\n…\n[chorus]\n…'} />
            </label>

            <div className="flex flex-wrap items-end gap-4">
                <label className="block space-y-1">
                    <span className="text-xs font-bold text-slate-400">長さ（秒・10〜600）</span>
                    <input className={field} type="number" min={10} max={600} value={duration}
                        onChange={e => setDuration(e.target.value)} placeholder="おまかせ" />
                </label>
                <label className="block space-y-1">
                    <span className="text-xs font-bold text-slate-400">シード</span>
                    <input className={field} type="number" min={0} value={seed}
                        onChange={e => setSeed(e.target.value)} placeholder="ランダム" />
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-300 pb-2">
                    <input type="checkbox" checked={abc} onChange={e => setAbc(e.target.checked)} />
                    先に楽譜（ABC）を作る
                </label>
            </div>

            <div className="flex gap-3">
                <button onClick={generate} disabled={busy || !caption.trim()}
                    className="flex items-center gap-2 px-5 py-2 rounded-lg text-sm font-bold bg-cyan-600 text-white disabled:opacity-40">
                    <Wand2 className="w-4 h-4" />
                    {busy ? '生成中…' : '生成する'}
                </button>
                {taskId && (
                    <button onClick={cancel} className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-bold bg-slate-800 text-slate-300">
                        <SquareSlash className="w-4 h-4" />
                        中断
                    </button>
                )}
            </div>

            {busy && (
                <div className="space-y-1">
                    <div className="h-2 rounded bg-slate-800 overflow-hidden">
                        <div className="h-full bg-cyan-500 transition-all" style={{ width: `${task?.progress ?? 0}%` }} />
                    </div>
                    <p className="text-xs text-slate-400">{task?.stage ?? '準備中'}</p>
                </div>
            )}

            {(error || task?.status === 'failed') && (
                <pre className="whitespace-pre-wrap p-3 rounded-lg bg-red-950/40 border border-red-500/40 text-xs text-red-200">
                    {error ?? task?.error}
                </pre>
            )}
            {task?.status === 'cancelled' && <p className="text-sm text-slate-400">中断しました。</p>}

            {result && (
                <div className="space-y-2 p-4 rounded-xl bg-slate-900/60 border border-white/10">
                    <audio controls className="w-full" src={toApiUrl(result.audio_url)} />
                    <div className="flex items-center justify-between text-xs text-slate-400">
                        <span>{result.audio_seconds} 秒の曲 / 生成 {result.processing_time} 秒 / シード {result.seed}</span>
                        <DownloadButton url={result.audio_url} filename={`acemusic_${result.seed}.wav`}
                            className="flex items-center gap-1 text-cyan-400">
                            <Download className="w-3 h-3" /> WAV
                        </DownloadButton>
                    </div>
                </div>
            )}
        </div>
    );
};

export default AceMusicTab;
