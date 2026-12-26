import React, { useState } from 'react';
import { AlertTriangle, Check, Download } from 'lucide-react';
import { toApiUrl } from '../../../api/client';
import DownloadButton from '../../../components/DownloadButton';
import { Singer, SongResult, Version } from '../types';

interface SongResultCardProps {
    result: SongResult;
    made: SongResult[];                 // 同じ曲の、できているもの
    versions: Version[];
    singers: Singer[];
    disabled: boolean;
    onMake: (version: number, chorus: boolean, singer: string) => void;
}

/** できた曲。聴く・保存する・検査の結果を見る・同じ曲を別の版で作る。 */
export const SongResultCard: React.FC<SongResultCardProps> = ({ result, made, versions, singers, disabled, onMake }) => {
    const [part, setPart] = useState<'audio_url' | 'vocals_url'>('audio_url');
    const failed = result.checks.filter(check => !check.ok);
    const missing = (version: number, chorus: boolean, singer = result.singer) => !made.some(r => r.version === version && r.chorus === chorus && r.singer === singer);
    const others = versions.filter(v => missing(v.number, result.chorus));
    const other = missing(result.version, !result.chorus);
    const voices = singers.filter(s => s.ready && missing(result.version, result.chorus, s.key));
    const [voice, setVoice] = useState('');
    const next = voices.find(s => s.key === voice) ?? voices[0];
    const singer = singers.find(s => s.key === result.singer);
    const name = `${result.title}_v${result.version}${result.singer ? `_${result.singer}` : ''}${result.chorus ? '' : '_solo'}`;

    return (
        <article className="p-4 rounded-xl bg-slate-900/60 border border-white/10 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-sm font-bold text-slate-100 min-w-0 truncate">
                    {result.version} 番{result.singer && `・${singer?.name ?? result.singer}`}
                    <span className="ml-2 text-xs font-normal text-slate-400">
                        {versions.find(v => v.number === result.version)?.title}{result.chorus ? '' : '（コーラスなし）'}
                    </span>
                </h4>
                <span className={`flex items-center gap-1 text-xs font-bold ${result.ok ? 'text-emerald-400' : 'text-amber-300'}`}>
                    {result.ok ? <Check className="w-3.5 h-3.5" /> : <AlertTriangle className="w-3.5 h-3.5" />}
                    {result.ok ? '検査はすべて合格' : `確かめてほしい所 ${failed.length} 件`}
                </span>
            </div>

            <div className="flex flex-wrap items-center gap-3">
                <div role="group" aria-label="聴く音" className="flex rounded-lg overflow-hidden border border-white/10">
                    {([['audio_url', '歌入り'], ['vocals_url', '歌だけ']] as const).map(([key, label]) => (
                        <button key={key} type="button" aria-pressed={part === key} onClick={() => setPart(key)}
                            className={`px-3 py-1.5 text-xs font-bold ${part === key ? 'bg-cyan-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-slate-200'}`}>
                            {label}
                        </button>
                    ))}
                </div>
                <audio controls preload="none" src={`${toApiUrl(result[part])}?t=${Math.round(result.made_at)}`} aria-label={`${result.title} を聴く`} className="h-9 flex-1 min-w-[16rem]" />
            </div>

            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
                <DownloadButton url={result.audio_url} filename={`${name}.mp3`} className="flex items-center gap-1 text-cyan-400"><Download className="w-3 h-3" /> MP3</DownloadButton>
                {result.wav_url && <DownloadButton url={result.wav_url} filename={`${name}.wav`} className="flex items-center gap-1 text-cyan-400"><Download className="w-3 h-3" /> WAV</DownloadButton>}
                <DownloadButton url={result.vocals_url} filename={`${name}_vocals.mp3`} className="flex items-center gap-1 text-cyan-400"><Download className="w-3 h-3" /> 歌だけ (MP3)</DownloadButton>
                {(others.length > 0 || other) && (
                    <span className="ml-auto flex flex-wrap items-center gap-2 text-slate-400">
                        同じ曲を
                        {others.map(v => (
                            <button key={v.number} type="button" disabled={disabled} title={v.about} onClick={() => onMake(v.number, result.chorus, result.singer)}
                                className="px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                                {v.number} 番でも作る
                            </button>
                        ))}
                        {other && (
                            <button type="button" disabled={disabled} onClick={() => onMake(result.version, !result.chorus, result.singer)}
                                className="px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                                {result.chorus ? 'コーラスなしで作る' : 'コーラスを付けて作る'}
                            </button>
                        )}
                    </span>
                )}
            </div>

            {next && (
                <div className="flex flex-wrap items-center justify-end gap-2 text-xs text-slate-400">
                    <label className="flex items-center gap-2">
                        歌声を替える
                        <select value={next.key} disabled={disabled} onChange={e => setVoice(e.target.value)} className="bg-slate-900 border border-white/10 rounded px-2 py-1 text-slate-200">
                            {voices.map(s => <option key={s.key} value={s.key}>{s.name}</option>)}
                        </select>
                    </label>
                    <button type="button" disabled={disabled} onClick={() => onMake(result.version, result.chorus, next.key)}
                        className="px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                        この声で作る
                    </button>
                </div>
            )}

            {singer?.credit && <p className="text-[11px] text-slate-400">公開するときの表記: {singer.credit}</p>}

            <details className="text-xs" open={!result.ok}>
                <summary className="cursor-pointer text-slate-400 hover:text-slate-200">検査の結果（{result.checks.length} 項目）</summary>
                <ul className="mt-2 space-y-1.5">
                    {result.checks.map(check => (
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
