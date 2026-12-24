import React from 'react';
import { Mic, Lock, ShieldCheck, SlidersHorizontal } from 'lucide-react';

const PILLARS: { icon: React.ReactNode; label: string }[] = [
    { icon: <Lock className="w-3.5 h-3.5" />, label: 'テンポ / キー / 尺をロック' },
    { icon: <ShieldCheck className="w-3.5 h-3.5" />, label: '元インストを無改変で保持' },
    { icon: <SlidersHorizontal className="w-3.5 h-3.5" />, label: '参照声で声質変換 (Seed-VC)' },
];

export const SongStudioHeader: React.FC = () => {
    return (
        <div className="text-center mb-12 space-y-4">
            <div className="inline-flex items-center justify-center p-3 bg-amber-500/10 rounded-2xl mb-4 ring-1 ring-amber-500/30">
                <Mic className="w-8 h-8 text-amber-400" />
            </div>
            <h1 className="text-5xl leading-tight font-extrabold bg-gradient-to-br from-white via-amber-100 to-amber-400 bg-clip-text text-transparent tracking-tight">
                Song Studio
            </h1>
            <p className="text-lg text-slate-400 max-w-2xl mx-auto leading-relaxed">
                手持ちのインストを<strong className="text-amber-300">一切改変せず</strong>、テンポ・キー・尺を解析してロックした
                AI ボーカルを生成・ミックスします。
            </p>
            <div className="flex flex-wrap items-center justify-center gap-2 pt-2">
                {PILLARS.map((p) => (
                    <span
                        key={p.label}
                        className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-amber-500/10 border border-amber-500/20 text-amber-200 text-xs font-bold"
                    >
                        {p.icon}
                        {p.label}
                    </span>
                ))}
            </div>
        </div>
    );
};
