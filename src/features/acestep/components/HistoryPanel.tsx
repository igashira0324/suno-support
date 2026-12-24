import React from 'react';
import { History, Loader2, Mic, Music2, X } from 'lucide-react';
import { aceStepApi } from '../api/aceStepApi';
import { PastRun } from '../types';

interface HistoryPanelProps {
    disabled: boolean;                                // 生成中は、画面の結果を入れ替えない
    onOpen: (run: PastRun) => Promise<void>;
    onClose: () => void;
}

const when = (epoch: number) =>
    new Date(epoch * 1000).toLocaleString('ja-JP', { year: 'numeric', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });

/** 前に作った曲の一覧。選ぶと、作り直さずに結果の画面を開く。 */
export const HistoryPanel: React.FC<HistoryPanelProps> = ({ disabled, onOpen, onClose }) => {
    const [runs, setRuns] = React.useState<PastRun[] | null>(null);
    const [error, setError] = React.useState<string | null>(null);
    const [opening, setOpening] = React.useState<string | null>(null);

    React.useEffect(() => {
        let alive = true;
        aceStepApi.pastRuns()
            .then(list => { if (alive) setRuns(list); })
            .catch((err: any) => { if (alive) setError(err?.message || '履歴を読み込めませんでした。'); });
        return () => { alive = false; };
    }, []);

    const open = async (run: PastRun) => {
        setOpening(run.taskId);
        await onOpen(run);
        setOpening(null);
        onClose();
    };

    return (
        <section className="rounded-2xl border border-white/10 bg-slate-900/70 p-5 space-y-3">
            <div className="flex items-center justify-between">
                <h2 className="flex items-center gap-2 text-sm font-black text-slate-200">
                    <History className="w-4 h-4 text-indigo-400" /> 前に作った曲
                </h2>
                <button onClick={onClose} aria-label="履歴を閉じる" className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5">
                    <X className="w-4 h-4" />
                </button>
            </div>
            {disabled && <p className="text-xs text-amber-300">生成が終わると開けます。</p>}
            {error && <p className="text-xs text-red-400">{error}</p>}
            {!runs && !error && <p className="flex items-center gap-2 text-xs text-slate-400"><Loader2 className="w-3.5 h-3.5 animate-spin" /> 読み込み中</p>}
            {runs?.length === 0 && <p className="text-xs text-slate-400">まだありません。</p>}
            {runs && runs.length > 0 && (
                <ul className="max-h-96 overflow-y-auto divide-y divide-white/5">
                    {runs.map(run => (
                        <li key={run.taskId}>
                            <button
                                onClick={() => open(run)}
                                disabled={disabled || opening !== null}
                                className="w-full text-left px-2 py-2.5 flex items-center gap-3 rounded-lg hover:bg-white/5 disabled:opacity-50 disabled:cursor-not-allowed"
                            >
                                {opening === run.taskId
                                    ? <Loader2 className="w-4 h-4 text-indigo-400 animate-spin flex-shrink-0" />
                                    : run.kind === 'overlay'
                                        ? <Mic className="w-4 h-4 text-emerald-400 flex-shrink-0" />
                                        : <Music2 className="w-4 h-4 text-indigo-400 flex-shrink-0" />}
                                <span className="min-w-0 flex-1">
                                    <span className="block text-xs font-bold text-slate-200 truncate">{run.title}</span>
                                    <span className="block text-[11px] text-slate-400 truncate">{run.detail}</span>
                                </span>
                                <span className="text-[11px] text-slate-400 flex-shrink-0">{when(run.created)}</span>
                            </button>
                        </li>
                    ))}
                </ul>
            )}
        </section>
    );
};
