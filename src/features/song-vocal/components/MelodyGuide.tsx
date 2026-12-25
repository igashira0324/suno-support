import React, { useRef, useState } from 'react';
import { Loader2, Music4 } from 'lucide-react';
import { toApiUrl } from '../../../api/client';
import { clock } from '../../../clock';
import { CopyButton } from '../../results/components/sub/CopyButton';
import { MelodyCounts } from '../types';

interface MelodyGuideProps {
    source: File | string | null;                             // 伴奏。替わったら、出してある数は古い
    disabled?: boolean;
    onAsk: () => Promise<MelodyCounts>;
}

const LEAD_SECONDS = 2;             // 押した所の少し前から聴かせる

/** 人や AI に歌詞を頼むときに、そのまま渡せる文 */
const asText = (counts: MelodyCounts) => [
    `1 行 ${counts.bars} 小節（約 ${counts.seconds} 秒）、${counts.bpm} BPM。行ごとの文字の数（かなで数える）:`,
    ...counts.parts.map(part => `${clock(part.start)}〜${clock(part.end)}  ${part.lines.map(line => line.notes).join('・')}`),
].join('\n');

/** 歌詞を書く前の目安。主旋律の音の数を 1 行ぶんずつ並べる。 */
export const MelodyGuide: React.FC<MelodyGuideProps> = ({ source, disabled = false, onAsk }) => {
    const [shown, setShown] = useState<{ counts?: MelodyCounts; error?: string; source: File | string | null } | null>(null);
    const [isBusy, setIsBusy] = useState(false);
    const audio = useRef<HTMLAudioElement>(null);
    const { counts, error } = shown?.source === source ? shown : { counts: undefined, error: undefined };

    const ask = async () => {
        setIsBusy(true);
        setShown(null);
        try {
            setShown({ counts: await onAsk(), source });
        } catch (e) {
            setShown({ error: e instanceof Error ? e.message : String(e), source });
        } finally {
            setIsBusy(false);
        }
    };

    const listen = (start: number) => {
        if (!audio.current) return;
        audio.current.currentTime = Math.max(0, start - LEAD_SECONDS);
        audio.current.play().catch(() => undefined);
    };

    return (
        <div className="space-y-2 text-xs">
            <button type="button" onClick={ask} disabled={disabled || isBusy || !source} title={source ? undefined : '先に伴奏の音源を選んでください'}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                {isBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Music4 className="w-3.5 h-3.5" />}
                {isBusy ? '伴奏と主旋律を読んでいます（初めての曲は 1〜2 分）' : '歌詞を書く前に、1 行に何文字入るかを見る'}
            </button>
            {error && <p role="alert" className="text-rose-300">{error}</p>}
            {counts && (
                <div className="p-3 rounded-lg bg-slate-950/40 border border-white/5 space-y-2">
                    <p className="text-slate-400 leading-relaxed">
                        数字は、1 行ぶん（{counts.bars} 小節、約 {counts.seconds} 秒）に鳴る主旋律の音の数です。かなで数えてこの数の文字を書くと、いちばん旋律に乗ります。
                        小さい数字は、のばす音を割って乗せられる上限です。押すと、その 2 秒前から伴奏が鳴ります。全部の行に歌詞を付けなくてもかまいません。
                    </p>
                    {counts.notice && <p className="text-amber-300 leading-relaxed">{counts.notice}</p>}
                    <audio ref={audio} controls preload="metadata" src={toApiUrl(counts.audio_url)} aria-label="伴奏の試聴" className="w-full h-8" />
                    <ul className="space-y-1">
                        {counts.parts.map(part => (
                            <li key={part.start} className="flex items-start gap-2">
                                <span className="w-20 pt-1 flex-shrink-0 font-mono text-slate-400">{clock(part.start)}〜{clock(part.end)}</span>
                                <span className="flex flex-wrap gap-1">
                                    {part.lines.map(line => (
                                        <button key={line.start} type="button" onClick={() => listen(line.start)} aria-label={`${clock(line.start)} から、${line.notes} 文字。多くても ${line.most} 文字`}
                                            className={`px-2 py-1 rounded font-mono bg-slate-800 hover:bg-slate-700 ${line.notes < 3 ? 'text-slate-500' : 'text-emerald-300 font-bold'}`}>
                                            {line.notes}{line.most > line.notes && <span className="ml-0.5 text-[10px] font-normal text-slate-400">〜{line.most}</span>}
                                        </button>
                                    ))}
                                </span>
                            </li>
                        ))}
                    </ul>
                    <CopyButton text={asText(counts)} label="この表をコピー（歌詞を頼むときに渡せます）" />
                </div>
            )}
        </div>
    );
};
