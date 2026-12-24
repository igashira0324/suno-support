import React from 'react';
import { Check, Music, Download, AlertTriangle } from 'lucide-react';
import WaveformPlayer from '../../../../components/WaveformPlayer';
import DownloadButton from '../../../../components/DownloadButton';
import { toApiUrl } from '../../../../api/client';
import { OverlayResult } from '../../types';
import { minutesAndSeconds } from '../../../../clock';

interface SongStudioResultsProps {
    result: OverlayResult | null;
}

export const SongStudioResults: React.FC<SongStudioResultsProps> = ({ result }) => {
    if (!result) return null;

    const mixUrl = result.merged_url ? toApiUrl(result.merged_url) : null;
    const wavUrl = result.merged_wav_url ? toApiUrl(result.merged_wav_url) : null;
    const warnings = result.warnings || [];

    return (
        <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 rounded-2xl p-6 shadow-2xl animate-in fade-in slide-in-from-bottom-4">
            <div className="flex items-center gap-2 text-emerald-400 mb-1">
                <Check className="w-5 h-5" />
                <h3 className="text-lg font-bold">生成が完了しました！</h3>
            </div>
            <p className="text-xs text-slate-400 mb-4">
                {result.processing_time ? `処理時間 ${minutesAndSeconds(result.processing_time)} / ` : ''}
                {result.voice_conversion_applied ? '声質変換あり' : '声質変換なし（AI の歌声のまま）'}
            </p>

            {mixUrl && (
                <div className="space-y-2">
                    <div className="flex justify-between items-center text-sm">
                        <span className="text-emerald-300 font-medium flex items-center gap-2">
                            <Music className="w-4 h-4" />
                            最終ミックス（元インスト + AI ボーカル）
                        </span>
                        <DownloadButton
                            url={mixUrl}
                            filename="歌付与ミックス.mp3"
                            className="text-emerald-400 hover:text-emerald-300 underline decoration-emerald-400/30 underline-offset-4"
                        >
                            ダウンロード
                        </DownloadButton>
                    </div>
                    <div className="bg-slate-950/50 rounded-xl p-4 border border-emerald-500/20 shadow-[0_0_30px_rgba(16,185,129,0.05)]">
                        <WaveformPlayer src={mixUrl} theme="emerald" subtitle="Final Mix (mp3)" />
                    </div>
                </div>
            )}

            {wavUrl && (
                <DownloadButton
                    url={wavUrl}
                    filename="歌付与ミックス.wav"
                    className="mt-3 inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-white transition-colors"
                >
                    <Download className="w-3.5 h-3.5" />
                    ロスレス (WAV) をダウンロード
                </DownloadButton>
            )}

            {warnings.length > 0 && (
                <div className="mt-5 p-4 bg-amber-500/10 border border-amber-500/20 rounded-xl space-y-2">
                    <div className="flex items-center gap-2 text-amber-300 text-xs font-bold">
                        <AlertTriangle className="w-4 h-4" />
                        注意
                    </div>
                    {warnings.map((w, i) => (
                        <p key={i} className="text-xs text-amber-200/80 leading-relaxed">{w}</p>
                    ))}
                </div>
            )}
        </div>
    );
};
