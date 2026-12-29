import React, { useState } from 'react';
import { Loader2, SlidersHorizontal, SquareSlash } from 'lucide-react';
import { Mixer } from '../mixer/Mixer';
import { countOf, Moves, NOTHING } from '../mixer/moves';
import { Opened } from '../mixer/player';
import { MixResult } from '../types';

interface AiMixProps {
    mix: MixResult | null;
    title: string;                                             // ミキサーの見出しに出す、曲の名前
    draftKey: string;                                          // ミキサーの、途中の内容を残しておく名前
    running: { progress: number; stage: string } | null;       // いま、この版を混ぜ直している
    error: string | null;
    disabled: boolean;
    onMix: (moves: Moves, tracks: boolean) => void;
    onDesk: () => Promise<Opened>;
    onCancel: () => void;
    onSeek: (seconds: number) => void;                         // その時刻から、AI ミックスを聴く
}

/** AI ミックス: 歌い直さずに、歌と伴奏の混ぜ方だけを、録音の現場で DAW を使ってする手順で作り直す (research/vocal_add_v4/mix_engineer.py)。手で直すときは、ミキサーを開く。 */
export const AiMix: React.FC<AiMixProps> = ({ mix, title, draftKey, running, error, disabled, onMix, onDesk, onCancel, onSeek }) => {
    const [open, setOpen] = useState(false);
    const count = countOf(mix?.moves ?? NOTHING);              // 起動し直していない古いサーバーは、moves を返さない

    return (
        <section aria-label="AI ミックス" className="p-3 rounded-lg border border-cyan-500/20 bg-cyan-500/5 space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="min-w-0 flex-1 basis-64 text-slate-300 leading-relaxed">
                    <span className="flex items-center gap-1.5 font-bold text-slate-100"><SlidersHorizontal className="w-3.5 h-3.5 text-cyan-400" /> AI ミックス</span>
                    {mix ? '歌と伴奏の混ぜ方を、録音の現場と同じ手順で、1 行ずつ測って決めた仕上げです。もとの仕上げも残してあるので、上のボタンで聴き比べられます。'
                        : 'この曲は、まだもとの仕上げです。歌はそのままで、伴奏との混ぜ方だけを、録音の現場と同じ手順で作り直せます。もとの仕上げも残ります。'}
                </p>
                {!mix && !running && (
                    <button type="button" disabled={disabled} onClick={() => onMix(NOTHING, false)} className="flex-shrink-0 px-3 py-1.5 rounded-lg font-bold bg-cyan-600 text-white disabled:opacity-40">
                        AI ミックスで仕上げる（1〜2 分）
                    </button>
                )}
            </div>

            {running && (
                <div className="flex flex-wrap items-center gap-3">
                    <Loader2 className="w-4 h-4 text-cyan-400 animate-spin flex-shrink-0" aria-hidden />
                    <div className="flex-1 min-w-[12rem] space-y-1">
                        <div role="progressbar" aria-valuenow={running.progress} aria-valuemin={0} aria-valuemax={100} aria-label="AI ミックスの進み具合" className="h-1.5 rounded bg-slate-800 overflow-hidden">
                            <div className="h-full bg-cyan-500 transition-all" style={{ width: `${running.progress}%` }} />
                        </div>
                        <p className="text-slate-400" aria-live="polite">{running.stage}</p>
                    </div>
                    <button type="button" onClick={onCancel} className="flex items-center gap-1.5 px-2 py-1 rounded bg-slate-800 text-slate-300 hover:bg-slate-700"><SquareSlash className="w-3.5 h-3.5" /> 止める</button>
                </div>
            )}
            {error && <p role="alert" className="whitespace-pre-wrap p-2 rounded bg-red-950/40 border border-red-500/40 text-red-200">{error}</p>}
            {mix?.old && <p role="alert" className="text-amber-300">この AI ミックスは、歌を作り直す前のものです。もう一度混ぜ直すと、いまの歌になります。</p>}

            {mix && !running && (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                    {mix.desk && !mix.old ? (
                        <button type="button" onClick={() => setOpen(true)} className="px-3 py-1.5 rounded-lg font-bold bg-cyan-600 text-white">ミキサーを開く</button>
                    ) : (
                        <button type="button" disabled={disabled} onClick={() => onMix(mix.moves, !!mix.tracks)} className="px-3 py-1.5 rounded-lg font-bold bg-cyan-600 text-white disabled:opacity-40">
                            {mix.old ? 'もう一度混ぜ直す（1〜2 分）' : 'ミキサーの準備をする（1〜2 分）'}
                        </button>
                    )}
                    <span className="min-w-0 flex-1 basis-64 text-slate-400 leading-relaxed">
                        歌・コーラス・楽器を、聴きながら 1 つずつ動かせます。気になる行だけ、別の歌い直しに替えることもできます。{count > 0 && <span className="text-cyan-300">いまは {count} か所、手で動かしてあります。</span>}
                    </span>
                </div>
            )}
            {open && mix && <Mixer title={title} draftKey={draftKey} disabled={disabled} load={onDesk} onFinish={moves => onMix(moves, !!mix.tracks)} onClose={() => setOpen(false)} />}

            {mix && (
                <details>
                    <summary className="cursor-pointer text-slate-400 hover:text-slate-200">AI ミックスがしたこと（どこで・何を・なぜ）</summary>
                    <ul className="mt-2 space-y-1.5">
                        {mix.says.map(x => (
                            <li key={x.what} className="leading-relaxed"><span className="font-bold text-slate-200">{x.what}</span><span className="text-slate-300">　{x.did}</span><span className="block text-slate-500">{x.why}</span></li>
                        ))}
                    </ul>
                    {mix.lines.length > 0 && (
                        <>
                            <p className="mt-3 font-bold text-slate-200">1 行ずつ直した所（時刻を押すと、そこから聴けます）</p>
                            <ul className="mt-1 space-y-1">
                                {mix.lines.map(x => (
                                    <li key={x.at} className="flex flex-wrap gap-x-2">
                                        <button type="button" onClick={() => onSeek(x.at)} className="tabular-nums text-cyan-400 underline">{x.clock}</button>
                                        <span className="text-slate-300">{x.text || x.label}</span>
                                        <span className="text-slate-500">{x.why} → {x.did}</span>
                                    </li>
                                ))}
                            </ul>
                        </>
                    )}
                </details>
            )}

            {mix && (mix.tracks ? (
                <p className="text-slate-400 leading-relaxed">DAW 用のトラック: <span className="break-all select-all text-slate-300">{mix.tracks}</span></p>
            ) : (
                <button type="button" disabled={disabled} title="歌・コーラス・楽器ごとの WAV に分けて書き出します。DAW で、全部を 0 秒の位置に並べると、同じ曲になります" onClick={() => onMix(mix.moves, true)}
                    className="px-2 py-1 rounded border border-white/10 text-slate-300 hover:bg-slate-800 disabled:opacity-40">
                    DAW 用に、トラックごとに書き出す（1 GB ほど）
                </button>
            ))}
        </section>
    );
};
