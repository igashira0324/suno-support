import React, { useState } from 'react';
import { Layers, ChevronDown, ChevronUp, Loader2 } from 'lucide-react';
import { AudioAnalysis, AudioSegment } from '../types';
import { clock } from '../../../clock';

interface AnalysisSectionProps {
    analysis: AudioAnalysis | null;
    error: string | null;
    isAnalyzing: boolean;
    onAnalyze: () => void;
    onSegmentClick: (segment: AudioSegment) => void;
}

export const AnalysisSection: React.FC<AnalysisSectionProps> = ({
    analysis,
    error,
    isAnalyzing,
    onAnalyze,
    onSegmentClick
}) => {
    const [isExpanded, setIsExpanded] = useState(false);

    return (
        <div className="bg-slate-950/50 border border-slate-800 rounded-3xl overflow-hidden">
            <div 
                className="flex items-center justify-between p-6 cursor-pointer hover:bg-slate-900/50 transition-all"
                onClick={() => setIsExpanded(!isExpanded)}
            >
                <div className="flex items-center gap-3">
                    <Layers className="w-5 h-5 text-emerald-400" />
                    <div>
                        <h3 className="text-sm font-bold text-white">Audio Analysis</h3>
                        <p className="text-[10px] text-slate-400 font-black uppercase tracking-widest">BPM, Structure, and Intensity</p>
                    </div>
                </div>
                <div className="flex items-center gap-4">
                    {!analysis && !isAnalyzing && (
                        <button 
                            onClick={(e) => { e.stopPropagation(); setIsExpanded(true); onAnalyze(); }}
                            className="px-4 py-2 bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 rounded-xl text-[10px] font-black uppercase tracking-widest hover:bg-emerald-500/20 transition-all"
                        >
                            Analyze Track
                        </button>
                    )}
                    {isAnalyzing && <Loader2 className="w-5 h-5 text-emerald-400 animate-spin" />}
                    {isExpanded ? <ChevronUp className="w-4 h-4 text-slate-400" /> : <ChevronDown className="w-4 h-4 text-slate-400" />}
                </div>
            </div>

            {error && <p className="px-6 pb-6 text-xs text-rose-400">{error}</p>}

            {isExpanded && analysis && (
                <div className="p-6 pt-0 space-y-6 animate-in slide-in-from-top-2 duration-300">
                    <div className="grid grid-cols-3 gap-4">
                        <div className="bg-slate-900 p-4 rounded-2xl border border-white/5">
                            <span className="text-[10px] font-black text-slate-400 uppercase tracking-widest block mb-1">BPM</span>
                            <span className="text-xl font-bold text-white">{analysis.bpm || '---'}</span>
                        </div>
                        <div className="bg-slate-900 p-4 rounded-2xl border border-white/5">
                            <span className="text-[10px] font-black text-slate-400 uppercase tracking-widest block mb-1">Key</span>
                            <span className="text-xl font-bold text-white">{analysis.key || '---'}</span>
                            {!!analysis.key_changes?.length && (
                                <span className="block text-[10px] text-slate-400 mt-1">
                                    転調 {analysis.key_changes.map(c => `${clock(c.time)} ${c.key}`).join('、')}
                                </span>
                            )}
                        </div>
                        <div className="bg-slate-900 p-4 rounded-2xl border border-white/5">
                            <span className="text-[10px] font-black text-slate-400 uppercase tracking-widest block mb-1">Segments</span>
                            <span className="text-xl font-bold text-white">{analysis.segments?.length || 0}</span>
                        </div>
                    </div>

                    {analysis.segments && !analysis.segments.length && (
                        <p className="text-xs text-slate-400">短い音源のため、区間には分けていません。</p>
                    )}
                    {!!analysis.segments?.length && (
                        <div className="space-y-3">
                            <span className="text-[10px] font-black text-slate-400 uppercase tracking-widest block">Detected Sections</span>
                            <p className="text-[10px] text-slate-400">
                                押すと、その区間を選びます。区切りは小節の頭です。同じ英字の区間は、和音の流れが同じ（繰り返しの）パートです。
                                {analysis.duration && analysis.analyzed && analysis.duration - analysis.analyzed > 1
                                    ? `長い音源のため、先頭の ${Math.round(analysis.analyzed / 60)} 分だけを調べました。` : ''}
                            </p>
                            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                                {analysis.segments.map((seg, i) => (
                                    <button
                                        key={i}
                                        onClick={() => onSegmentClick(seg)}
                                        className="flex items-center justify-between p-3 bg-slate-900 hover:bg-slate-800 border border-white/5 rounded-xl transition-all text-left"
                                    >
                                        <div className="flex-1 min-w-0">
                                            <span className="text-[10px] font-bold text-emerald-400 block">{seg.label}</span>
                                            <span className="text-[10px] text-slate-400 font-mono block">{clock(seg.start)}–{clock(seg.end)}</span>
                                            <span className="block h-1 mt-1.5 rounded-full bg-slate-800" title="音量（いちばん大きい区間を 100% とする）">
                                                <span className="block h-full rounded-full bg-emerald-500/60" style={{ width: `${Math.round(seg.intensity * 100)}%` }} />
                                            </span>
                                        </div>
                                        <span className="ml-3 text-sm font-black text-slate-400">{seg.part}</span>
                                    </button>
                                ))}
                            </div>
                        </div>
                    )}
                </div>
            )}
        </div>
    );
};
