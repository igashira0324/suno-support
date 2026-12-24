import React, { useEffect, useState, useRef } from 'react';
import { 
    Settings, 
    Sliders, 
    Cpu, 
    Zap, 
    Play, 
    Loader2, 
    ChevronDown, 
    ChevronUp, 
    Clock, 
    Globe, 
    Hash, 
    Brain,
    Info,
    Shield,
    Music2,
    Scissors,
    Layers,
    Mic,
    Upload,
    X,
    Wand2
} from 'lucide-react';
import { AceStepState, AceStepTaskType, OverlayPlan } from '../types';
import { PlacementPanel } from './PlacementPanel';
import { BASE_ONLY, MODELS, NEEDS_SOURCE, modeName, withModel } from '../models';
import NumberField from '../../../components/NumberField';
import { isAudioFile } from '../../../audioFile';
import { clock, minutesAndSeconds } from '../../../clock';

interface SettingsSectionProps {
    state: AceStepState;
    setState: React.Dispatch<React.SetStateAction<AceStepState>>;
    onPlan: (lyrics: string) => Promise<OverlayPlan>;
    onGenerate: () => void;
    onCancel: () => void;
}

const MODES: AceStepTaskType[] = ['text2music', 'cover', 'repaint', 'lego', 'vocal_overlay', 'complete'];

const TOGGLE_COLORS = { indigo: 'bg-indigo-600', pink: 'bg-pink-600', rose: 'bg-rose-600', emerald: 'bg-emerald-600' };

const Toggle: React.FC<{ on: boolean; label: string; color: keyof typeof TOGGLE_COLORS; onChange: (on: boolean) => void }> = ({ on, label, color, onChange }) => (
    <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-label={label}
        onClick={() => onChange(!on)}
        className={`w-8 h-4 rounded-full relative transition-colors flex-shrink-0 ${on ? TOGGLE_COLORS[color] : 'bg-slate-700'}`}
    >
        <span className={`absolute top-0.5 w-3 h-3 bg-white rounded-full transition-all ${on ? 'left-[18px]' : 'left-0.5'}`} />
    </button>
);

/** 始めてからの時間 (「3:05」)。1 秒ごとに描き直す。 */
const Elapsed: React.FC<{ since?: number }> = ({ since }) => {
    const [now, setNow] = useState(() => Date.now());
    useEffect(() => {
        const timer = setInterval(() => setNow(Date.now()), 1000);
        return () => clearInterval(timer);
    }, []);
    return <>{clock(since ? (now - since) / 1000 : 0)}</>;
};

