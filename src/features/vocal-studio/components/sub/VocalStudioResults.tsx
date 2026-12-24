import React from 'react';
import { AlertTriangle, Check, Mic, Music } from 'lucide-react';
import WaveformPlayer from '../../../../components/WaveformPlayer';
import DownloadButton from '../../../../components/DownloadButton';
import { VocalScoreLine, VocalStudioInfo } from '../../types';

interface VocalStudioResultsProps {
    vocalUrl: string | null;
    mixUrl: string | null;
    mixWavUrl: string | null;
    midiUrl: string | null;
    score: VocalScoreLine[];
    info: VocalStudioInfo | null;
    warnings: string[];
}

const formatTime = (seconds: number) => {
    const minutes = Math.floor(seconds / 60);
    return `${minutes}:${(seconds - minutes * 60).toFixed(1).padStart(4, '0')}`;
};

const linkClass = 'hover:underline underline-offset-4';

export const VocalStudioResults: React.FC<VocalStudioResultsProps> = ({
    vocalUrl,
    mixUrl,
    mixWavUrl,
    midiUrl,
    score,
    info,
    warnings
}) => {
    if (!vocalUrl && !mixUrl) return null;

    const facts = info ? [
        `歌声: ${info.voice}`,
        `旋律: ${info.melody_source === 'vocal' ? '既存の歌' : '楽器の主旋律'}`,
        info.key ? `キー: ${info.key.replace(':', ' ')}` : null,
        `1 行 = ${info.bars_per_line} 小節`,
        `歌えた行: ${info.lines_sung} / ${info.lines_total}`,
        info.octave_shift ? `旋律を ${info.octave_shift > 0 ? '+' : ''}${info.octave_shift} オクターブ移動` : null,
        `処理 ${info.processing_time} 秒`
    ].filter((fact): fact is string => !!fact) : [];

    return (
        <div className="mt-8 space-y-6 pt-8 border-t border-white/10 animate-in fade-in slide-in-from-bottom-4">
            <div className="flex items-center gap-2 text-emerald-400 mb-4">
                <Check className="w-5 h-5" />
                <h3 className="text-xl font-bold">生成が完了しました</h3>
            </div>

            {warnings.length > 0 && (
                <div className="p-4 bg-amber-500/10 border border-amber-500/20 rounded-xl flex items-start gap-3">
                    <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
                    <ul className="text-sm text-amber-200 space-y-1">
                        {warnings.map((warning, index) => (
                            <li key={index}>{warning}</li>
                        ))}
                    </ul>
                </div>
            )}

            {facts.length > 0 && (
                <div className="flex flex-wrap gap-2">
                    {facts.map((fact) => (
                        <span key={fact} className="px-2.5 py-1 rounded-lg bg-slate-800/80 border border-white/5 text-xs text-slate-300">
                            {fact}
                        </span>
                    ))}
                </div>
            )}

            {vocalUrl && (
                <div className="space-y-2">
                    <div className="flex justify-between items-center text-sm">
                        <span className="text-slate-300 font-medium flex items-center gap-2">
                            <Mic className="w-4 h-4 text-purple-400" />
                            生成されたボーカル (Dry)
                        </span>
                        <span className="flex gap-4 text-purple-400">
                            <DownloadButton url={vocalUrl} filename="ボーカル.wav" className={`${linkClass} hover:text-purple-300 decoration-purple-400/30`}>
                                WAV
                            </DownloadButton>
                            {midiUrl && (
                                <DownloadButton url={midiUrl} filename="歌メロ.mid" className={`${linkClass} hover:text-purple-300 decoration-purple-400/30`}>
                                    歌メロ MIDI（歌詞つき）
                                </DownloadButton>
                            )}
                        </span>
                    </div>
                    <div className="bg-slate-950/50 rounded-xl p-4 border border-white/5 shadow-inner">
                        <WaveformPlayer src={vocalUrl} theme="purple" subtitle="Vocal Only" />
                    </div>
                </div>
            )}

            {mixUrl && (
                <div className="space-y-2 pt-4">
                    <div className="flex justify-between items-center text-sm">
                        <span className="text-emerald-300 font-medium flex items-center gap-2">
                            <Music className="w-4 h-4" />
                            最終ミックス (Vocal + Inst)
                        </span>
                        <span className="flex gap-4 text-emerald-400">
                            <DownloadButton url={mixUrl} filename={mixUrl === mixWavUrl ? 'ミックス.wav' : 'ミックス.mp3'} className={`${linkClass} hover:text-emerald-300 decoration-emerald-400/30`}>
                                {mixUrl === mixWavUrl ? 'WAV' : 'MP3'}
                            </DownloadButton>
                            {mixWavUrl && mixWavUrl !== mixUrl && (
                                <DownloadButton url={mixWavUrl} filename="ミックス.wav" className={`${linkClass} hover:text-emerald-300 decoration-emerald-400/30`}>
                                    WAV
                                </DownloadButton>
                            )}
                        </span>
                    </div>
                    <div className="bg-slate-950/50 rounded-xl p-4 border border-emerald-500/20 shadow-[0_0_30px_rgba(16,185,129,0.05)]">
                        <WaveformPlayer src={mixUrl} theme="emerald" subtitle="Final Mix" />
                    </div>
                </div>
            )}

            {score.length > 0 && (
                <details className="bg-slate-950/50 rounded-xl border border-white/5">
                    <summary className="px-4 py-3 text-sm font-medium text-slate-300 cursor-pointer select-none">
                        歌詞の割り当て（{score.length} 行）
                    </summary>
                    <ol className="px-4 pb-4 space-y-1 text-sm">
                        {score.map((line) => (
                            <li key={line.line} className="flex gap-3">
                                <span className="font-mono text-xs text-slate-400 shrink-0 pt-0.5">
                                    {formatTime(line.start)} - {formatTime(line.end)}
                                </span>
                                <span className="text-slate-200">{line.text}</span>
                            </li>
                        ))}
                    </ol>
                </details>
            )}
        </div>
    );
};
