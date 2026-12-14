import React, { useEffect, useRef, useState } from 'react';
import { Download, Music, SquareSlash, Wand2 } from 'lucide-react';
import { API_BASE_URL } from '../api/client';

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

const errorText = async (res: Response) => {
    const body = await res.json().catch(() => null);
    if (typeof body?.detail === 'string') return body.detail;
    // A validation error (422) lists the fields that were refused.
    if (Array.isArray(body?.detail)) {
        return body.detail.map((d: { loc?: string[]; msg?: string }) => `${d.loc?.slice(-1)[0] ?? ''}: ${d.msg ?? ''}`).join(' / ');
    }
    return `HTTP ${res.status}`;
};

const AceMusicTab: React.FC = () => {
    const [caption, setCaption] = useState('');
    const [lyrics, setLyrics] = useState('');
    const [duration, setDuration] = useState('');
    const [seed, setSeed] = useState('');
    const [abc, setAbc] = useState(false);
    const [taskId, setTaskId] = useState<string | null>(null);
    const [task, setTask] = useState<TaskState | null>(null);
    const [error, setError] = useState<string | null>(null);
    const timer = useRef<number | null>(null);

    useEffect(() => {
        if (!taskId) return;
        const poll = async () => {
            try {
                const res = await fetch(`${API_BASE_URL}/task/${taskId}`);
                if (!res.ok) {
                    // The backend no longer knows the task (it was restarted): stop asking.
                    setError(await errorText(res));
                    setTaskId(null);
                    return;
                }
                const state: TaskState = await res.json();
                setTask(state);
                if (state.status !== 'processing') {
                    setTaskId(null);
                    return;
                }
            } catch {
                // A dropped connection: the song is still being made, so keep asking and keep 中断 usable.
            }
            timer.current = window.setTimeout(poll, 2000);
        };
        poll();
        return () => {
            if (timer.current !== null) window.clearTimeout(timer.current);
        };
    }, [taskId]);

    const generate = async () => {
        setError(null);
        setTask(null);
        try {
            const res = await fetch(`${API_BASE_URL}/api/acemusic/generate`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    caption,
                    lyrics,
                    duration: duration ? Number(duration) : null,
                    seed: seed ? Number(seed) : null,
                    abc,
                }),
            });
            if (!res.ok) throw new Error(await errorText(res));
            setTaskId((await res.json()).task_id);
        } catch (e) {
            setError(e instanceof Error ? e.message : String(e));
        }
    };

    const cancel = () => {
        if (taskId) fetch(`${API_BASE_URL}/task/${taskId}/cancel`, { method: 'POST' }).catch(() => undefined);
    };

    const busy = taskId !== null;
    const result = task?.status === 'completed' ? task.result : undefined;

    return (
        <div className="max-w-3xl mx-auto space-y-5">
            <div>
                <h2 className="flex items-center gap-2 text-lg font-black text-slate-100">
                    <Music className="w-5 h-5 text-cyan-400" />
                    ACE Music v1 Flash
                </h2>
                <p className="text-xs text-slate-500 mt-1">
                    説明と歌詞から 48kHz の曲を作ります。ACE-Step や ComfyUI が GPU を使っている間は動きません。
                    作った曲を他人に公開するときは「ACE Music」(https://acemusic.ai) の表示が必要です。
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
                {busy && (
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
                    <p className="text-xs text-slate-500">{task?.stage ?? '準備中'}</p>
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
                    <audio controls className="w-full" src={`${API_BASE_URL}${result.audio_url}`} />
                    <div className="flex items-center justify-between text-xs text-slate-500">
                        <span>{result.audio_seconds} 秒の曲 / 生成 {result.processing_time} 秒 / シード {result.seed}</span>
                        <a className="flex items-center gap-1 text-cyan-400" href={`${API_BASE_URL}${result.audio_url}`} download target="_blank" rel="noreferrer">
                            <Download className="w-3 h-3" /> WAV
                        </a>
                    </div>
                </div>
            )}
        </div>
    );
};

export default AceMusicTab;
