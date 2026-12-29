import React from 'react';
import { ChevronLeft, ChevronRight, Repeat } from 'lucide-react';
import { Desk, DeskBlock, Moves, Take, takeOf } from './moves';
import { inDb } from './TrackRow';

export const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;

const about = (take: Take) => [take.wrong ? `${take.wrong} 文字が違って聞こえる（「${take.heard}」）` : '言葉は、すべて聞き取れる', `音程の外れ ${Math.round(take.off * 100)}%`].join('・');
const button = 'px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40';

interface LineEditorProps {
    desk: Desk;
    moves: Moves;
    track: string;
    block: DeskBlock;
    looping: boolean;
    onPick: (track: string, block: string) => void;
    onBlock: (track: string, block: string, db: number) => void;
    onTake: (line: string, name: string) => void;
    onLoop: () => void;
}

/** 選んだ所: その行だけの音量と、歌い直しの候補。波形をマウスで動かすのと同じことが、ここでもできる。 */
export const LineEditor: React.FC<LineEditorProps> = ({ desk, moves, track, block, looping, onPick, onBlock, onTake, onLoop }) => {
    const at = desk.blocks.indexOf(block), db = moves.blocks[track]?.[block.id] ?? 0;
    const step = (by: number) => { const next = desk.blocks[at + by]; if (next) onPick(track, next.id); };
    const takes = track === 'lead' || track === 'space' ? desk.takes[block.id] ?? [] : [];
    const now = takes.find(x => x.name === takeOf(desk, moves, block.id));
    const tight = [at - 1, at].some(k => desk.edges[k] && desk.edges[k][1] - desk.edges[k][0] < 0.07);       // となりの行とのあいだに、息継ぎの休みがない

    return (
        <section aria-label="選んだ所" className="space-y-2 text-xs">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <span className="flex items-center gap-1">
                    <button type="button" className={button} disabled={at <= 0} onClick={() => step(-1)} aria-label="前の行"><ChevronLeft className="w-3.5 h-3.5" /></button>
                    <button type="button" className={button} disabled={at >= desk.blocks.length - 1} onClick={() => step(1)} aria-label="次の行"><ChevronRight className="w-3.5 h-3.5" /></button>
                </span>
                <span className="min-w-0 max-w-full truncate text-slate-300">
                    <span className="tabular-nums text-slate-400">{clock(block.start)}〜{clock(block.end)}</span>
                    <span className="ml-2">{block.label}</span>
                    {block.text && <span className="ml-1 font-bold text-slate-100">「{block.text}」</span>}
                </span>
                <label className="flex items-center gap-2 text-slate-300">
                    ここの
                    <select value={track} onChange={e => onPick(e.target.value, block.id)} className="bg-slate-900 border border-white/10 rounded px-2 py-1 text-slate-200">
                        {desk.tracks.map(t => <option key={t.key} value={t.key}>{t.name}</option>)}
                    </select>
                </label>
                <label className="flex items-center gap-2 text-slate-300">
                    音量
                    <input type="range" min={desk.least} max={desk.most} step={0.5} value={db} aria-valuetext={inDb(db)} onChange={e => onBlock(track, block.id, Number(e.target.value))} className="w-40 accent-cyan-500" />
                    <span className={`w-14 tabular-nums ${db ? 'text-cyan-300 font-bold' : 'text-slate-500'}`}>{inDb(db)}</span>
                </label>
                <button type="button" className={button} disabled={!db} onClick={() => onBlock(track, block.id, 0)}>0 に戻す</button>
                <button type="button" aria-pressed={looping} onClick={onLoop}
                    className={`flex items-center gap-1.5 px-2 py-1 rounded border ${looping ? 'border-cyan-500 bg-cyan-600 text-white font-bold' : 'border-white/10 text-slate-200 hover:bg-slate-800'}`}>
                    <Repeat className="w-3.5 h-3.5" /> {looping ? '繰り返しています' : 'ここを繰り返し聴く'}
                </button>
            </div>
            {takes.length > 0 && now && (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                    <span className="text-slate-400" title="同じ楽譜で何度か歌わせてあり、AI が点数で、行ごとに 1 つを選んでいます。替えた行の響きは、仕上げるまで、前の歌のものが鳴ります">歌い直しの候補</span>
                    <div role="group" aria-label="歌い直しの候補" className="flex flex-wrap gap-1">
                        {takes.map(x => (
                            <button key={x.name} type="button" aria-pressed={x === now} title={`${x.used ? 'AI が選んだもの。' : ''}${about(x)}`} onClick={() => onTake(block.id, x.name)}
                                className={`px-2 py-1 rounded border tabular-nums ${x === now ? 'border-cyan-400 bg-cyan-600 text-white font-bold' : 'border-white/10 hover:bg-slate-800 ' + (x.wrong ? 'text-slate-500' : 'text-slate-200')}`}>
                                {x.number}{x.used && <span className="ml-1 text-[10px] font-normal">AI</span>}
                            </button>
                        ))}
                    </div>
                    <span className="text-slate-400">{now.number} 番: {about(now)}</span>
                    {tight && <span className="text-slate-500">となりの行と、休みなくつながっています。替えたら、つなぎ目も聴いてください</span>}
                </div>
            )}
        </section>
    );
};
