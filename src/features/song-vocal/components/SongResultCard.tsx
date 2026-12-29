import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Check, Download } from 'lucide-react';
import { toApiUrl } from '../../../api/client';
import DownloadButton from '../../../components/DownloadButton';
import { Moves } from '../mixer/moves';
import { Opened } from '../mixer/player';
import { Band, Kind, readBand, Singer, SongResult, Version } from '../types';
import { AiMix } from './AiMix';
import { ScoreEdit } from './ScoreEdit';

interface SongResultCardProps {
    result: SongResult;
    made: SongResult[];                 // 同じ曲の、できているもの
    versions: Version[];
    singers: Singer[];
    bands: Band[];
    disabled: boolean;
    mixing: { progress: number; stage: string } | null;         // この版を、いま混ぜ直している
    mixError: string | null;
    onMake: (kind: Kind) => void;
    onMix: (kind: Kind, moves: Moves, tracks: boolean) => void;
    onDesk: (kind: Kind) => Promise<Opened>;                    // ミキサーを開く
    onCancel: () => void;
    score?: { open: () => Promise<void>; reset: () => Promise<void> };      // 楽譜を OpenUtau で開く・はじめの楽譜に戻す。OpenUtau が入っていないときは、無い
    onSing: (kind: Kind, first: boolean) => void;               // OpenUtau で直した楽譜 (first なら、はじめの楽譜) で歌い直す
}

