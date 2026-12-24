import React, { useEffect, useState } from 'react';
import { Scissors, AlertCircle, CheckCircle2 } from 'lucide-react';
import { useMvProduction, trackPath } from './hooks/useMvProduction';
import { useWaveform } from './hooks/useWaveform';
import { FileUploadSection } from './components/FileUploadSection';
import { WaveformDisplay } from './components/WaveformDisplay';
import { AnalysisSection } from './components/AnalysisSection';
import { ClapSearchSection } from './components/ClapSearchSection';
import { VoiceChangeSection } from './components/VoiceChangeSection';
import { mvApi } from './api/mvApi';
import { saveBlob } from '../../api/client';

const MvProduction: React.FC = () => {
    const {
        state,
        voiceChange,
        setVoiceChange,
        activeTrack,
        setActiveTrack,
        audioAnalysis,
        analysisError,
        isAnalyzing,
        clapResults,
        clapError,
        clapPresets,
        clapAvailable,
        isSearching,
        handleFileSelect,
        handleUrlImport,
        handleCancel,
        reset,
        analyzeCurrentTrack,
        handleClapSearch,
        loadClapPresets,
        handleConvertAndMerge,
    } = useMvProduction();

    const [volume, setVolume] = useState(1.0);
    const [isLooping, setIsLooping] = useState(false);
    const [isTrimming, setIsTrimming] = useState(false);
    const [trimError, setTrimError] = useState<string | null>(null);
    useEffect(() => setTrimError(null), [state.result, activeTrack]);

    const waveform = useWaveform(state.result, activeTrack, volume, isLooping);
    const { selectedRegion, selectRange } = waveform;

    const handleDownloadSegment = async () => {
        const path = state.result && trackPath(state.result, activeTrack);
        if (!selectedRegion || !path || isTrimming) return;
        setIsTrimming(true);
        setTrimError(null);
        try {
            const { start, end } = selectedRegion;
            saveBlob(await mvApi.trimAudio(path, start, end), `trim_${activeTrack}_${Math.floor(start)}-${Math.floor(end)}.mp3`);
        } catch (e) {
            setTrimError(e instanceof Error ? e.message : '切り出しに失敗しました');
        } finally {
            setIsTrimming(false);
        }
    };

    return (
        <div className="h-full flex flex-col gap-6 p-6 max-w-[1200px] mx-auto overflow-y-auto custom-scrollbar">
            <div className="bg-slate-900/50 p-8 rounded-3xl border border-white/5 shadow-2xl backdrop-blur-md">
                <div className="flex items-center gap-3 mb-8">
                    <div className="p-3 bg-indigo-500/10 rounded-2xl border border-indigo-500/20">
                        <Scissors className="w-6 h-6 text-indigo-400" />
                    </div>
                    <div>
                        <h2 className="text-2xl font-bold text-white">MV Production Support</h2>
                        <p className="text-slate-400 text-sm">Separates vocals and instruments, with precise trimming and multi-track preview.</p>
                    </div>
                </div>

                {state.status === 'idle' && (
                    <FileUploadSection 
                        onFileSelect={handleFileSelect} 
                        onUrlImport={handleUrlImport} 
                    />
                )}

                {(state.status === 'processing' || state.status === 'downloading' || state.status === 'uploading') && (
                    <div className="py-20 flex flex-col items-center justify-center space-y-8 animate-in fade-in duration-700">
                        <div className="relative">
                            <div className="w-24 h-24 border-4 border-indigo-500/10 border-t-indigo-500 rounded-full animate-spin"></div>
                            <div className="absolute inset-0 flex items-center justify-center">
                                <span className="text-sm font-black text-white">{state.progress}%</span>
                            </div>
                        </div>
                        <div className="text-center space-y-2">
                            <h3 className="text-xl font-bold text-white uppercase tracking-widest">
                                {state.status === 'uploading' ? 'Sending File...' : 
                                 state.status === 'downloading' ? 'Importing from URL...' : 'AI Processing...'}
                            </h3>
                            {state.originalName && (
                                <p className="text-slate-400 text-sm font-medium break-all">Processing: {state.originalName}</p>
                            )}
                            {state.stage && <p className="text-slate-400 text-xs">{state.stage}</p>}
                        </div>
                        <button 
                            onClick={handleCancel}
                            className="px-6 py-2 bg-rose-500/10 text-rose-500 border border-rose-500/20 rounded-xl text-[10px] font-black uppercase tracking-widest hover:bg-rose-500/20 transition-all"
                        >
                            Cancel Task
                        </button>
                    </div>
                )}

                {state.status === 'failed' && (
                    <div className="py-20 text-center space-y-6 animate-in zoom-in-95 duration-500">
                        <div className="w-20 h-20 bg-rose-500/10 rounded-full flex items-center justify-center mx-auto border border-rose-500/20">
                            <AlertCircle className="w-10 h-10 text-rose-500" />
                        </div>
                        <div className="space-y-2">
                            <h3 className="text-xl font-bold text-white">Processing Failed</h3>
                            <p className="text-rose-400/70 text-sm max-w-md mx-auto">{state.error}</p>
                        </div>
                        <button 
                            onClick={reset}
                            className="px-8 py-3 bg-slate-800 hover:bg-slate-700 text-white rounded-xl font-bold transition-all"
                        >
                            Try Again
                        </button>
                    </div>
                )}

                {state.status === 'completed' && state.result && (
                    <div className="space-y-8 animate-in fade-in slide-in-from-bottom-4 duration-1000">
                        <div className="flex items-center justify-between">
                            <div className="flex items-center gap-3">
                                <div className="p-2 bg-emerald-500/10 rounded-lg">
                                    <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                                </div>
                                <div>
                                    <span className="text-[10px] font-black text-slate-400 uppercase tracking-widest block">Status</span>
                                    <span className="text-sm font-bold text-white">Separation Complete</span>
                                </div>
                            </div>
                            <button 
                                onClick={reset}
                                className="text-[10px] font-black text-slate-400 uppercase tracking-widest hover:text-indigo-400 transition-colors"
                            >
                                Process Another File
                            </button>
                        </div>

                        <WaveformDisplay
                            waveformRef={waveform.waveformRef}
                            isPlaying={waveform.isPlaying}
                            onPlayPause={waveform.handlePlayPause}
                            zoom={waveform.zoom}
                            onZoom={waveform.handleZoom}
                            volume={volume}
                            onVolumeChange={setVolume}
                            isLooping={isLooping}
                            onToggleLoop={() => setIsLooping(!isLooping)}
                            activeTrack={activeTrack}
                            onTrackChange={setActiveTrack}
                            onReload={waveform.reload}
                            currentTime={waveform.currentTime}
                            duration={waveform.duration}
                            wavesurferError={waveform.wavesurferError}
                            selectedRegion={selectedRegion}
                            onSetStartToCurrent={waveform.setStartHere}
                            onSetEndToCurrent={waveform.setEndHere}
                            onDownloadSegment={handleDownloadSegment}
                            isDownloading={isTrimming}
                            downloadError={trimError}
                        />

                        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                            <AnalysisSection
                                analysis={audioAnalysis}
                                error={analysisError}
                                isAnalyzing={isAnalyzing}
                                onAnalyze={analyzeCurrentTrack}
                                onSegmentClick={seg => selectRange(seg.start, seg.end)}
                            />
                            <ClapSearchSection
                                onSearch={handleClapSearch}
                                results={clapResults}
                                error={clapError}
                                presets={clapPresets}
                                available={clapAvailable}
                                isSearching={isSearching}
                                onResultClick={res => selectRange(res.start, res.end, 'rgba(99, 102, 241, 0.3)')}
                                onLoadPresets={loadClapPresets}
                            />
                        </div>

                        <VoiceChangeSection
                            voiceChange={voiceChange}
                            onVoiceChangeStateUpdate={(upd) => setVoiceChange(prev => ({ ...prev, ...upd }))}
                            onConvert={handleConvertAndMerge}
                        />
                    </div>
                )}
            </div>
        </div>
    );
};

export default MvProduction;
