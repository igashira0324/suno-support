import React from 'react';
import { CheckCircle2, ListMusic, Loader2 } from 'lucide-react';
import { OverlayResult, OverlaySection, OverlayTake } from '../types';
import { overlayResultOf } from '../overlayResult';
import { aceStepApi } from '../api/aceStepApi';
import { ResingPanel } from './ResingPanel';
import { clock } from '../../../clock';

interface OverlayTakesPanelProps {
    result: OverlayResult;
    isSelecting: boolean;
    onSelect: (take: number) => void;
}

const percent = (value: number | null | undefined) => (value === null || value === undefined ? '—' : `${Math.round(value * 100)}%`);

const note = (take: OverlayTake): string => {
    if (take.flags.includes('no_vocal')) return '歌が入っていない';
    if (take.flags.includes('barely_sung')) return 'ほとんど歌っていない';
    if (take.flags.includes('accompaniment')) return '伴奏も鳴らしている';
    if (take.flags.includes('cut_end')) return '区間の終わりで歌が切れる';
    if (take.flags.includes('cut_start')) return '区間の頭で歌が切れる';
    if (take.flags.includes('extra_words')) return '歌詞に無い言葉が多い';
    return '';
};

const TakeRow: React.FC<{ take: OverlayTake; isSelecting: boolean; onSelect: (take: number) => void }> = ({ take, isSelecting, onSelect }) => (
    <div className={`rounded-xl border p-3 space-y-2 ${take.selected ? 'border-emerald-500/40 bg-emerald-500/5' : 'border-white/5 bg-slate-950/50'}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-slate-300">
                <span className="font-black text-slate-100">テイク {take.take}</span>
                <span>歌詞の一致 <span className="font-mono text-emerald-300">{percent(take.lyric_coverage)}</span></span>
                {take.matched_lines !== null && take.total_lines !== null && (
                    <span>{take.total_lines} 行中 <span className="font-mono text-emerald-300">{take.matched_lines}</span> 行</span>
                )}
                <span>歌っている時間 <span className="font-mono">{percent(take.sung_fraction)}</span></span>
                {take.anchor && <span className="text-sky-300">基準の声</span>}
                {take.guide && <span className="text-slate-400">下歌から</span>}
                {take.with_previous && <span className="text-slate-400">前の区間とつなげて生成</span>}
                {!take.anchor && take.voice_similarity !== null && take.voice_similarity !== undefined && (
                    <span>基準の声との近さ <span className={`font-mono ${take.voice_similarity < 0.9 ? 'text-amber-400' : ''}`}>{percent(take.voice_similarity)}</span></span>
                )}
                {note(take) && <span className="text-amber-400">{note(take)}</span>}
                <span className="text-slate-400 font-mono">seed {take.seed}</span>
            </div>
            {take.selected ? (
                <span className="flex items-center gap-1 text-[10px] font-bold text-emerald-400">
                    <CheckCircle2 className="w-3 h-3" /> ミックスに使用中
                </span>
            ) : !take.vocal_url ? (
                <span className="text-[10px] text-slate-400">音声は残していません</span>
            ) : (
                <button
                    onClick={() => onSelect(take.take)}
                    disabled={isSelecting}
                    className="flex items-center gap-1 px-3 py-1 rounded-lg bg-slate-800 text-[10px] font-bold text-slate-200 hover:bg-emerald-600 hover:text-white disabled:opacity-40 disabled:cursor-not-allowed transition-all"
                >
                    {isSelecting && <Loader2 className="w-3 h-3 animate-spin" />}
                    このテイクでミックスし直す
                </button>
            )}
        </div>
        {take.vocal_url && <audio controls preload="none" className="w-full h-8" src={take.vocal_url} />}
        {take.heard && (
            <p className="text-[9px] text-slate-400 leading-relaxed break-all">聞き取り: {take.heard}</p>
        )}
    </div>
);

const SectionBlock: React.FC<{
    section: OverlaySection; takes: OverlayTake[]; isSelecting: boolean; onSelect: (take: number) => void;
}> = ({ section, takes, isSelecting, onSelect }) => {
    const weak = section.matched_lines !== null && section.total_lines !== null && section.matched_lines * 2 < section.total_lines;
    return (
        <details className="rounded-xl border border-white/5 bg-slate-950/30" open={weak}>
            <summary className="cursor-pointer px-3 py-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-slate-300">
                <span className="font-black text-slate-100">区間 {section.section}　{section.label}</span>
                <span className="font-mono text-slate-400">{clock(section.start)}–{clock(section.end)}</span>
                {section.total_lines !== null && (
                    <span>{section.total_lines} 行中 <span className={`font-mono ${weak ? 'text-amber-400' : 'text-emerald-300'}`}>{section.matched_lines ?? 0}</span> 行</span>
                )}
                {section.in_key !== null && section.in_key !== undefined && (
                    <span>調に合う音 <span className="font-mono">{percent(section.in_key)}</span></span>
                )}
                <span className="text-slate-400">{takes.length} テイク</span>
            </summary>
            <div className="p-2 space-y-2">
                {takes.map(take => <TakeRow key={take.take} take={take} isSelecting={isSelecting} onSelect={onSelect} />)}
            </div>
        </details>
    );
};

/** 歌付与で作った全テイクの採点と歌声。自動で選ばれたもの以外にも差し替えられる。 */
export const OverlayTakesPanel: React.FC<OverlayTakesPanelProps> = ({ result, isSelecting, onSelect }) => {
    const byScore = (a: OverlayTake, b: OverlayTake) => Number(b.selected) - Number(a.selected) || b.score - a.score;
    const sections = result.mode === 'sections' ? result.sections : null;

    return (
        <section className="rounded-2xl border border-emerald-500/15 bg-slate-900/70 p-5 space-y-3">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-emerald-400">
                <ListMusic className="w-4 h-4" />
                <h3 className="text-[11px] font-black uppercase tracking-widest">
                    {sections ? `区間ごとのテイク（${sections.length} 区間・${result.takes.length} 本）` : `テイク一覧（${result.takes.length} 本）`}
                </h3>
                {sections && result.totalLines !== null && result.totalLines > 0 && (
                    <span className="text-[10px] text-slate-300">歌詞 {result.totalLines} 行中 <span className="font-mono text-emerald-300">{result.matchedLines ?? 0}</span> 行を認識</span>
                )}
            </div>
            <p className="text-[10px] text-slate-400 leading-relaxed">
                歌詞の一致は、歌声を自動で書き起こして歌詞と比べた目安です。声の好みは測っていないので、歌声を聴いて別のテイクに差し替えられます（作り直しはしません）。
                {sections && '区間ごとに差し替えられます（音声は区間ごとに上位 4 本だけ残します）。認識できた行が半分に満たない区間は開いて表示しています。'}
                {sections && (result.sectionPlacement === 'map' ? '区間の位置は、曲の構成（小節・和音・盛り上がり）に合わせました。'
                    : result.sectionPlacement === 'guide' ? '区間の位置は、曲全体を一度に歌わせた下歌から決めました。'
                    : '区間の位置は、歌詞の量から割り振りました。')}
                {sections && 'ずれている場合は、設定の「始める前に、歌う位置を確かめる」で直してから作り直せます。'}
            </p>

            <ResingPanel taskId={result.taskId} selectedTakes={result.takes.filter(t => t.selected).map(t => t.take).join()} />

            <div className="space-y-2">
                {sections
                    ? sections.map(section => (
                        <SectionBlock
                            key={section.section}
                            section={section}
                            takes={result.takes.filter(t => t.section === section.section).sort(byScore)}
                            isSelecting={isSelecting}
                            onSelect={onSelect}
                        />
                    ))
                    : [...result.takes].sort((a, b) => b.score - a.score).map(take => (
                        <TakeRow key={take.take} take={take} isSelecting={isSelecting} onSelect={onSelect} />
                    ))}
            </div>
        </section>
    );
};

/** サーバーの result をそのまま受け取り、差し替えまで自分で行う版 (Song Studio 用)。 */
export const OverlayTakesSwitcher: React.FC<{ taskId: string | null; result: any; onResult: (result: any) => void }> = ({ taskId, result, onResult }) => {
    const [isSelecting, setIsSelecting] = React.useState(false);
    const [error, setError] = React.useState<string | null>(null);
    const mapped = taskId ? overlayResultOf(taskId, result) : null;
    if (!mapped || !taskId) return null;

    const select = async (take: number) => {
        if (isSelecting) return;
        setIsSelecting(true);
        setError(null);
        try {
            onResult(await aceStepApi.selectOverlayTake(taskId, take));
        } catch (err: any) {
            setError(err?.message || 'テイクの差し替えに失敗しました。');
        } finally {
            setIsSelecting(false);
        }
    };

    return (
        <div className="space-y-2">
            <OverlayTakesPanel result={mapped} isSelecting={isSelecting} onSelect={select} />
            {error && <p className="text-[10px] text-red-400">{error}</p>}
        </div>
    );
};