/** できた曲。聴く・保存する・検査の結果を見る・同じ曲を別の版で作る。 */
export const SongResultCard: React.FC<SongResultCardProps> = ({ result, made, versions, singers, bands, disabled, mixing, mixError, onMake, onMix, onDesk, onCancel, score, onSing }) => {
    const [part, setPart] = useState<'audio_url' | 'vocals_url'>('audio_url');
    const [mixed, setMixed] = useState(!result.mix?.old);       // AI ミックス (標準の仕上げ) のほうを聴く。まだ無い曲では、もとの仕上げ
    const shown = mixed && result.mix ? result.mix : result;
    const failed = shown.checks.filter(check => !check.ok);

    // 聴く音を替えても、同じ所から続ける (聴き比べのため)
    const player = useRef<HTMLAudioElement>(null);
    const resume = useRef<{ at: number; playing: boolean } | null>(null);
    const [touched, setTouched] = useState(false);              // 一度でも鳴らした。それまでは、音を読み込まない
    const source = `${toApiUrl(shown[part])}?t=${Math.round(shown.made_at)}`;
    const swap = (change: () => void) => {
        const now = player.current;
        if (now && touched) resume.current = { at: now.currentTime, playing: !now.paused };
        change();
    };
    const goOn = () => {
        const now = player.current, from = resume.current;
        if (!now || !from) return;
        resume.current = null;
        now.currentTime = from.at;
        if (from.playing) void now.play();
    };
    const listenFrom = (seconds: number) => {                   // AI ミックスを、その時刻から
        setTouched(true);
        resume.current = { at: Math.max(0, seconds - 0.5), playing: true };
        if (mixed) goOn(); else setMixed(true);
    };
    const heard = useRef(result.mix?.made_at);
    useEffect(() => {                                           // 混ぜ直しが終わったら、そちらに切り替える。歌だけが新しくなったら、新しい歌のほうに
        if (result.mix && result.mix.made_at !== heard.current) setMixed(true);
        else if (result.mix?.old) setMixed(false);
        heard.current = result.mix?.made_at;
    }, [result.mix?.made_at, result.mix?.old]);                 // eslint-disable-line react-hooks/exhaustive-deps
    const kindWith = (change: Partial<Kind>): Kind => ({ version: result.version, chorus: result.chorus, singer: result.singer, band: result.band, ...change });
    const missing = (change: Partial<Kind>) => {
        const want = kindWith(change);
        return !made.some(r => r.version === want.version && r.chorus === want.chorus && r.singer === want.singer && r.band === want.band);
    };
    const others = versions.filter(v => missing({ version: v.number }));
    const other = missing({ chorus: !result.chorus });
    const voices = singers.filter(s => s.ready && missing({ singer: s.key }));
    const [voice, setVoice] = useState('');
    const next = voices.find(s => s.key === voice) ?? voices[0];
    // 同じ編成でも、演奏は 1 回ごとに違う。まだ作っていない番号の演奏を、選択肢に足す
    const { style, own } = readBand(result.band);
    const turn = 1 + Math.max(0, ...made.map(r => readBand(r.band)).filter(r => r.style === style).map(r => r.turn));
    const again = style && turn <= 9 ? [{ key: `${style}${turn}`, name: `${bands.find(b => b.key === style)?.name ?? style}（別の演奏）` }] : [];
    const backings = [...again, ...bands.filter(b => missing({ band: b.key }))];
    const [backing, setBacking] = useState('');
    const nextBand = backings.find(b => b.key === backing) ?? backings[0];
    const withOwn = own ? result.band.replace('_own', '') : `${result.band}_own`;      // 同じ演奏で、元の演奏を重ねるかどうかだけを替えたもの
    const singer = singers.find(s => s.key === result.singer);
    const name = `${result.title}_v${result.version}${result.singer ? `_${result.singer}` : ''}${result.chorus ? '' : '_solo'}${result.band ? `_${result.band}` : ''}${shown === result ? '' : '_ai'}`;

    return (
        <article className="p-4 rounded-xl bg-slate-900/60 border border-white/10 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-sm font-bold text-slate-100 min-w-0 truncate">
                    {result.version} 番{result.singer && `・${singer?.name ?? result.singer}`}{result.band && `・伴奏は${result.band_name}`}
                    <span className="ml-2 text-xs font-normal text-slate-400">
                        {versions.find(v => v.number === result.version)?.title}{result.chorus ? '' : '（コーラスなし）'}
                    </span>
                </h4>
                <span className={`flex items-center gap-1 text-xs font-bold ${shown.ok ? 'text-emerald-400' : 'text-amber-300'}`}>
                    {shown.ok ? <Check className="w-3.5 h-3.5" /> : <AlertTriangle className="w-3.5 h-3.5" />}
                    {shown.ok ? '検査はすべて合格' : `確かめてほしい所 ${failed.length} 件`}
                </span>
            </div>

            <div className="flex flex-wrap items-center gap-3">
                {result.mix && (
                    <div role="group" aria-label="仕上げ" className="flex rounded-lg overflow-hidden border border-white/10">
                        {([[true, 'AI ミックス'], [false, 'もとの仕上げ']] as const).map(([value, label]) => (
                            <button key={label} type="button" aria-pressed={mixed === value} title="鳴らしたまま切り替えると、同じ所から聴き比べられます" onClick={() => mixed !== value && swap(() => setMixed(value))}
                                className={`px-3 py-1.5 text-xs font-bold ${mixed === value ? 'bg-cyan-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-slate-200'}`}>
                                {label}
                            </button>
                        ))}
                    </div>
                )}
                <div role="group" aria-label="聴く音" className="flex rounded-lg overflow-hidden border border-white/10">
                    {([['audio_url', '歌入り'], ['vocals_url', '歌だけ']] as const).map(([key, label]) => (
                        <button key={key} type="button" aria-pressed={part === key} onClick={() => part !== key && swap(() => setPart(key))}
                            className={`px-3 py-1.5 text-xs font-bold ${part === key ? 'bg-cyan-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-slate-200'}`}>
                            {label}
                        </button>
                    ))}
                </div>
                <audio ref={player} controls preload={touched ? 'metadata' : 'none'} src={source} onPlay={() => setTouched(true)} onLoadedMetadata={goOn}
                    aria-label={`${result.title} を聴く`} className="h-9 flex-1 min-w-[16rem]" />
            </div>

            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
                <DownloadButton url={shown.audio_url} filename={`${name}.mp3`} className="flex items-center gap-1 text-cyan-400"><Download className="w-3 h-3" /> MP3</DownloadButton>
                {shown.wav_url && <DownloadButton url={shown.wav_url} filename={`${name}.wav`} className="flex items-center gap-1 text-cyan-400"><Download className="w-3 h-3" /> WAV</DownloadButton>}
                <DownloadButton url={shown.vocals_url} filename={`${name}_vocals.mp3`} className="flex items-center gap-1 text-cyan-400"><Download className="w-3 h-3" /> 歌だけ (MP3)</DownloadButton>
                {(others.length > 0 || other || (result.band && missing({ band: withOwn }))) && (
                    <span className="ml-auto flex flex-wrap items-center gap-2 text-slate-400">
                        同じ曲を
                        {others.map(v => (
                            <button key={v.number} type="button" disabled={disabled} title={v.about} onClick={() => onMake(kindWith({ version: v.number }))}
                                className="px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                                {v.number} 番でも作る
                            </button>
                        ))}
                        {other && (
                            <button type="button" disabled={disabled} onClick={() => onMake(kindWith({ chorus: !result.chorus }))}
                                className="px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                                {result.chorus ? 'コーラスなしで作る' : 'コーラスを付けて作る'}
                            </button>
                        )}
                        {result.band && missing({ band: withOwn }) && (
                            <button type="button" disabled={disabled} title="同じ演奏を使うので、2 分ほどでできます" onClick={() => onMake(kindWith({ band: withOwn }))}
                                className="px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                                {own ? '元の演奏を外して作る' : '元の演奏も重ねて作る'}
                            </button>
                        )}
                    </span>
                )}
            </div>

            {!result.band && (
                <AiMix mix={result.mix ?? null} title={`${result.title}・${result.version} 番${result.singer && `・${singer?.name ?? result.singer}`}`} draftKey={`mixer/${result.song}/${result.version}-${result.chorus}-${result.singer}`}
                    running={mixing} error={mixError} disabled={disabled} onCancel={onCancel} onSeek={listenFrom} onMix={(moves, tracks) => onMix(kindWith({}), moves, tracks)}
                    onDesk={() => { player.current?.pause(); return onDesk(kindWith({})); }} />
            )}
            {!result.band && score && <ScoreEdit score={result.score ?? null} disabled={disabled} onOpen={score.open} onReset={score.reset} onSing={first => onSing(kindWith({}), first)} />}

            {(next || nextBand) && (
                <div className="flex flex-wrap items-center justify-end gap-x-5 gap-y-2 text-xs text-slate-400">
                    {nextBand && (
                        <span className="flex flex-wrap items-center gap-2">
                            <label className="flex items-center gap-2">
                                伴奏を替える
                                <select value={nextBand.key} disabled={disabled} onChange={e => setBacking(e.target.value)} className="bg-slate-900 border border-white/10 rounded px-2 py-1 text-slate-200">
                                    {backings.map(b => <option key={b.key} value={b.key}>{b.name}</option>)}
                                </select>
                            </label>
                            <button type="button" disabled={disabled} onClick={() => onMake(kindWith({ band: nextBand.key }))}
                                className="px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                                この伴奏で作る
                            </button>
                        </span>
                    )}
                    {next && (
                        <span className="flex flex-wrap items-center gap-2">
                            <label className="flex items-center gap-2">
                                歌声を替える
                                <select value={next.key} disabled={disabled} onChange={e => setVoice(e.target.value)} className="bg-slate-900 border border-white/10 rounded px-2 py-1 text-slate-200">
                                    {voices.map(s => <option key={s.key} value={s.key}>{s.name}</option>)}
                                </select>
                            </label>
                            <button type="button" disabled={disabled} onClick={() => onMake(kindWith({ singer: next.key }))}
                                className="px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                                この声で作る
                            </button>
                        </span>
                    )}
                </div>
            )}

            {result.credit && <p className="text-[11px] text-slate-400">公開するときの表記: {result.credit}</p>}

            <details className="text-xs" open={!shown.ok}>
                <summary className="cursor-pointer text-slate-400 hover:text-slate-200">検査の結果（{shown.checks.length} 項目）</summary>
                <ul className="mt-2 space-y-1.5">
                    {shown.checks.map(check => (
                        <li key={check.key} className="flex gap-2">
                            {check.ok ? <Check className="w-3.5 h-3.5 mt-0.5 flex-shrink-0 text-emerald-400" aria-label="合格" />
                                : <AlertTriangle className="w-3.5 h-3.5 mt-0.5 flex-shrink-0 text-amber-300" aria-label="要確認" />}
                            <span className="min-w-0">
                                <span className="text-slate-200 font-bold">{check.title}</span>
                                <span className="text-slate-400">　{check.said}</span>
                                {!check.ok && check.where.map(where => <span key={where} className="block text-amber-200/80 break-words">{where}</span>)}
                                {!check.ok && check.fix && <span className="block text-slate-400">直し方: {check.fix}</span>}
                            </span>
                        </li>
                    ))}
                </ul>
                <p className="mt-2 text-slate-500">検査は、これまでに分かった失敗の形を探すものです。良し悪しは、聴いて決めてください。</p>
            </details>
        </article>
    );
};
