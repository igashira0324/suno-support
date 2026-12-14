import React from 'react';
import { Loader2, Mic2 } from 'lucide-react';
import { aceStepApi } from '../api/aceStepApi';
import { toApiUrl } from '../../../api/client';

interface ResingState {
    status: 'none' | 'queued' | 'running' | 'completed' | 'error';
    progress?: number;
    stage?: string;
    error?: string;
    result?: {
        mix_url: string;
        mix_wav_url: string;
        vocal_url: string;
        voice: string;
        credit: string;
        info: { phrases: number; notes: number; overall_gain_db: number; processing_time: number };
        warnings: string[];
    };
}

const busy = (s: ResingState | null) => s?.status === 'queued' || s?.status === 'running';

/**
 * 歌付与の「歌い直し」。採用テイクの旋律と間合いを借りて、歌声合成の音源が歌詞どおりに歌う。
 * 生成モデルの歌が歌詞を歌い落とすときに使う。GPU は使わない（数分かかる）。
 */
export const ResingPanel: React.FC<{ taskId: string }> = ({ taskId }) => {
    const [state, setState] = React.useState<ResingState | null>(null);
    const [error, setError] = React.useState<string | null>(null);

    React.useEffect(() => {
        let alive = true;
        setState(null);
        setError(null);
        aceStepApi.getOverlayResing(taskId).then(s => { if (alive) setState(s); }).catch(() => undefined);
        return () => { alive = false; };
    }, [taskId]);

    React.useEffect(() => {
        if (!busy(state)) return;
        let alive = true;
        const timer = setInterval(() => {
            aceStepApi.getOverlayResing(taskId)
                .then(s => { if (alive) setState(s); })
                .catch((err: any) => { if (alive) setError(err?.message || '進行状況を取得できませんでした。'); });
        }, 2000);
        return () => { alive = false; clearInterval(timer); };
    }, [taskId, state?.status]);

    const start = async () => {
        setError(null);
        try {
            setState(await aceStepApi.startOverlayResing(taskId));
        } catch (err: any) {
            setError(err?.message || '歌い直しを始められませんでした。');
        }
    };

    const result = state?.status === 'completed' ? state.result : undefined;

    return (
        <div className="rounded-xl border border-sky-500/20 bg-sky-500/5 p-3 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-sky-300">
                    <Mic2 className="w-4 h-4" />
                    <span className="text-[11px] font-black">歌詞どおりに歌い直す（歌声合成）</span>
                </div>
                <button
                    onClick={start}
                    disabled={busy(state)}
                    className="flex items-center gap-1 px-3 py-1 rounded-lg bg-sky-700 text-[10px] font-bold text-white hover:bg-sky-600 disabled:opacity-40 disabled:cursor-not-allowed transition-all"
                >
                    {busy(state) && <Loader2 className="w-3 h-3 animate-spin" />}
                    {busy(state) ? `${state?.stage ?? '処理中'}（${state?.progress ?? 0}%）` : result ? 'もう一度歌い直す' : '歌い直す'}
                </button>
            </div>
            <p className="text-[10px] text-slate-400 leading-relaxed">
                いま選んでいるテイクから旋律と間合いだけを借り、歌声合成の音源が歌詞を一音ずつ歌います。
                歌詞の歌い落としが無くなる代わりに、声は音源の声になります。GPU は使わず、1 曲で数分かかります。
                元のミックスはそのまま残ります。テイクを差し替えたあとは、もう一度歌い直してください。
            </p>
            {result && (
                <div className="space-y-2">
                    <audio controls preload="none" className="w-full h-8" src={toApiUrl(result.mix_url)} />
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-slate-300">
                        <a className="underline hover:text-white" href={toApiUrl(result.mix_wav_url)} download>ミックス (WAV)</a>
                        <a className="underline hover:text-white" href={toApiUrl(result.vocal_url)} download>歌だけ (WAV)</a>
                        <span>{result.info.phrases} フレーズ・{result.info.notes} 音</span>
                        <span>全体の音量 <span className="font-mono">{result.info.overall_gain_db} dB</span></span>
                        <span className="text-slate-500">{Math.round(result.info.processing_time)} 秒</span>
                    </div>
                    <p className="text-[10px] text-amber-300">
                        公開するときはクレジットを表記してください: 「{result.credit}」
                    </p>
                    {result.warnings.map((w, i) => <p key={i} className="text-[10px] text-amber-400">{w}</p>)}
                </div>
            )}
            {state?.status === 'error' && <p className="text-[10px] text-red-400">{state.error}</p>}
            {error && <p className="text-[10px] text-red-400">{error}</p>}
        </div>
    );
};
