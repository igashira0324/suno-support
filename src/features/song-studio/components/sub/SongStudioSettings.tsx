import React from 'react';
import { FileAudio, Wand2, Languages, Sliders, Mic } from 'lucide-react';
import NumberField from '../../../../components/NumberField';
import { PlacementPanel } from '../../../acestep/components/PlacementPanel';
import { OverlayPlan } from '../../../acestep/types';

interface SongStudioSettingsProps {
    instrumental: File | null;
    prompt: string;
    lyrics: string;
    language: string;
    takes: number;
    vocalLevelDb: number;
    master: boolean;
    inferenceSteps: number;
    useVoiceConversion: boolean;
    vcDiffusionSteps: number;
    vcPitchShift: number;
    hasReference: boolean;
    isProcessing: boolean;
    isExtractingLyrics: boolean;
    onPromptChange: (v: string) => void;
    onLyricsChange: (v: string) => void;
    onLanguageChange: (v: string) => void;
    onTakesChange: (v: number) => void;
    onVocalLevelChange: (v: number) => void;
    onMasterChange: (v: boolean) => void;
    onInferenceStepsChange: (v: number) => void;
    onUseVoiceConversionChange: (v: boolean) => void;
    onVcDiffusionStepsChange: (v: number) => void;
    onVcPitchShiftChange: (v: number) => void;
    onExtractLyrics: () => void;
    onPlan: (lyrics: string) => Promise<OverlayPlan>;
}

const LANGUAGES = [
    { id: 'ja', label: '日本語' },
    { id: 'en', label: 'English' },
    { id: 'zh', label: '中文' },
    { id: 'ko', label: '한국어' },
];

const cardClass = 'bg-slate-900/50 backdrop-blur-xl border border-white/10 rounded-2xl p-6 shadow-2xl';

const ParamSlider: React.FC<{
    label: string; value: number; min: number; max: number; step: number;
    disabled?: boolean; hint?: string; onChange: (v: number) => void;
}> = ({ label, value, min, max, step, disabled, hint, onChange }) => (
    <div>
        <div className="flex items-center justify-between mb-1.5">
            <label className="text-xs font-bold text-slate-400">{label}</label>
            <span className="text-xs font-mono text-amber-300">{value}</span>
        </div>
        <input
            type="range" min={min} max={max} step={step} value={value} disabled={disabled}
            onChange={e => onChange(parseFloat(e.target.value))}
            className="w-full accent-amber-500 disabled:opacity-50"
        />
        {hint && <p className="text-[10px] text-slate-400 mt-1">{hint}</p>}
    </div>
);

const Toggle: React.FC<{
    label: string; checked: boolean; disabled?: boolean; hint?: string; onChange: (v: boolean) => void;
}> = ({ label, checked, disabled, hint, onChange }) => (
    <div>
        <div className="flex items-center justify-between">
            <label className="text-xs font-bold text-slate-400">{label}</label>
            <button
                type="button"
                onClick={() => onChange(!checked)}
                disabled={disabled}
                className={`w-11 h-6 rounded-full transition-colors relative shrink-0 ${checked ? 'bg-amber-500' : 'bg-slate-700'} ${disabled ? 'opacity-50 cursor-not-allowed' : ''}`}
            >
                <span className={`absolute top-0.5 w-5 h-5 bg-white rounded-full transition-all ${checked ? 'left-[22px]' : 'left-0.5'}`} />
            </button>
        </div>
        {hint && <p className="text-[10px] text-slate-400 mt-1">{hint}</p>}
    </div>
);

