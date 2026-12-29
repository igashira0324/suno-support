import React, { useState } from 'react';
import { Loader2, Play } from 'lucide-react';
import { clock } from '../../../clock';
import { Hold } from '../types';

const SEEMS = {
    one: '測ると、音と音のあいだは途切れていません。のばした 1 つの音の見込みです。',
    many: '測ると、音と音のあいだが途切れています。打ち直しているか、別の楽器が刻んでいる見込みです。',
};

interface HoldChoiceProps {
    hold: Hold;
    disabled?: boolean;
    onListen: (start: number) => void;
    onChange: (on: boolean) => Promise<void>;                 // 読み方を替えて、確かめ直す
}

/** 同じ高さの短い音が続く主旋律を、1 つの長い音として読むか。キックのたびに音が引っ込む曲では、のばした音が細切れに読まれる。耳で決めてもらう。 */
export const HoldChoice: React.FC<HoldChoiceProps> = ({ hold, disabled = false, onListen, onChange }) => {
    const [isBusy, setIsBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const change = async () => {
        setIsBusy(true);
        setError(null);
        try {
            await onChange(!hold.on);
        } catch (e) {
            setError(e instanceof Error ? e.message : String(e));
        } finally {
            setIsBusy(false);
        }
    };

    return (
        <div className="p-2 rounded-lg border border-amber-500/30 bg-amber-500/5 space-y-1.5 text-[11px] text-slate-200 leading-relaxed">
            {hold.on ? <p>同じ高さの短い音の続きを、1 つの長い音にまとめて読んでいます。</p> : (
                <>
                    {hold.seems && <p className="text-amber-100">{SEEMS[hold.seems]}耳で確かめてから決めてください。</p>}
                    <p>時刻を押して聴いてください。旋律の楽器が「ター」と音をのばしていれば、まとめます。「タタタタ」と打ち直していれば、このままで大丈夫です。</p>
                    <div className="flex flex-wrap gap-1">
                        {hold.at.map(at => (
                            <button key={at} type="button" onClick={() => onListen(at)} aria-label={`${clock(at)} の 2 秒前から聴く`}
                                className="flex items-center gap-1 px-1.5 py-1 rounded bg-slate-800 hover:bg-slate-700 font-mono text-emerald-300">
                                <Play className="w-2.5 h-2.5" />{clock(at)}
                            </button>
                        ))}
                    </div>
                </>
            )}
            <button type="button" onClick={change} disabled={disabled || isBusy}
                className="flex items-center gap-1.5 px-2 py-1 rounded border border-amber-500/40 text-amber-200 hover:bg-amber-900/40 disabled:opacity-40">
                {isBusy && <Loader2 className="w-3 h-3 animate-spin" />}
                {hold.on ? 'もとの採譜に戻す' : '長い音にまとめて、確かめ直す'}
            </button>
            {error && <p role="alert" className="text-rose-300">{error}</p>}
        </div>
    );
};
