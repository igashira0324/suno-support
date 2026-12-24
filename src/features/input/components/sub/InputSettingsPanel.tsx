import React from 'react';
import { Sparkles, Mic2, MicOff, Search, Video } from 'lucide-react';
import { GenerationMode } from '../../../../types';

interface InputSettingsPanelProps {
    generationMode: GenerationMode;
    onModeChange: (mode: GenerationMode) => void;
    modelName: string;
    onModelChange: (model: string) => void;
    searchEnabled: boolean;
    onSearchToggle: (enabled: boolean) => void;
    enableVideoAnalysis: boolean;
    onVideoAnalysisToggle: (enabled: boolean) => void;
    lyricsLanguage: string;
    onLyricsLanguageChange: (language: string) => void;
}

const SourceToggle: React.FC<{
    label: string;
    icon: React.ElementType;
    checked: boolean;
    onChange: (checked: boolean) => void;
    hint: string;
}> = ({ label, icon: Icon, checked, onChange, hint }) => (
    <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={`w-full flex items-center justify-between gap-3 p-4 rounded-lg border text-left transition-all ${checked ? 'bg-indigo-950/30 border-indigo-500/50 text-indigo-200' : 'bg-slate-950 border-slate-800 text-slate-400'}`}
    >
        <span className="flex items-center gap-3">
            <Icon className={`w-6 h-6 shrink-0 ${checked ? 'text-indigo-400' : 'text-slate-400'}`} />
            <span>
                <span className="block text-base font-medium">{label}</span>
                <span className="block text-xs text-slate-400 mt-0.5">{hint}</span>
            </span>
        </span>
        <span className={`w-10 h-5 rounded-full relative shrink-0 transition-colors ${checked ? 'bg-indigo-600' : 'bg-slate-800'}`}>
            <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white transition-all ${checked ? 'left-5' : 'left-0.5'}`} />
        </span>
    </button>
);

export const InputSettingsPanel: React.FC<InputSettingsPanelProps> = ({
    generationMode,
    onModeChange,
    modelName,
    onModelChange,
    searchEnabled,
    onSearchToggle,
    enableVideoAnalysis,
    onVideoAnalysisToggle,
    lyricsLanguage,
    onLyricsLanguageChange,
}) => {
    const modeOptions = [
        { value: GenerationMode.AUTO, label: '自動', icon: Sparkles },
        { value: GenerationMode.VOCAL, label: '歌あり', icon: Mic2 },
        { value: GenerationMode.INSTRUMENTAL, label: '歌なし', icon: MicOff },
    ];

    return (
        <div className="space-y-4">
            <div>
                <label className="block text-base font-medium text-slate-300 mb-2">生成モード</label>
                <div className="grid grid-cols-3 gap-1 bg-slate-950 p-1 rounded-lg border border-slate-800">
                    {modeOptions.map((option) => {
                        const Icon = option.icon;
                        const isSelected = generationMode === option.value;
                        return (
                            <button
                                key={option.value}
                                onClick={() => onModeChange(option.value)}
                                className={`flex items-center justify-center gap-1.5 py-2.5 rounded text-sm font-medium transition-all ${isSelected ? 'bg-slate-800 text-indigo-300 shadow-sm ring-1 ring-slate-700' : 'text-slate-400 hover:text-slate-300 hover:bg-slate-900'}`}
                            >
                                <Icon className={`w-4 h-4 ${isSelected ? 'text-indigo-400' : ''}`} />
                                <span>{option.label}</span>
                            </button>
                        );
                    })}
                </div>
            </div>

            <div className="space-y-4">
                <div>
                    <label className="block text-base font-medium text-slate-300 mb-2">AIモデル</label>
                    <select
                        value={modelName}
                        onChange={(e) => onModelChange(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg p-3 text-base text-slate-200 focus:ring-2 focus:ring-indigo-500 outline-none"
                    >
                        <option value="gemini-2.5-flash">Gemini 2.5 Flash (推奨・高速・安定)</option>
                        <option value="gemini-3-flash-preview">Gemini 3 Flash Preview (高速・無料枠制限あり)</option>
                        <option value="gemini-4-hydrogen">Gemini 4 Hydrogen (新世代・無料枠制限あり)</option>
                        <option value="gemini-3.1-pro-preview">Gemini 3.1 Pro Preview (高品質・有料枠が必要)</option>
                    </select>
                </div>

                <SourceToggle
                    label="Google 検索"
                    icon={Search}
                    checked={searchEnabled}
                    onChange={onSearchToggle}
                    hint="曲名や題材を Google で調べてから考えます"
                />
                <SourceToggle
                    label="YouTube の動画解析"
                    icon={Video}
                    checked={enableVideoAnalysis}
                    onChange={onVideoAnalysisToggle}
                    hint="YouTube の URL のとき、題名だけでなく実際の映像と音を Gemini に分析させます（公開動画のみ）"
                />
            </div>

            <div>
                <label className="block text-base font-medium text-slate-300 mb-2">歌詞の言語</label>
                <select
                    value={lyricsLanguage}
                    onChange={(e) => onLyricsLanguageChange(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-3 text-base text-slate-200 focus:ring-2 focus:ring-indigo-500 outline-none"
                >
                    <option value="Japanese">日本語（一部英語混じりOK）</option>
                    <option value="English">すべて英語</option>
                </select>
            </div>
        </div>
    );
};
