import React from 'react';
import { Check, Circle, Loader2, SquareSlash } from 'lucide-react';
import { SongTask, Step } from '../types';

const ICON: Record<Step['state'], React.ReactNode> = {
    done: <Check className="w-3 h-3 text-emerald-400" aria-label="済み" />,
    running: <Loader2 className="w-3 h-3 text-cyan-400 animate-spin" aria-label="実行中" />,
    todo: <Circle className="w-3 h-3 text-slate-600" aria-label="これから" />,
};

/** 作っている途中の様子。どの工程まで済んだかと、あと何分か。kind = 何番を、どの歌声と伴奏で作っているか。 */
export const SongProgress: React.FC<{ task: SongTask | null; kind: string; onCancel?: () => void }> = ({ task, kind, onCancel }) => {
    const progress = Math.round(task?.progress ?? 0);
    return (
        <section aria-label="作成の進み具合" className="p-4 rounded-xl bg-slate-900/60 border border-white/10 space-y-3">
            <div className="flex items-center justify-between gap-3 text-xs">
                <p className="font-bold text-slate-200 truncate">{task?.title ? `「${task.title}」 ${kind}` : '準備中'}</p>
                <p className="text-slate-400 flex-shrink-0 tabular-nums">
                    {progress}%{task?.minutes_left ? `・あと 約 ${task.minutes_left} 分` : ''}
                </p>
            </div>
            <div role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100} aria-label="全体の進み具合" className="h-2 rounded bg-slate-800 overflow-hidden">
                <div className="h-full bg-cyan-500 transition-all" style={{ width: `${progress}%` }} />
            </div>
            <p className="text-xs text-slate-400" aria-live="polite">{task?.stage ?? '準備中'}</p>
            {task?.notice && <p role="alert" className="text-xs text-amber-300 leading-relaxed">{task.notice}</p>}
            {!!task?.steps?.length && (
                <ul className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
                    {task.steps.map(step => (
                        <li key={step.key} className={`flex items-center gap-2 text-[11px] ${step.state === 'todo' ? 'text-slate-500' : 'text-slate-300'}`}>
                            {ICON[step.state]}
                            <span className="truncate">{step.title}</span>
                        </li>
                    ))}
                </ul>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-[11px] text-slate-500">この画面を閉じても、サーバーが動いていれば続きます。止めても、済んだ工程の続きから始められます。</p>
                {onCancel && (
                    <button type="button" onClick={onCancel} className="flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-bold bg-slate-800 text-slate-300 hover:bg-slate-700">
                        <SquareSlash className="w-3.5 h-3.5" /> 止める
                    </button>
                )}
            </div>
        </section>
    );
};
