import React from 'react';
import { Download, Loader2, Mic2 } from 'lucide-react';
import { aceStepApi } from '../api/aceStepApi';
import { TaskSnapshot, toApiUrl, watchTask } from '../../../api/client';
import DownloadButton from '../../../components/DownloadButton';
import { clock } from '../../../clock';

interface ResingResult {
    mix_url: string;
    mix_wav_url: string;
    vocal_url: string;
    voice: string;
    credit: string;
    vocal_level_db?: number;
    info: {
        phrases: number;
        notes: number;
        overall_gain_db: number;
        processing_time: number;
        keys?: { start: number; end: number; name: string }[];
    };
    warnings: string[];
}

interface ResingState {
    status: 'none' | 'queued' | 'running' | 'completed' | 'error';
    progress?: number;
    stage?: string;
    error?: string;
    outdated?: 'takes' | 'engine' | null;
    result?: ResingResult;
}

/** 歌っているところで、歌を伴奏よりどれだけ上に置くか (dB)。 */
const LEVELS = [
    { db: 1, label: '控えめ' },
    { db: 3, label: '標準' },
    { db: 5, label: '大きめ' },
    { db: 7, label: 'もっと大きく' },
];

const OUTDATED = {
    takes: 'このあとでテイクを差し替えています。いまのテイクで歌わせるには、もう一度歌い直してください。',
    engine: '歌い方が新しくなりました。歌い直すと、新しい作り方の歌になります。',
};

/**
 * 歌付与の「歌い直し」。採用テイクの旋律と間合いを借りて、歌声合成の音源が歌詞どおりに歌う。
 * 生成モデルの歌が歌詞を歌い落とすときに使う。GPU は使わない（数分かかる）。
 */
export const ResingPanel: React.FC<{ taskId: string; selectedTakes: string }> = ({ taskId, selectedTakes }) => {
    const [state, setState] = React.useState<ResingState | null>(null);
    const [error, setError] = React.useState<string | null>(null);
    const [level, setLevel] = React.useState(3);

    React.useEffect(() => {
        setState(null);
        setError(null);
    }, [taskId]);

    // テイクを差し替えると、前の歌い直しは古くなる。サーバーに確かめ直す
    React.useEffect(() => {
        let alive = true;
        aceStepApi.getOverlayResing(taskId).then((s: ResingState) => {
            if (!alive) return;
            setState(s);
            setLevel(s.result?.vocal_level_db ?? 3);
        }).catch(() => undefined);
        return () => { alive = false; };
    }, [taskId, selectedTakes]);

    const isBusy = state?.status === 'queued' || state?.status === 'running';
    React.useEffect(() => {
        if (!isBusy) return;
        return watchTask(`/acestep/vocals-overlay/${taskId}/resing`, (task: TaskSnapshot) => {
            if (task.status === 'none') setError('サーバーが再起動して、歌い直しが途中で止まりました。もう一度歌い直してください。');
            setState(prev => ({ ...prev, ...task }) as ResingState);
        });
    }, [taskId, isBusy]);

    const start = async (levelDb: number, remix: boolean) => {
        setError(null);
        setLevel(levelDb);
        try {
            const next: ResingState = await aceStepApi.startOverlayResing(taskId, levelDb, remix);
            setState(prev => ({ ...prev, ...next }));          // 前の結果は、終わるまで聴けるように残す
        } catch (err: any) {
            setError(err?.message || '歌い直しを始められませんでした。');
        }
    };

    const result = state?.result;
    const keys = result?.info.keys ?? [];

    return (
        <div className="rounded-xl border border-sky-500/20 bg-sky-500/5 p-3 space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-sky-300">
                    <Mic2 className="w-4 h-4" />
                    <span className="text-[11px] font-black">歌詞どおりに歌い直す（歌声合成）</span>
                </div>
                <button
                    onClick={() => start(level, false)}
                    disabled={isBusy}
                    className="flex items-center gap-1 px-3 py-1 rounded-lg bg-sky-700 text-[11px] font-bold text-white hover:bg-sky-600 disabled:opacity-40 disabled:cursor-not-allowed transition-all"
                >
                    {isBusy && <Loader2 className="w-3 h-3 animate-spin" />}
                    {isBusy ? `${state?.stage ?? '処理中'}（${state?.progress ?? 0}%）` : result ? 'もう一度歌い直す' : '歌い直す'}
                </button>
            </div>
            <p className="text-[10px] text-slate-400 leading-relaxed">
                いま選んでいるテイクから旋律と間合いだけを借り、歌声合成の音源が歌詞を一音ずつ歌います。
                歌詞の歌い落としが無くなる代わりに、声は音源の声になります。GPU は使わず、1 曲で数分かかります。
                元のミックスはそのまま残ります。
            </p>
            {state?.outdated && !isBusy && <p className="text-[11px] text-amber-300">{OUTDATED[state.outdated]}</p>}
            {result && (
                <div className="space-y-2">
                    <audio controls preload="none" className="w-full h-8" src={toApiUrl(result.mix_url)} />
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-slate-300">
                        <DownloadButton url={result.mix_wav_url} filename="歌い直しミックス.wav" className="inline-flex items-center gap-1 underline hover:text-white">
                            <Download className="w-3 h-3" /> ミックス (WAV)
                        </DownloadButton>
                        <DownloadButton url={result.vocal_url} filename="歌い直し_歌だけ.wav" className="inline-flex items-center gap-1 underline hover:text-white">
                            <Download className="w-3 h-3" /> 歌だけ (WAV)
                        </DownloadButton>
                        <span>{result.info.phrases} フレーズ・{result.info.notes} 音</span>
                        {keys.length > 0 && (
                            <span>調 {keys.map((k, i) => `${i > 0 ? `→ ${clock(k.start)} から ` : ''}${k.name}`).join(' ')}</span>
                        )}
                        <span>全体の音量 <span className="font-mono">{result.info.overall_gain_db} dB</span></span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-slate-300">
                        <span>歌の大きさ</span>
                        {LEVELS.map(({ db, label }) => (
                            <button
                                key={db}
                                onClick={() => start(db, true)}
                                disabled={isBusy || !!state?.outdated || result.vocal_level_db === db}
                                title={state?.outdated ? '先に歌い直してください' : `歌を伴奏より ${db} dB 上に置いて重ね直します`}
                                className={`px-2 py-0.5 rounded-md border transition-colors disabled:cursor-not-allowed ${result.vocal_level_db === db
                                    ? 'border-sky-500 bg-sky-600/30 text-sky-200'
                                    : 'border-white/10 bg-slate-900 text-slate-400 hover:text-white disabled:opacity-40'}`}
                            >
                                {label}
                            </button>
                        ))}
                    </div>
                    <p className="text-[10px] text-amber-300">
                        公開するときはクレジットを表記してください: 「{result.credit}」
                    </p>
                    {result.warnings.map((w, i) => <p key={i} className="text-[10px] text-amber-400">{w}</p>)}
                </div>
            )}
            {state?.status === 'error' && <p className="text-[11px] text-red-400">{state.error}</p>}
            {error && <p className="text-[11px] text-red-400">{error}</p>}
        </div>
    );
};
