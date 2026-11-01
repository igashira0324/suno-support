import React from 'react';
import { Activity, Gauge, KeyRound, Timer, Lock } from 'lucide-react';
import { MusicProfile } from '../../types';

interface SongStudioProfileProps {
    profile: MusicProfile | null;
    isAnalyzing: boolean;
    canAnalyze: boolean;
    onAnalyze: () => void;
}

const fmtDuration = (seconds: number | null | undefined): string => {
    if (!seconds) return '—';
    const m = Math.floor(seconds / 60);
    const s = Math.floor(seconds % 60);
    return `${m}:${s.toString().padStart(2, '0')}`;
};

export const SongStudioProfile: React.FC<SongStudioProfileProps> = ({
    profile, isAnalyzing, canAnalyze, onAnalyze,
}) => {
    const items = [
        { icon: <Gauge className="w-4 h-4" />, label: 'BPM', value: profile?.bpm ?? '—' },
        { icon: <KeyRound className="w-4 h-4" />, label: 'KEY', value: profile?.key_scale ?? '—' },
        { icon: <Timer className="w-4 h-4" />, label: 'LENGTH', value: fmtDuration(profile?.duration) },
    ];

    return (
        <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 rounded-2xl p-6 shadow-2xl">
            <div className="flex items-center justify-between mb-4">
                <h2 className="text-xl font-bold text-white flex items-center gap-2">
                    <Activity className="w-5 h-5 text-amber-400" />
                    2. 音楽情報の解析（ロック）
                </h2>
                <button
                    onClick={onAnalyze}
                    disabled={!canAnalyze || isAnalyzing}
                    className="px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 disabled:opacity-40 disabled:cursor-not-allowed text-white text-xs font-bold transition-all flex items-center gap-1.5"
                >
                    {isAnalyzing ? (
                        <>
                            <span className="w-3 h-3 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                            解析中
                        </>
                    ) : (
                        <>
                            <Lock className="w-3.5 h-3.5" />
                            解析する
                        </>
                    )}
                </button>
            </div>
            <p className="text-xs text-slate-500 mb-4">
                解析した BPM / キー / 尺は生成モデルへ渡され、歌声が元インストに追従するようロックされます。
            </p>
            <div className="grid grid-cols-3 gap-3">
                {items.map((item) => (
                    <div key={item.label} className="bg-slate-950/50 border border-white/5 rounded-xl p-3 text-center">
                        <div className="flex items-center justify-center gap-1.5 text-amber-400 mb-1">
                            {item.icon}
                            <span className="text-[10px] font-black tracking-widest">{item.label}</span>
                        </div>
                        <div className="text-white font-mono text-sm truncate">{String(item.value)}</div>
                    </div>
                ))}
            </div>
        </div>
    );
};