export const SongStudioSettings: React.FC<SongStudioSettingsProps> = ({
    instrumental, prompt, lyrics, language, takes, vocalLevelDb, master, inferenceSteps,
    useVoiceConversion, vcDiffusionSteps, vcPitchShift, hasReference,
    isProcessing, isExtractingLyrics,
    onPromptChange, onLyricsChange, onLanguageChange,
    onTakesChange, onVocalLevelChange, onMasterChange, onInferenceStepsChange,
    onUseVoiceConversionChange, onVcDiffusionStepsChange, onVcPitchShiftChange,
    onExtractLyrics, onPlan,
}) => {
    return (
        <div className="space-y-6">
            {/* 3. 歌詞 & 歌唱スタイル */}
            <div className={cardClass}>
                <h2 className="text-xl font-bold text-white mb-4 flex items-center gap-2">
                    <FileAudio className="w-5 h-5 text-amber-400" />
                    3. 歌詞 & 歌唱スタイル
                </h2>

                <label className="block text-xs font-bold text-slate-400 mb-1">歌唱スタイル / 声質キャプション</label>
                <textarea
                    value={prompt}
                    onChange={e => onPromptChange(e.target.value)}
                    disabled={isProcessing}
                    placeholder="例: Japanese, bright crystal female vocal, pop, emotional melody"
                    className="w-full h-20 bg-slate-950/50 border border-slate-700 rounded-xl p-3 text-white text-sm focus:outline-none focus:ring-2 focus:ring-amber-500/50 focus:border-amber-500 transition-all resize-none"
                />

                <div className="mt-4 flex items-center justify-between">
                    <label className="text-xs font-bold text-slate-400 flex items-center gap-1.5">
                        <Languages className="w-3.5 h-3.5" />
                        歌唱言語
                    </label>
                    <div className="flex gap-2">
                        {LANGUAGES.map(l => (
                            <button
                                key={l.id}
                                onClick={() => onLanguageChange(l.id)}
                                disabled={isProcessing}
                                className={`px-3 py-1 rounded-lg text-xs font-bold transition-all ${
                                    language === l.id
                                        ? 'bg-amber-500/20 border border-amber-500 text-amber-200'
                                        : 'bg-slate-950/50 border border-white/5 text-slate-400 hover:border-amber-500/30'
                                }`}
                            >
                                {l.label}
                            </button>
                        ))}
                    </div>
                </div>

                <div className="mt-4 flex items-center justify-between">
                    <label className="text-xs font-bold text-slate-400">歌詞</label>
                    <button
                        onClick={onExtractLyrics}
                        disabled={isProcessing || isExtractingLyrics}
                        className="text-xs text-amber-400 hover:text-amber-300 disabled:opacity-40 flex items-center gap-1.5"
                    >
                        {isExtractingLyrics ? (
                            <>
                                <span className="w-3 h-3 border-2 border-amber-400/30 border-t-amber-400 rounded-full animate-spin" />
                                抽出中...
                            </>
                        ) : (
                            <>
                                <Wand2 className="w-3.5 h-3.5" />
                                歌入りの音源から聞き取る
                            </>
                        )}
                    </button>
                </div>
                <textarea
                    value={lyrics}
                    onChange={e => onLyricsChange(e.target.value)}
                    disabled={isProcessing}
                    placeholder="[Verse]&#10;ここに歌詞を入力してください..."
                    className="w-full h-40 bg-slate-950/50 border border-slate-700 rounded-xl p-4 text-white focus:outline-none focus:ring-2 focus:ring-amber-500/50 focus:border-amber-500 transition-all resize-none font-mono text-sm leading-relaxed"
                />
                <div className="mt-3">
                    <PlacementPanel source={instrumental} lyrics={lyrics} disabled={isProcessing} onPlan={onPlan} onLyrics={onLyricsChange} />
                </div>
            </div>

            {/* 4. ミックス & 生成パラメータ */}
            <div className={cardClass}>
                <h2 className="text-xl font-bold text-white mb-5 flex items-center gap-2">
                    <Sliders className="w-5 h-5 text-amber-400" />
                    4. ミックス & 生成パラメータ
                </h2>
                <div className="space-y-5">
                    <ParamSlider
                        label="テイク数 (Takes)"
                        value={takes} min={1} max={8} step={1}
                        disabled={isProcessing} onChange={onTakesChange}
                        hint="歌詞のセクション（[Verse] [Chorus] など）ごとに曲を区切り、区間ごとにこの数ずつ作って、歌詞をいちばん歌えているテイクをつなぎます。歌えていない区間は最大 16 テイクまで作り直すので、3 分の曲で数十分かかります"
                    />
                    <ParamSlider
                        label="歌声の音量 (dB)"
                        value={vocalLevelDb} min={-6} max={9} step={1}
                        disabled={isProcessing} onChange={onVocalLevelChange}
                        hint="伴奏に対する歌の大きさ（標準は 3 dB）。伴奏の厚い所では自動で少し上げ、薄い所では下げます"
                    />
                    <div>
                        <div className="flex items-center justify-between">
                            <label className="text-xs font-bold text-slate-400">生成ステップ数</label>
                            <NumberField
                                min={16} max={100} step={1} value={inferenceSteps} disabled={isProcessing}
                                onCommit={v => onInferenceStepsChange(Math.round(v ?? 32))}
                                className="w-24 bg-slate-950/50 border border-slate-700 rounded-lg px-3 py-1.5 text-xs font-mono text-white focus:outline-none focus:border-amber-500/60"
                            />
                        </div>
                        <p className="text-[10px] text-slate-400 mt-1">32 が標準です。増やすとその分だけ時間がかかります。</p>
                    </div>
                    <Toggle
                        label="マスタリング (matchering)"
                        checked={master} disabled={isProcessing} onChange={onMasterChange}
                        hint="参照がボーカル無しになるため既定は OFF を推奨"
                    />
                </div>
            </div>

            {/* 5. 声質変換 */}
            <div className={cardClass}>
                <h2 className="text-xl font-bold text-white mb-5 flex items-center gap-2">
                    <Mic className="w-5 h-5 text-amber-400" />
                    5. 声質変換 (Seed-VC)
                </h2>
                <Toggle
                    label="声質変換を有効化"
                    checked={useVoiceConversion} disabled={isProcessing} onChange={onUseVoiceConversionChange}
                    hint={hasReference ? '参照声の声質に差し替えます (メロディは保持)' : '参照声をアップロードすると自動で ON になります'}
                />
                {useVoiceConversion && (
                    <div className="mt-5 space-y-5">
                        <ParamSlider
                            label="拡散ステップ数" value={vcDiffusionSteps} min={10} max={100} step={5}
                            disabled={isProcessing} onChange={onVcDiffusionStepsChange}
                        />
                        <ParamSlider
                            label="ピッチシフト (半音)" value={vcPitchShift} min={-12} max={12} step={1}
                            disabled={isProcessing} onChange={onVcPitchShiftChange}
                        />
                    </div>
                )}
            </div>
        </div>
    );
};
