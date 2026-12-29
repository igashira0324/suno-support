import React, { useRef, useState } from 'react';
import { ListMusic, Loader2, Play } from 'lucide-react';
import { toApiUrl } from '../../../api/client';
import { clock } from '../../../clock';
import { withStart } from '../sectionTimes';
import { OverlayPlan } from '../types';

interface PlacementPanelProps {
    source: File | string | null;                             // 伴奏 (ファイルか URL)。替わったら、出してある位置は古い
    lyrics: string;
    repeatChorus?: boolean;
    disabled?: boolean;
    waitNote?: string;                                        // 調べているあいだの説明
    onPlan: (lyrics: string) => Promise<OverlayPlan>;
    onLyrics: (lyrics: string) => void;
    extra?: (plan: OverlayPlan, listen: (start: number) => void, again: () => Promise<void>) => React.ReactNode;      // 知らせの下に出すもの。again = 確かめ直す
}

const LEAD_SECONDS = 2;             // 歌い出しの少し前から聴かせる

/** 歌付与を始める前に、歌詞のセクションを歌う位置を確かめて直す。直した位置は歌詞のタグに書くので、そのまま生成に使われる。 */
export const PlacementPanel: React.FC<PlacementPanelProps> = ({
    source, lyrics, repeatChorus = true, disabled = false, waitNote = '伴奏を読んでいます（初めての曲は 20 秒ほど）', onPlan, onLyrics, extra,
}) => {
    const [shown, setShown] = useState<{ plan: OverlayPlan; lyrics: string; source: File | string | null; repeatChorus: boolean } | null>(null);
    const [isBusy, setIsBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const audioRef = useRef<HTMLAudioElement>(null);
    const latest = useRef(lyrics);
    latest.current = lyrics;

    const isStale = !!shown && (shown.lyrics !== lyrics || shown.source !== source || shown.repeatChorus !== repeatChorus);
    const isLocked = isBusy || disabled;
    const readings = new Map(shown?.plan.sections.flatMap(section => section.readings ?? []).map(row => [row.line, row.kana]));       // くり返すサビは 1 回だけ
    const literal = new Map(shown?.plan.sections.flatMap(section => section.literal ?? []).map(row => [row.line, row.better]));

    const ask = async (text: string): Promise<OverlayPlan | null> => {
        setIsBusy(true);
        setError(null);
        try {
            return await onPlan(text);
        } catch (err: any) {
            setError(err?.message || '位置を調べられませんでした。');
            return null;
        } finally {
            setIsBusy(false);
        }
    };

    const show = (plan: OverlayPlan, text: string) => setShown({ plan, lyrics: text, source, repeatChorus });

    const check = async () => {
        const plan = await ask(lyrics);
        if (plan) show(plan, lyrics);
    };

    const listen = (start: number) => {
        const audio = audioRef.current;
        if (!audio) return;
        audio.currentTime = Math.max(0, start - LEAD_SECONDS);
        audio.play().catch(() => undefined);
    };

    /** row 行目のタグのセクションを、この時刻から歌わせる (null なら自動に戻す)。ほかの歌詞が収まらなくなる時刻は使わない。 */
    const move = async (row: number, seconds: number | null) => {
        if (!shown) return;
        const moved = withStart(lyrics, row, seconds);
        const plan = await ask(moved);
        if (!plan) return;
        const unused = (p: OverlayPlan) => p.sections.filter(section => section.ignored).length;
        if (latest.current !== lyrics) {
            setError('確かめている間に歌詞が変わったので、位置は変えていません。');
        } else if (unused(plan) > unused(shown.plan) || (shown.plan.placement === 'map' && plan.placement !== 'map')) {
            setError('その時刻にすると、前後の歌詞が曲に収まりません。位置は変えていません。');
        } else {
            onLyrics(moved);
            show(plan, moved);
        }
    };

    return (
        <div className="space-y-2">
            <button
                type="button"
                onClick={check}
                disabled={isLocked || !source || !lyrics.trim()}
                title={!source ? '先に伴奏の音源を選んでください' : !lyrics.trim() ? '先に歌詞を入れてください' : undefined}
                className="w-full px-2 py-2 rounded-lg text-[10px] font-bold border border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20 transition-all flex items-center justify-center gap-1.5 disabled:opacity-50 disabled:cursor-not-allowed"
            >
                {isBusy ? <Loader2 className="w-3 h-3 animate-spin" /> : <ListMusic className="w-3 h-3" />}
                {isBusy ? waitNote : shown ? 'もう一度、歌う位置を確かめる' : '始める前に、歌う位置を確かめる'}
            </button>
            {error && <p role="alert" className="text-[10px] text-rose-300">{error}</p>}
            {shown && (
                <div className="p-2 rounded-lg bg-slate-950/40 border border-white/5 space-y-2">
                    <p className="text-[10px] text-slate-400 leading-relaxed">
                        {isStale ? '歌詞・音源・設定が変わりました。もう一度確かめてください。'
                            : shown.plan.placement === 'map'
                                ? `曲の構成${shown.plan.tuned ? 'と主旋律' : ''}に合わせて置きました${shown.plan.bpm ? `（${shown.plan.bpm} BPM）` : ''}。時刻を押すと、その 2 秒前から伴奏が鳴ります。ずれている行は、正しい所まで再生して「ここから歌う」を押すと、いちばん近い小節に直ります。ほかの行は自動で置き直します。`
                                : '曲の構成に合わせて置けなかったので（小節を読み取れない曲か、指定した時刻の間に歌詞が収まりません）、歌詞の量から割り振った仮の位置です。生成のときに下歌を作って置き直します。「ここから歌う」で決めた行は、その時刻から歌います。'}
                    </p>
                    {shown.plan.notice && <p className="text-[10px] text-amber-300 leading-relaxed">{shown.plan.notice}</p>}
                    {!isStale && extra?.(shown.plan, listen, check)}
                    {shown.plan.tuned === false && (
                        <p className="text-[10px] text-amber-300 leading-relaxed">主旋律はまだ見ていません（GPU をほかの作業が使っているか、主旋律を読み取れない曲です）。作るときに主旋律も見て、指定のない行の位置を決め直すことがあります。</p>
                    )}
                    <audio ref={audioRef} controls preload="metadata" src={toApiUrl(shown.plan.audio_url)} aria-label="伴奏の試聴" className="w-full h-8" />
                    <ul className={`space-y-1 ${isStale ? 'opacity-40' : ''}`}>
                        {shown.plan.sections.map((section, i) => (
                            <li key={i} className="flex items-center gap-2 text-[10px]">
                                <button
                                    type="button"
                                    onClick={() => listen(section.start)}
                                    aria-label={`${section.label} の歌い出しを聴く`}
                                    className="flex items-center gap-1 px-1.5 py-1 rounded bg-slate-800 hover:bg-slate-700 font-mono text-emerald-300 flex-shrink-0"
                                >
                                    <Play className="w-2.5 h-2.5" />{clock(section.start)}
                                </button>
                                <span className="min-w-0 flex-1">
                                    <span className="block text-slate-200 font-bold truncate">
                                        {section.label}{section.times > 1 && `（${section.times} 回）`}
                                        <span className="ml-1 font-normal text-slate-400">〜{clock(section.end)}</span>
                                    </span>
                                    <span className="block text-slate-400 truncate">{section.first_line}</span>
                                    {section.ignored && <span className="block text-amber-300">指定した時刻は前後の順番に合わないので、使っていません。</span>}
                                    {section.unfit?.map((row, k) => (
                                        <span key={k} className="block text-amber-300">
                                            {row.morae > row.most ? '文字が多く、早口になりそうです' : '文字が少なく、間延びしそうです'}: 「{row.line}」{row.morae} 文字（主旋律の音は {row.least}〜{row.most}）
                                        </span>
                                    ))}
                                </span>
                                {section.row !== null && !isStale && (
                                    <span className="flex flex-col items-end gap-0.5 flex-shrink-0">
                                        <button
                                            type="button"
                                            disabled={isLocked}
                                            onClick={() => move(section.row!, audioRef.current?.currentTime ?? 0)}
                                            aria-label={`${section.label} を、いま再生している所から歌う`}
                                            className="px-1.5 py-1 rounded border border-white/10 text-slate-300 hover:bg-slate-800 disabled:opacity-50"
                                        >
                                            ここから歌う
                                        </button>
                                        {(section.timed || section.ignored) && (
                                            <button
                                                type="button"
                                                disabled={isLocked}
                                                onClick={() => move(section.row!, null)}
                                                aria-label={`${section.label} の位置を自動に戻す`}
                                                className="text-amber-300 hover:underline disabled:opacity-50"
                                            >
                                                {section.timed ? '指定中・自動に戻す' : '指定を消す'}
                                            </button>
                                        )}
                                    </span>
                                )}
                            </li>
                        ))}
                    </ul>
                    {literal.size > 0 && (
                        <div className={`text-[10px] text-amber-300 ${isStale ? 'opacity-40' : ''}`}>
                            <p>かなだけの行は、書いたとおりに歌います。助詞の「は・へ」は「わ・え」と書くか、漢字を混ぜてください。</p>
                            <ul>
                                {[...literal].map(([line, better]) => <li key={line}>「{line}」→「{better}」</li>)}
                            </ul>
                        </div>
                    )}
                    {readings.size > 0 && (
                        <details className={`text-[10px] ${isStale ? 'opacity-40' : ''}`}>
                            <summary className="cursor-pointer font-bold text-emerald-300 hover:underline">漢字の読みを確かめる（{readings.size} 行）</summary>
                            <p className="mt-1 text-slate-400">このとおりに歌います（助詞の「は・へ・を」は、歌うときの音で「わ・え・お」と出ます）。違う読みになった言葉は、歌詞にかなで書いてください。</p>
                            <ul className="mt-1 sm:columns-2">
                                {[...readings].map(([line, kana]) => (
                                    <li key={line} className="pb-1 break-inside-avoid">
                                        <span className="block text-slate-200">{line}</span>
                                        <span className="block text-slate-400">{kana}</span>
                                    </li>
                                ))}
                            </ul>
                        </details>
                    )}
                </div>
            )}
        </div>
    );
};
