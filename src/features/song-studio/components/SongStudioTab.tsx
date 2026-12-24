import { useRef } from 'react';
import { useSongStudio, estimateGenerateSeconds } from '../hooks/useSongStudio';
import { SongStudioHeader } from './sub/SongStudioHeader';
import { SongStudioUpload } from './sub/SongStudioUpload';
import { SongStudioProfile } from './sub/SongStudioProfile';
import { SongStudioSettings } from './sub/SongStudioSettings';
import { SongStudioProcess } from './sub/SongStudioProcess';
import { SongStudioResults } from './sub/SongStudioResults';
import { OverlayTakesSwitcher } from '../../acestep/components/OverlayTakesPanel';

export default function SongStudioTab() {
    const {
        state, setState,
        handleInstrumentalSelect, handleReferenceSelect,
        handleAnalyze, handleExtractLyrics, planOverlay, handleGenerate, handleCancel, canGenerate,
    } = useSongStudio();

    const instInputRef = useRef<HTMLInputElement>(null);
    const refInputRef = useRef<HTMLInputElement>(null);

    return (
        <div className="w-full max-w-7xl mx-auto py-8 px-4 animate-in fade-in slide-in-from-bottom-4 duration-700">
            <SongStudioHeader />

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                {/* Left Column: Inputs */}
                <div className="space-y-6">
                    <SongStudioUpload
                        instInputRef={instInputRef}
                        refInputRef={refInputRef}
                        instrumentalFile={state.instrumentalFile}
                        instrumentalUrl={state.instrumentalUrl}
                        referenceFile={state.referenceFile}
                        referenceUrl={state.referenceUrl}
                        useVoiceConversion={state.useVoiceConversion}
                        isProcessing={state.isProcessing}
                        onInstrumentalChange={(e) => handleInstrumentalSelect(e.target.files?.[0])}
                        onReferenceChange={(e) => handleReferenceSelect(e.target.files?.[0])}
                    />
                    <SongStudioProfile
                        profile={state.profile}
                        isAnalyzing={state.isAnalyzing}
                        canAnalyze={!!state.instrumentalFile && !state.isProcessing}
                        onAnalyze={handleAnalyze}
                    />

                    <SongStudioSettings
                        instrumental={state.instrumentalFile}
                        prompt={state.prompt}
                        lyrics={state.lyrics}
                        language={state.language}
                        takes={state.takes}
                        vocalLevelDb={state.vocalLevelDb}
                        master={state.master}
                        inferenceSteps={state.inferenceSteps}
                        useVoiceConversion={state.useVoiceConversion}
                        vcDiffusionSteps={state.vcDiffusionSteps}
                        vcPitchShift={state.vcPitchShift}
                        hasReference={!!state.referenceFile}
                        isProcessing={state.isProcessing}
                        isExtractingLyrics={state.isExtractingLyrics}
                        onPromptChange={(v) => setState(p => ({ ...p, prompt: v }))}
                        onLyricsChange={(v) => setState(p => ({ ...p, lyrics: v }))}
                        onLanguageChange={(v) => setState(p => ({ ...p, language: v }))}
                        onTakesChange={(v) => setState(p => ({ ...p, takes: v }))}
                        onVocalLevelChange={(v) => setState(p => ({ ...p, vocalLevelDb: v }))}
                        onMasterChange={(v) => setState(p => ({ ...p, master: v }))}
                        onInferenceStepsChange={(v) => setState(p => ({ ...p, inferenceSteps: v }))}
                        onUseVoiceConversionChange={(v) => setState(p => ({ ...p, useVoiceConversion: v }))}
                        onVcDiffusionStepsChange={(v) => setState(p => ({ ...p, vcDiffusionSteps: v }))}
                        onVcPitchShiftChange={(v) => setState(p => ({ ...p, vcPitchShift: v }))}
                        onExtractLyrics={handleExtractLyrics}
                        onPlan={planOverlay}
                    />
                </div>

                {/* Right Column: Process & Output */}
                <div className="space-y-6">
                    <SongStudioProcess
                        isProcessing={state.isProcessing}
                        stage={state.stage}
                        progress={state.progress}
                        error={state.error}
                        canGenerate={canGenerate}
                        estimatedSeconds={estimateGenerateSeconds(state.profile?.duration)}
                        onGenerate={handleGenerate}
                        onCancel={handleCancel}
                    />
                    <SongStudioResults result={state.result} />
                    {state.result && (
                        <OverlayTakesSwitcher
                            taskId={state.taskId}
                            result={state.result}
                            onResult={(result) => setState(prev => (prev.result === state.result ? { ...prev, result } : prev))}
                        />
                    )}
                </div>
            </div>
        </div>
    );
}