export const SettingsSection: React.FC<SettingsSectionProps> = ({ state, setState, onPlan, onGenerate, onCancel }) => {
    const [showAdvanced, setShowAdvanced] = useState(false);
    const [isVcDragOver, setIsVcDragOver] = useState(false);
    const vcFileInputRef = useRef<HTMLInputElement>(null);

    const isOverlay = state.task_type === 'vocal_overlay';
    const isLoaded = (model: string) => !state.loadedModels || state.loadedModels.includes(model);

    const getModeDescription = (mode: string) => {
        switch (mode) {
            case 'text2music': return 'テキストから新規楽曲を生成します。';
            case 'cover': return '既存の曲をベースにカバー版を作成します。';
            case 'repaint': return '曲の特定部分のみを再生成・修正します。';
            case 'lego': return '既存音源に協調する新トラックを追加します。';
            case 'vocal_overlay': return '元の伴奏はそのまま保持し、AI歌唱のみを重ねます。';
            case 'complete': return '単一トラック(歌など)に合う伴奏を作り、元のトラックに重ねます。';
            default: return '';
        }
    };

    return (
        <div className="space-y-4">
            <div className="bg-slate-900/50 rounded-2xl p-5 border border-white/5 space-y-6 backdrop-blur-xl">
                <div className="flex items-center justify-between border-b border-white/5 pb-3">
                    <div className="flex items-center gap-2">
                        <Settings className="w-4 h-4 text-slate-400" />
                        <h3 className="text-xs font-black uppercase tracking-widest text-slate-400">Generation Settings</h3>
                    </div>
                    <div className="group relative">
                        <Info className="w-3.5 h-3.5 text-slate-400 cursor-help hover:text-indigo-400 transition-colors" />
                        <div className="absolute right-0 bottom-full mb-2 w-48 p-2 bg-slate-900 border border-white/10 rounded-lg text-[9px] text-slate-400 invisible group-hover:visible opacity-0 group-hover:opacity-100 transition-all z-10">
                            ACE-Step v1.5の詳細設定を行います。高品質な生成にはSFTモデル+50Steps、高速生成にはTurbo+8Stepsを推奨します。
                        </div>
                    </div>
                </div>

                {/* Task Type */}
                <div className="space-y-3">
                    <div className="flex items-center justify-between">
                        <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Task Mode</label>
                        <span className="text-[9px] text-slate-400 font-medium italic">{getModeDescription(state.task_type)}</span>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                        {MODES.map(mode => (
                            <button
                                key={mode}
                                aria-pressed={state.task_type === mode}
                                onClick={() => setState(prev => ({ ...prev, task_type: mode }))}
                                className={`px-2 py-2.5 rounded-lg text-[10px] font-bold uppercase tracking-wider transition-all border flex flex-col items-center gap-1 ${state.task_type === mode
                                    ? 'bg-indigo-600/20 border-indigo-500 text-indigo-300 shadow-[0_0_15px_rgba(79,70,229,0.1)]'
                                    : 'bg-slate-800/50 border-transparent text-slate-400 hover:bg-slate-800 hover:text-slate-200'}`}
                            >
                                {mode === 'text2music' && <Music2 className="w-3 h-3 opacity-50" />}
                                {mode === 'cover' && <Layers className="w-3 h-3 opacity-50" />}
                                {mode === 'repaint' && <Scissors className="w-3 h-3 opacity-50" />}
                                {mode === 'lego' && <Sliders className="w-3 h-3 opacity-50" />}
                                {mode === 'vocal_overlay' && <Mic className="w-3 h-3 opacity-50" />}
                                {mode === 'complete' && <Layers className="w-3 h-3 opacity-50" />}
                                {modeName(mode)}
                            </button>
                        ))}
                    </div>
                </div>

                {/* Primary Parameters */}
                <div className="space-y-5">
                    {/* Model Selection */}
                    <div className="space-y-2">
                        <div className="flex justify-between items-center">
                            <label className="text-[10px] font-black uppercase tracking-widest text-slate-400 flex items-center gap-1.5">
                                <Cpu className="w-3 h-3 text-indigo-500" /> Model Selection
                            </label>
                        </div>
                        <select
                            value={state.model}
                            onChange={(e) => {
                                const model = e.target.value;
                                setState(prev => withModel(prev, model));
                            }}
                            disabled={BASE_ONLY.includes(state.task_type)}
                            className="w-full bg-slate-950/80 border border-slate-800 rounded-lg px-3 py-2.5 text-[10px] font-bold text-slate-300 focus:outline-none focus:ring-1 focus:ring-indigo-500/50 transition-all disabled:opacity-55 disabled:cursor-not-allowed"
                        >
                            {MODELS.map(({ id, label }) => (
                                <option key={id} value={id} disabled={!isLoaded(id)}>{label}{isLoaded(id) ? '' : '（読み込まれていません）'}</option>
                            ))}
                        </select>
                        {!isLoaded(state.model) ? (
                            <p className="text-[10px] text-amber-400 font-bold bg-amber-500/10 border border-amber-500/20 p-2 rounded-lg leading-relaxed">
                                {BASE_ONLY.includes(state.task_type)
                                    ? `${modeName(state.task_type)}には Base モデルが要ります。いまの ACE-Step は読み込んでいないので、アプリを閉じて run_base.bat で起動し直してください。`
                                    : 'いまの ACE-Step はこのモデルを読み込んでいません。別のモデルを選んでください。'}
                            </p>
                        ) : BASE_ONLY.includes(state.task_type) && (
                            <p className="text-[10px] text-slate-400 italic px-1">{modeName(state.task_type)}は Base モデルで動きます（ほかのモデルは選べません）。</p>
                        )}
                    </div>

                    {/* Inference Steps */}
                    <div className="space-y-2">
                        <div className="flex justify-between items-center">
                            <label className="text-[10px] font-black uppercase tracking-widest text-slate-400 flex items-center gap-1.5">
                                <Zap className="w-3 h-3 text-amber-500" /> Inference Steps
                            </label>
                            <span className="text-[10px] font-mono font-bold text-indigo-400 bg-indigo-500/10 px-1.5 py-0.5 rounded">{state.inference_steps}</span>
                        </div>
                        <input
                            type="range"
                            min="1"
                            max="100"
                            value={state.inference_steps}
                            onChange={(e) => setState(prev => ({ ...prev, inference_steps: parseInt(e.target.value) }))}
                            className="w-full h-1.5 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-indigo-500"
                        />
                        <div className="flex justify-between text-[10px] text-slate-400 font-bold uppercase tracking-tighter">
                            <span>Fast</span>
                            <span>Balanced</span>
                            <span>High Fidelity</span>
                        </div>
                    </div>

                    {/* Duration & Language (with a source, the length is the length of the source) */}
                    <div className={`grid gap-4 ${NEEDS_SOURCE.includes(state.task_type) ? 'grid-cols-1' : 'grid-cols-2'}`}>
                        {!NEEDS_SOURCE.includes(state.task_type) && <div className="space-y-2">
                            <label className="text-[10px] font-black uppercase tracking-widest text-slate-400 flex items-center gap-1.5">
                                <Clock className="w-3 h-3 text-emerald-500" /> Duration
                            </label>
                            <select
                                value={state.duration}
                                onChange={(e) => setState(prev => ({ ...prev, duration: parseInt(e.target.value) }))}
                                className="w-full bg-slate-950/80 border border-slate-800 rounded-lg px-3 py-2 text-[10px] font-bold text-slate-300 focus:outline-none focus:ring-1 focus:ring-indigo-500/50"
                            >
                                <option value={-1}>Auto</option>
                                <option value={30}>30 Seconds</option>
                                <option value={60}>60 Seconds</option>
                                <option value={90}>90 Seconds</option>
                                <option value={120}>2 Minutes</option>
                                <option value={180}>3 Minutes</option>
                                <option value={240}>4 Minutes</option>
                                <option value={300}>5 Minutes</option>
                            </select>
                        </div>}
                        <div className="space-y-2">
                            <label className="text-[10px] font-black uppercase tracking-widest text-slate-400 flex items-center gap-1.5">
                                <Globe className="w-3 h-3 text-blue-500" /> Language
                            </label>
                            <select
                                value={state.language}
                                onChange={(e) => setState(prev => ({ ...prev, language: e.target.value }))}
                                className="w-full bg-slate-950/80 border border-slate-800 rounded-lg px-3 py-2 text-[10px] font-bold text-slate-300 focus:outline-none focus:ring-1 focus:ring-indigo-500/50"
                            >
                                <option value="ja">Japanese</option>
                                <option value="en">English</option>
                                <option value="zh">Chinese</option>
                                <option value="ko">Korean</option>
                                <option value="es">Spanish</option>
                                <option value="fr">French</option>
                                <option value="de">German</option>
                                <option value="it">Italian</option>
                                <option value="pt">Portuguese</option>
                                <option value="ru">Russian</option>
                            </select>
                        </div>
                    </div>

                    {/* Style Preset */}
                    <div className="space-y-2">
                        <label className="text-[10px] font-black uppercase tracking-widest text-slate-400 flex items-center gap-1.5">
                            <Music2 className="w-3 h-3 text-pink-500" /> Style Preset
                        </label>
                        <select
                            value={state.stylePreset}
                            onChange={(e) => setState(prev => ({ ...prev, stylePreset: e.target.value as any }))}
                            className="w-full bg-slate-950/80 border border-slate-800 rounded-lg px-3 py-2.5 text-[10px] font-bold text-slate-300 focus:outline-none focus:ring-1 focus:ring-pink-500/50 transition-all"
                        >
                            <option value="none">None (Standard)</option>
                            <option value="suno">Suno Style (v4 Emulation)</option>
                            <option value="realistic">Hyper Realistic (High Fidelity)</option>
                            <option value="vintage">Lo-Fi Vintage (Warmth)</option>
                        </select>
                        <p className="text-[10px] text-slate-400 italic px-1">
                            {state.stylePreset === 'suno' && "Suno v4の音響特性を再現します。タグの自動調整が含まれます。"}
                            {state.stylePreset === 'realistic' && "スタジオ品質の高音質な設定。クリアな解像度を優先します。"}
                            {state.stylePreset === 'vintage' && "アナログ特有の温かみと質感を加えます。"}
                            {state.stylePreset === 'none' && "プロンプト通りの標準的な出力を生成します。"}
                        </p>
                    </div>
                </div>

                {/* Mode Specific Settings */}
                {state.task_type === 'cover' && (
                    <div className="p-3 bg-indigo-500/5 border border-indigo-500/10 rounded-xl space-y-3">
                        <div className="flex justify-between items-center">
                            <label className="text-[10px] font-black uppercase tracking-widest text-indigo-400 flex items-center gap-1.5">
                                <Shield className="w-3 h-3" /> Audio Strength
                            </label>
                            <span className="text-[10px] font-mono text-indigo-400">{state.audio_cover_strength.toFixed(2)}</span>
                        </div>
                        <input
                            type="range"
                            min="0.1"
                            max="0.9"
                            step="0.05"
                            value={state.audio_cover_strength}
                            onChange={(e) => setState(prev => ({ ...prev, audio_cover_strength: parseFloat(e.target.value) }))}
                            className="w-full h-1 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-indigo-500"
                        />
                        <p className="text-[10px] text-slate-400 leading-relaxed italic">低いとAIの自由度が高まり、高いと元の音源を忠実に再現します。</p>
                    </div>
                )}

                {state.task_type === 'repaint' && (
                    <div className="p-3 bg-rose-500/5 border border-rose-500/10 rounded-xl space-y-3">
                        <div className="flex items-center gap-1.5 text-rose-400">
                            <Scissors className="w-3 h-3" />
                            <label className="text-[10px] font-black uppercase tracking-widest">Repaint Range (Seconds)</label>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                            <div className="space-y-1">
                                <span className="text-[10px] text-slate-400 font-bold uppercase">Start</span>
                                <NumberField
                                    min={0}
                                    step="any"
                                    value={state.repainting_start}
                                    onCommit={(value) => setState(prev => ({ ...prev, repainting_start: value ?? 0 }))}
                                    className="w-full bg-slate-900 border border-slate-800 rounded px-2 py-1 text-[10px] font-mono text-rose-300"
                                />
                            </div>
                            <div className="space-y-1">
                                <span className="text-[10px] text-slate-400 font-bold uppercase">End</span>
                                <NumberField
                                    min={0}
                                    step="any"
                                    allowEmpty
                                    placeholder="最後まで"
                                    value={state.repainting_end < 0 ? null : state.repainting_end}
                                    onCommit={(value) => setState(prev => ({ ...prev, repainting_end: value ?? -1 }))}
                                    className="w-full bg-slate-900 border border-slate-800 rounded px-2 py-1 text-[10px] font-mono text-rose-300"
                                />
                            </div>
                        </div>
                        <div className="flex items-center justify-between pt-1">
                            <label className="text-[10px] text-slate-400 font-bold uppercase">Auto Trim（前後の無音カット＋フェード版も作る）</label>
                            <Toggle on={state.autoTrim} label="Auto Trim" color="rose" onChange={(on) => setState(prev => ({ ...prev, autoTrim: on }))} />
                        </div>
                    </div>
                )}

                {state.task_type === 'lego' && (
                    <div className="p-3 bg-amber-500/5 border border-amber-500/10 rounded-xl space-y-3">
                        <div className="flex items-center gap-1.5 text-amber-400">
                            <Sliders className="w-3 h-3" />
                            <label className="text-[10px] font-black uppercase tracking-widest">Lego Track Config</label>
                        </div>
                        <div className="space-y-2">
                            <span className="text-[10px] text-slate-400 font-bold uppercase">Track Name</span>
                            <select
                                value={state.legoTrackName}
                                onChange={(e) => setState(prev => ({ ...prev, legoTrackName: e.target.value }))}
                                className="w-full bg-slate-900 border border-slate-800 rounded px-2 py-1.5 text-[10px] font-bold text-amber-300 focus:outline-none"
                            >
                                <option value="vocals">Vocals (ボーカル生成・歌を付与)</option>
                                <option value="drums">Drums (ドラム生成・追加)</option>
                                <option value="bass">Bass (ベース生成・追加)</option>
                                <option value="other">Other (伴奏・他トラック追加)</option>
                            </select>
                        </div>
                        <p className="text-[10px] text-slate-400 leading-relaxed italic bg-slate-950/40 p-2 rounded-lg">
                            アップロードした音源をAIが直接聴き、リズムとハーモニーが協調する新しいトラックを生成します。歌声を重ねたい場合は「歌付与」モードの方が元音源を無加工で保持できます。
                        </p>
                    </div>
                )}

                {state.task_type === 'complete' && (
                    <div className="p-3 bg-cyan-500/5 border border-cyan-500/10 rounded-xl space-y-3">
                        <div className="flex items-center gap-1.5 text-cyan-400">
                            <Layers className="w-3 h-3" />
                            <label className="text-[10px] font-black uppercase tracking-widest">Complete(伴奏付与)</label>
                        </div>
                        <p className="text-[10px] text-slate-400 leading-relaxed italic bg-slate-950/40 p-2 rounded-lg">
                            歌声などの単一トラックをアップロードすると、AIがそれを聴いて伴奏を作ります。プロンプトで伴奏のスタイルを指定できます。AI の出力に元の歌は残らないことが多いので、できた伴奏に元のトラックを重ねた版も自動で作ります。※伴奏が歌に合うかはシードしだいです。何回か作って、合うものを選んでください。
                        </p>
                    </div>
                )}

                {state.task_type === 'vocal_overlay' && (
                    <div className="p-3 bg-emerald-500/5 border border-emerald-500/10 rounded-xl space-y-4">
                        <div className="flex items-center gap-1.5 text-emerald-400">
                            <Mic className="w-3 h-3" />
                            <label className="text-[10px] font-black uppercase tracking-widest">Vocal Overlay (元伴奏を保持)</label>
                        </div>
                        <p className="text-[10px] text-slate-400 leading-relaxed italic bg-slate-950/40 p-2 rounded-lg">
                            アップロードした伴奏は<strong className="text-emerald-300">一切加工せず</strong>そのまま土台にし、AIが歌詞から生成した歌声だけを重ねます。歌のメロディはAIが伴奏に合わせて自動生成します（音符の指定は不可）。
                        </p>

                        {/* Vocal Volume */}
                        <div className="space-y-1.5">
                            <div className="flex justify-between items-center">
                                <span className="text-[10px] text-slate-400 font-bold uppercase">Vocal Volume（歌の音量）</span>
                                <span className="text-[9px] font-mono text-emerald-400">{state.vocalLevelDb > 0 ? '+' : ''}{state.vocalLevelDb} dB</span>
                            </div>
                            <input
                                type="range"
                                aria-label="歌の音量"
                                min="-6"
                                max="9"
                                step="1"
                                value={state.vocalLevelDb}
                                onChange={(e) => setState(prev => ({ ...prev, vocalLevelDb: Number(e.target.value) }))}
                                className="w-full h-1 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-emerald-500"
                            />
                            <span className="text-[10px] text-slate-400 italic">伴奏に対する歌の大きさ（標準は +3 dB）。伴奏の厚い所では自動で少し上げ、薄い所では下げます。</span>
                        </div>

                        {/* Sections (accuracy first) or one pass over the whole song */}
                        <div className="space-y-1.5">
                            <span className="text-[10px] text-slate-400 font-bold uppercase">作り方</span>
                            <div className="grid grid-cols-2 gap-1.5">
                                {([['sections', '区間ごと（精度優先）'], ['whole', '曲全体を一度に（速い）']] as const).map(([mode, label]) => (
                                    <button
                                        key={mode}
                                        onClick={() => setState(prev => ({ ...prev, overlayMode: mode }))}
                                        className={`px-2 py-1.5 rounded-lg text-[9px] font-bold border transition-all ${state.overlayMode === mode ? 'bg-emerald-600 border-emerald-500 text-white' : 'bg-slate-900 border-white/5 text-slate-400 hover:text-slate-200'}`}
                                    >
                                        {label}
                                    </button>
                                ))}
                            </div>
                            <p className="text-[10px] text-slate-400 italic">
                                {state.overlayMode === 'sections'
                                    ? '歌詞のセクション（[Verse] [Chorus] など）を、曲の A メロやサビの位置に合わせて置き、区間ごとに良いテイクをつなぎます。声は 1 つにそろえます。3 分の曲で 30〜50 分かかります。前奏や間奏の場所に [Intro] [Interlude] と書いておくと、位置が合いやすくなります。'
                                    : '曲全体を一度に作ります。長い曲では歌詞の一部しか歌わないことがあります。'}
                            </p>
                            {state.overlayMode === 'sections' && (
                                <PlacementPanel
                                    source={state.coverAudioSourceType === 'upload' ? state.coverAudioFile : state.coverAudioUrl.trim()}
                                    lyrics={state.lyrics}
                                    repeatChorus={state.repeatChorusOverlay}
                                    disabled={state.isGenerating}
                                    onPlan={onPlan}
                                    onLyrics={(lyrics) => setState(prev => ({ ...prev, lyrics }))}
                                />
                            )}
                        </div>

                        {state.overlayMode === 'sections' && (
                            <div className="space-y-1.5">
                                <div className="flex justify-between items-center">
                                    <span className="text-[10px] text-slate-400 font-bold uppercase">Max Takes（区間ごとの上限）</span>
                                    <span className="text-[9px] font-mono text-emerald-400">{Math.max(state.overlayTakes, state.overlayMaxTakes)}</span>
                                </div>
                                <input
                                    type="range"
                                    min="4"
                                    max="24"
                                    step="4"
                                    value={state.overlayMaxTakes}
                                    onChange={(e) => setState(prev => ({ ...prev, overlayMaxTakes: parseInt(e.target.value, 10) }))}
                                    className="w-full h-1 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-emerald-500"
                                />
                                <p className="text-[10px] text-slate-400 italic">歌詞を十分に歌えていない区間だけ、この数まで作り直します。大きいほど時間がかかります。</p>
                                <div className="flex items-center justify-between pt-2">
                                    <div className="flex flex-col">
                                        <label className="text-[10px] text-slate-400 font-bold uppercase">長いサビは歌詞を 2 回</label>
                                        <span className="text-[10px] text-slate-400 italic">サビの長さが歌詞の 2 倍あるとき、同じ歌詞を 2 回歌います（OFF なら、ゆっくり 1 回）</span>
                                    </div>
                                    <Toggle on={state.repeatChorusOverlay} label="長いサビは歌詞を 2 回" color="emerald" onChange={(on) => setState(prev => ({ ...prev, repeatChorusOverlay: on }))} />
                                </div>
                            </div>
                        )}

                        {/* Number of takes (best one is picked by server/take_scoring.py) */}
                        <div className="space-y-1.5">
                            <div className="flex justify-between items-center">
                                <span className="text-[10px] text-slate-400 font-bold uppercase">{state.overlayMode === 'sections' ? 'Takes（1 巡あたりのテイク数）' : 'Takes（テイク数）'}</span>
                                <span className="text-[9px] font-mono text-emerald-400">{state.overlayTakes}</span>
                            </div>
                            <input
                                type="range"
                                min="1"
                                max="8"
                                step="1"
                                value={state.overlayTakes}
                                onChange={(e) => setState(prev => ({ ...prev, overlayTakes: parseInt(e.target.value, 10) }))}
                                className="w-full h-1 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-emerald-500"
                            />
                            <p className="text-[10px] text-slate-400 italic">歌の出来はテイクごとに大きく変わります。この数だけ作り、歌詞をいちばん歌えているテイクを自動で選びます（結果の画面で別のテイクに差し替えられます）。</p>
                        </div>

                        {/* Mastering toggle */}
                        <div className="flex items-center justify-between pt-1">
                            <div className="flex flex-col">
                                <label className="text-[10px] text-slate-400 font-bold uppercase">Master（マスタリング）</label>
                                <span className="text-[10px] text-slate-400 italic">通常はOFF推奨（歌が小さくなる場合あり）</span>
                            </div>
                            <Toggle on={state.masterOverlay} label="マスタリング" color="emerald" onChange={(on) => setState(prev => ({ ...prev, masterOverlay: on }))} />
                        </div>

                        {/* Japanese lyric preprocessing (server/lyrics_ja.py) */}
                        <div className="pt-3 border-t border-white/5 space-y-2">
                            <div className="flex items-center justify-between">
                                <div className="flex flex-col">
                                    <label className="text-[10px] text-slate-400 font-bold uppercase">歌詞の読みを整える</label>
                                    <span className="text-[10px] text-slate-400 italic">助詞 は/へ/を → わ/え/お、数字をかな読みにして渡します（表示の歌詞は変わりません）</span>
                                </div>
                                <Toggle on={state.normalizeLyricsOverlay} label="歌詞の読みを整える" color="emerald" onChange={(on) => setState(prev => ({ ...prev, normalizeLyricsOverlay: on }))} />
                            </div>
                            {state.normalizeLyricsOverlay && (
                                <div className="flex items-center gap-2">
                                    <label className="text-[10px] text-slate-400 font-bold uppercase whitespace-nowrap">表記</label>
                                    <select
                                        value={state.lyricsScriptOverlay}
                                        onChange={(e) => setState(prev => ({ ...prev, lyricsScriptOverlay: e.target.value as 'auto' | 'kana' | 'romaji' }))}
                                        className="flex-1 bg-slate-900/50 border border-slate-800 rounded-lg px-2 py-1 text-[10px] text-slate-200 focus:outline-none focus:border-emerald-500/60"
                                    >
                                        <option value="kana">すべてひらがな（おすすめ）</option>
                                        <option value="auto">漢字かな交じりのまま</option>
                                        <option value="romaji">ローマ字</option>
                                    </select>
                                </div>
                            )}
                        </div>

                        {/* Voice Conversion (Seed-VC) toggle + reference-voice upload */}
                        <div className="pt-3 border-t border-white/5 space-y-3">
                            <div className="flex items-center justify-between">
                                <div className="flex flex-col">
                                    <label className="text-[10px] text-slate-400 font-bold uppercase flex items-center gap-1">
                                        <Wand2 className="w-3 h-3 text-emerald-400" /> 声質変換（Voice Conversion）
                                    </label>
                                    <span className="text-[10px] text-slate-400 italic">AIが作曲したメロディはそのまま、声色だけお手本の声に差し替えます</span>
                                </div>
                                <Toggle on={state.useVoiceConversionOverlay} label="声質変換" color="emerald" onChange={(on) => setState(prev => ({ ...prev, useVoiceConversionOverlay: on }))} />
                            </div>

                            {state.useVoiceConversionOverlay && (
                                <div className="space-y-2 animate-in fade-in slide-in-from-top-2 duration-300">
                                    <div
                                        onDragOver={(e) => { e.preventDefault(); setIsVcDragOver(true); }}
                                        onDragLeave={() => setIsVcDragOver(false)}
                                        onDrop={(e) => {
                                            e.preventDefault();
                                            setIsVcDragOver(false);
                                            const file = e.dataTransfer.files?.[0];
                                            if (file && isAudioFile(file)) {
                                                setState(prev => ({ ...prev, voiceConversionReferenceFile: file }));
                                            }
                                        }}
                                        className={`relative p-4 border-2 border-dashed rounded-xl flex flex-col items-center justify-center gap-1 transition-all ${
                                            state.voiceConversionReferenceFile
                                                ? 'border-emerald-500/50 bg-emerald-500/5'
                                                : isVcDragOver
                                                    ? 'border-emerald-500 bg-emerald-600/10'
                                                    : 'border-slate-800 hover:border-slate-700 hover:bg-slate-800/20'
                                        }`}
                                    >
                                        <input
                                            ref={vcFileInputRef}
                                            type="file"
                                            accept="audio/*"
                                            onChange={(e) => {
                                                const file = e.target.files?.[0];
                                                if (file) setState(prev => ({ ...prev, voiceConversionReferenceFile: file }));
                                            }}
                                            className="absolute inset-0 w-full h-full opacity-0 cursor-pointer z-10"
                                        />
                                        {state.voiceConversionReferenceFile ? (
                                            <div className="flex items-center gap-2">
                                                <Mic className="w-4 h-4 text-emerald-400" />
                                                <span className="text-[10px] font-bold text-slate-200 truncate max-w-[200px]">{state.voiceConversionReferenceFile.name}</span>
                                                <button
                                                    onClick={(e) => {
                                                        e.stopPropagation();
                                                        setState(prev => ({ ...prev, voiceConversionReferenceFile: null }));
                                                        // Reset the native input's value too, otherwise re-selecting the
                                                        // exact same file afterward fires no change event (browser
                                                        // only fires 'change' when the value actually changes).
                                                        if (vcFileInputRef.current) vcFileInputRef.current.value = '';
                                                    }}
                                                    className="relative z-20 p-1 rounded-lg text-slate-400 hover:text-red-400 transition-colors"
                                                >
                                                    <X className="w-3 h-3" />
                                                </button>
                                            </div>
                                        ) : (
                                            <>
                                                <Upload className="w-4 h-4 text-slate-400" />
                                                <span className="text-[9px] font-bold text-slate-400 uppercase tracking-wider">お手本の声（参照音声）をアップロード</span>
                                                <span className="text-[10px] text-slate-400">歌声のみのクリーンな音源が高品質（BGM混在は非推奨）</span>
                                            </>
                                        )}
                                    </div>

                                    <div className="space-y-1.5">
                                        <div className="flex justify-between items-center">
                                            <span className="text-[10px] text-slate-400 font-bold uppercase">Pitch Shift（半音）</span>
                                            <span className="text-[9px] font-mono text-emerald-400">{state.voiceConversionPitchShift > 0 ? '+' : ''}{state.voiceConversionPitchShift}</span>
                                        </div>
                                        <input
                                            type="range"
                                            min="-12"
                                            max="12"
                                            step="1"
                                            value={state.voiceConversionPitchShift}
                                            onChange={(e) => setState(prev => ({ ...prev, voiceConversionPitchShift: parseInt(e.target.value) }))}
                                            className="w-full h-1 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-emerald-500"
                                        />
                                    </div>
                                </div>
                            )}
                        </div>
                    </div>
                )}

                {/* Advanced Settings Accordion */}
                <div className="space-y-2">
                    <button 
                        onClick={() => setShowAdvanced(!showAdvanced)}
                        className="w-full flex items-center justify-between p-2 rounded-lg bg-slate-800/30 hover:bg-slate-800/50 border border-white/5 transition-colors group"
                    >
                        <span className="text-[10px] font-black uppercase tracking-widest text-slate-400 flex items-center gap-1.5 group-hover:text-slate-300">
                            <Sliders className="w-3 h-3" /> Advanced Parameters
                        </span>
                        {showAdvanced ? <ChevronUp className="w-3.5 h-3.5 text-slate-400" /> : <ChevronDown className="w-3.5 h-3.5 text-slate-400" />}
                    </button>

                    {showAdvanced && (
                        <div className="p-4 bg-slate-950/40 border border-white/5 rounded-xl space-y-5 animate-in fade-in slide-in-from-top-2 duration-300">
                            {/* Guidance Scale */}
                            <div className="space-y-2">
                                <div className="flex justify-between items-center">
                                    <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Guidance Scale</label>
                                    <span className="text-[10px] font-mono text-indigo-400">{state.guidance_scale}</span>
                                </div>
                                <input
                                    type="range"
                                    min="1"
                                    max="20"
                                    step="0.5"
                                    value={state.guidance_scale}
                                    onChange={(e) => setState(prev => ({ ...prev, guidance_scale: parseFloat(e.target.value) }))}
                                    className="w-full h-1 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-indigo-500"
                                />
                                <p className="text-[10px] text-slate-400 italic">プロンプトへの忠実度。高いほど指定に従いますが、音質が劣化する場合があります。</p>
                            </div>

                            {/* Seed Control */}
                            <div className="space-y-3">
                                <div className="flex items-center justify-between">
                                    <label className="text-[10px] font-black uppercase tracking-widest text-slate-400 flex items-center gap-1.5">
                                        <Hash className="w-3 h-3" /> Random Seed
                                    </label>
                                    <Toggle on={state.useRandomSeed} label="Random Seed" color="indigo" onChange={(on) => setState(prev => ({ ...prev, useRandomSeed: on }))} />
                                </div>
                                {!state.useRandomSeed && (
                                    <NumberField
                                        min={0}
                                        step={1}
                                        value={state.seed}
                                        onCommit={(value) => setState(prev => ({ ...prev, seed: Math.round(value ?? 0) }))}
                                        className="w-full bg-slate-900 border border-slate-800 rounded px-2 py-1.5 text-[10px] font-mono text-indigo-300 focus:outline-none"
                                        placeholder="Enter seed value..."
                                    />
                                )}
                            </div>

                            {!isOverlay && <div className="grid grid-cols-2 gap-4 pt-2 border-t border-white/5">
                                {/* Batch Size */}
                                <div className="space-y-2">
                                    <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Batch Size</label>
                                    <NumberField
                                        min={1}
                                        max={4}
                                        step={1}
                                        value={state.batch_size}
                                        onCommit={(value) => setState(prev => ({ ...prev, batch_size: Math.round(value ?? 1) }))}
                                        className="w-full bg-slate-900 border border-slate-800 rounded px-2 py-1.5 text-[10px] font-mono text-indigo-300 focus:outline-none"
                                    />
                                </div>
                                {/* Thinking Mode (lego / 伴奏付与 always run without it: the LM cannot hear the source) */}
                                {!BASE_ONLY.includes(state.task_type) && <div className="space-y-2">
                                    <div className="flex items-center justify-between">
                                        <label className="text-[10px] font-black uppercase tracking-widest text-slate-400 flex items-center gap-1">
                                            <Brain className="w-3 h-3 text-pink-500" /> Thinking
                                        </label>
                                        <Toggle on={state.thinking} label="Thinking" color="pink" onChange={(on) => setState(prev => ({ ...prev, thinking: on }))} />
                                    </div>
                                    <p className="text-[10px] text-slate-400 italic leading-tight">より高品質な生成のために追加の計算を行います。</p>
                                </div>}
                            </div>}

                            {/* Infer Method */}
                            <div className="space-y-2 pt-2">
                                <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Inference Method</label>
                                <div className="flex gap-2">
                                    {(['ode', 'sde'] as const).map(method => (
                                        <button
                                            key={method}
                                            onClick={() => setState(prev => ({ ...prev, infer_method: method }))}
                                            className={`flex-1 py-1 rounded border text-[9px] font-bold uppercase transition-all ${state.infer_method === method ? 'bg-indigo-600/20 border-indigo-500 text-indigo-300' : 'bg-slate-900 border-transparent text-slate-400 hover:text-slate-200'}`}
                                        >
                                            {method}
                                        </button>
                                    ))}
                                </div>
                                <p className="text-[10px] text-slate-400 italic">ODE=安定(推奨) / SDE=多様性が増しますがランダム性が強くなります。</p>
                            </div>

                            {/* Diffusion Shift (base/sft models) */}
                            <div className="space-y-2 pt-2">
                                <div className="flex justify-between items-center">
                                    <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Diffusion Shift</label>
                                    <span className="text-[10px] font-mono text-indigo-400">{state.shift.toFixed(1)}</span>
                                </div>
                                <input
                                    type="range"
                                    min="1"
                                    max="5"
                                    step="0.5"
                                    value={state.shift}
                                    onChange={(e) => setState(prev => ({ ...prev, shift: parseFloat(e.target.value) }))}
                                    className="w-full h-1 bg-slate-800 rounded-lg appearance-none cursor-pointer accent-indigo-500"
                                />
                                <p className="text-[10px] text-slate-400 italic">タイムステップ配分の調整(Base/SFTモデルのみ有効、推奨3.0)。Turboでは無視されます。</p>
                            </div>

                            {/* Musical Metadata Locks (歌付与 measures them from the instrumental itself) */}
                            {!isOverlay && <div className="space-y-2 pt-2 border-t border-white/5">
                                <label className="text-[10px] font-black uppercase tracking-widest text-slate-400">Music Metadata(空欄=自動)</label>
                                <div className="grid grid-cols-3 gap-2">
                                    <div className="space-y-1">
                                        <span className="text-[10px] text-slate-400 font-bold uppercase">BPM</span>
                                        <NumberField
                                            min={30}
                                            max={300}
                                            step={1}
                                            allowEmpty
                                            value={state.bpm}
                                            placeholder="auto"
                                            onCommit={(value) => setState(prev => ({ ...prev, bpm: value === null ? null : Math.round(value) }))}
                                            className="w-full bg-slate-900 border border-slate-800 rounded px-2 py-1.5 text-[10px] font-mono text-indigo-300 focus:outline-none placeholder:text-slate-700"
                                        />
                                    </div>
                                    <div className="space-y-1">
                                        <span className="text-[10px] text-slate-400 font-bold uppercase">Key</span>
                                        <input
                                            type="text"
                                            value={state.keyScale}
                                            placeholder="C major"
                                            onChange={(e) => setState(prev => ({ ...prev, keyScale: e.target.value }))}
                                            className="w-full bg-slate-900 border border-slate-800 rounded px-2 py-1.5 text-[10px] font-mono text-indigo-300 focus:outline-none placeholder:text-slate-700"
                                        />
                                    </div>
                                    <div className="space-y-1">
                                        <span className="text-[10px] text-slate-400 font-bold uppercase">拍子</span>
                                        <select
                                            value={state.timeSignature}
                                            onChange={(e) => setState(prev => ({ ...prev, timeSignature: e.target.value }))}
                                            className="w-full bg-slate-900 border border-slate-800 rounded px-1 py-1.5 text-[10px] font-mono text-indigo-300 focus:outline-none"
                                        >
                                            <option value="">auto</option>
                                            <option value="4">4/4</option>
                                            <option value="3">3/4</option>
                                            <option value="6">6/8</option>
                                            <option value="2">2/4</option>
                                        </select>
                                    </div>
                                </div>
                                <p className="text-[10px] text-slate-400 italic">テンポ・キー・拍子を固定します。カバー等では音源の「曲情報を解析」ボタンで自動入力できます。</p>
                            </div>}
                        </div>
                    )}
                </div>

                {/* Generate Button */}
                <button
                    onClick={onGenerate}
                    disabled={state.isGenerating || !state.isAceStepReady}
                    className="relative w-full group overflow-hidden rounded-xl p-px transition-transform active:scale-[0.98]"
                >
                    <div className={`absolute inset-0 bg-gradient-to-r ${!state.isAceStepReady ? 'from-slate-700 to-slate-800' : 'from-indigo-600 via-purple-600 to-pink-600'} animate-gradient-x ${state.isGenerating || !state.isAceStepReady ? 'opacity-50' : ''}`}></div>
                    <div className="relative bg-slate-950 rounded-[11px] py-4 flex flex-col items-center justify-center gap-1 group-hover:bg-transparent transition-all duration-300">
                        {state.isGenerating ? (
                            <>
                                <Loader2 className="w-5 h-5 text-white animate-spin" />
                                <span className="text-[11px] font-bold text-white/90 px-3 text-center" aria-live="polite">{state.stage || '生成中'}</span>
                                <span className="text-[10px] font-mono text-white/70">
                                    {state.progress > 0 ? `${Math.round(state.progress)}%・` : ''}<Elapsed since={state.startTime} /> 経過
                                </span>
                            </>
                        ) : !state.isAceStepReady ? (
                            <>
                                <Loader2 className="w-4 h-4 text-slate-400 animate-spin" />
                                <span className="text-xs font-bold text-slate-400">
                                    {state.healthError || 'ACE-Step に接続しています'}
                                </span>
                                {state.healthError && (
                                    <span className="text-[11px] text-slate-400 px-4 text-center">
                                        起動してから 1〜2 分は、モデルの読み込みで待ちます。起動していないときは run.bat（歌付与・Lego・伴奏付与は run_base.bat）を開いてください。
                                    </span>
                                )}
                            </>
                        ) : (
                            <>
                                <div className="flex items-center gap-2">
                                    <Play className="w-4 h-4 text-white fill-current" />
                                    <span className="text-[10px] font-black uppercase tracking-widest text-white">Initialize Generation</span>
                                </div>
                                <span className="text-[10px] text-indigo-400/70 font-bold uppercase tracking-widest">ACE-Step v1.5 Engine</span>
                            </>
                        )}
                    </div>
                </button>
                {state.isGenerating && (
                    <button
                        onClick={onCancel}
                        className="w-full py-2 rounded-lg bg-slate-800/60 hover:bg-red-600/30 text-[11px] font-bold text-slate-400 hover:text-red-300 transition-colors"
                    >
                        {state.jobKind === 'overlay' ? '歌付与を中止する' : '待つのをやめる'}
                    </button>
                )}
                {!state.isGenerating && state.status === 'completed' && state.processingTime !== undefined && (
                    <p className="text-center text-[10px] text-slate-400">かかった時間 {minutesAndSeconds(state.processingTime)}</p>
                )}
            </div>
        </div>
    );
};

