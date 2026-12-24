import React from 'react';
import { Upload, Music, Mic } from 'lucide-react';
import WaveformPlayer from '../../../../components/WaveformPlayer';

interface SongStudioUploadProps {
    instInputRef: React.RefObject<HTMLInputElement | null>;
    refInputRef: React.RefObject<HTMLInputElement | null>;
    instrumentalFile: File | null;
    instrumentalUrl: string | null;
    referenceFile: File | null;
    referenceUrl: string | null;
    useVoiceConversion: boolean;
    isProcessing: boolean;
    onInstrumentalChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
    onReferenceChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
}

const dropClass = (active: boolean) =>
    `border-2 border-dashed rounded-xl p-6 text-center transition-all duration-300 ${
        active
            ? 'border-amber-500/50 bg-amber-500/5'
            : 'border-slate-700 hover:border-amber-500/30 hover:bg-white/5'
    }`;

export const SongStudioUpload: React.FC<SongStudioUploadProps> = ({
    instInputRef, refInputRef,
    instrumentalFile, instrumentalUrl,
    referenceFile, referenceUrl, useVoiceConversion,
    isProcessing, onInstrumentalChange, onReferenceChange,
}) => {
    return (
        <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 rounded-2xl p-6 shadow-2xl">
            <h2 className="text-xl font-bold text-white mb-6 flex items-center gap-2">
                <Upload className="w-5 h-5 text-amber-400" />
                1. 音源のアップロード
            </h2>

            {/* インスト */}
            <div className={dropClass(!!instrumentalFile)}>
                <input
                    type="file"
                    ref={instInputRef}
                    onChange={onInstrumentalChange}
                    accept="audio/*"
                    className="hidden"
                />
                {instrumentalFile ? (
                    <div className="space-y-3">
                        <div className="w-14 h-14 bg-amber-500/20 rounded-full flex items-center justify-center mx-auto text-amber-400">
                            <Music className="w-7 h-7" />
                        </div>
                        <p className="text-amber-300 font-medium truncate max-w-[260px] mx-auto">{instrumentalFile.name}</p>
                        <button
                            onClick={() => instInputRef.current?.click()}
                            disabled={isProcessing}
                            className="text-sm text-slate-400 hover:text-white underline decoration-dashed underline-offset-4"
                        >
                            インストを選び直す
                        </button>
                    </div>
                ) : (
                    <div className="space-y-3 cursor-pointer" onClick={() => instInputRef.current?.click()}>
                        <div className="w-14 h-14 bg-slate-800 rounded-full flex items-center justify-center mx-auto text-slate-400">
                            <Upload className="w-7 h-7" />
                        </div>
                        <p className="text-slate-200 font-medium">インスト音源をアップロード</p>
                        <p className="text-sm text-slate-400">MP3, WAV, FLAC, M4A に対応</p>
                    </div>
                )}
            </div>

            {instrumentalUrl && (
                <div className="mt-4 p-4 bg-slate-950/50 rounded-xl border border-white/5">
                    <WaveformPlayer src={instrumentalUrl} theme="amber" subtitle="Instrumental" />
                </div>
            )}

            {/* 参照声 (Seed-VC 声質変換) */}
            <div className="mt-6">
                <h3 className="text-sm font-bold text-slate-300 mb-3 flex items-center gap-2">
                    <Mic className="w-4 h-4 text-amber-400" />
                    参照声
                    <span className="text-[10px] font-normal text-slate-400">任意 / 声質変換 (Seed-VC)</span>
                </h3>
                <div className={dropClass(!!referenceFile)}>
                    <input
                        type="file"
                        ref={refInputRef}
                        onChange={onReferenceChange}
                        accept="audio/*"
                        className="hidden"
                    />
                    {referenceFile ? (
                        <div className="space-y-3">
                            <div className="w-12 h-12 bg-amber-500/20 rounded-full flex items-center justify-center mx-auto text-amber-400">
                                <Mic className="w-6 h-6" />
                            </div>
                            <p className="text-amber-300 font-medium truncate max-w-[260px] mx-auto">{referenceFile.name}</p>
                            <button
                                onClick={() => refInputRef.current?.click()}
                                disabled={isProcessing}
                                className="text-sm text-slate-400 hover:text-white underline decoration-dashed underline-offset-4"
                            >
                                参照声を選び直す
                            </button>
                        </div>
                    ) : (
                        <div className="space-y-3 cursor-pointer" onClick={() => refInputRef.current?.click()}>
                            <div className="w-12 h-12 bg-slate-800 rounded-full flex items-center justify-center mx-auto text-slate-400">
                                <Mic className="w-6 h-6" />
                            </div>
                            <p className="text-slate-300 font-medium">声質の参照音源をアップロード</p>
                            <p className="text-xs text-slate-400">
                                {useVoiceConversion ? '声質変換 ON' : '未指定なら AI の歌声のまま'}
                            </p>
                        </div>
                    )}
                </div>
                {referenceUrl && (
                    <div className="mt-3 p-3 bg-slate-950/50 rounded-xl border border-white/5">
                        <WaveformPlayer src={referenceUrl} theme="amber" subtitle="Reference Voice" />
                    </div>
                )}
            </div>
        </div>
    );
};
