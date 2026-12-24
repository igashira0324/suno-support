import React, { useEffect, useRef, useState } from 'react';
import { AppState, MediaType, GenerationMode, SearchEngine, SongSelection } from './types';
import { generateFromSelectedTitle, generateSunoPrompt } from './services/geminiService';
import InputSection from './features/input/components/InputSection';
import ResultSection from './features/results/components/ResultSection';
import AceStepTab from './components/AceStepTab';
import MvProductionTab from './components/MvProductionTab';
import VocalStudioTab from './features/vocal-studio/components/VocalStudioTab';
import YuE2StudioTab from './components/YuE2StudioTab';
import SongStudioTab from './features/song-studio/components/SongStudioTab';
import AceMusicTab from './components/AceMusicTab';
import { AudioWaveform as Waveform, Sparkles, AlertCircle, Wand2, Music, Video, AudioLines, Mic } from 'lucide-react';
import { API_BASE_URL, apiClient, runningTask, toApiUrl } from './api/client';

type TabKey = 'prompt' | 'ace' | 'mv' | 'vocal' | 'yue2' | 'song' | 'acemusic';

const TABS: { key: TabKey; label: string; icon: React.ElementType; active: string }[] = [
    { key: 'prompt', label: 'Prompt Gen', icon: Wand2, active: 'bg-indigo-600 shadow-indigo-500/20' },
    { key: 'ace', label: 'ACE-Step 1.5', icon: Sparkles, active: 'bg-indigo-500 shadow-indigo-500/20' },
    { key: 'mv', label: 'MV Support', icon: Video, active: 'bg-rose-600 shadow-rose-500/20' },
    { key: 'vocal', label: 'Vocal Studio', icon: AudioLines, active: 'bg-fuchsia-600 shadow-fuchsia-500/20' },
    { key: 'yue2', label: 'YuE 2 Studio', icon: Music, active: 'bg-emerald-600 shadow-emerald-500/20' },
    { key: 'song', label: 'Song Studio', icon: Mic, active: 'bg-amber-600 shadow-amber-500/20' },
    { key: 'acemusic', label: 'ACE Music', icon: Music, active: 'bg-cyan-600 shadow-cyan-500/20' },
];

const App: React.FC = () => {
    // 生成を待っている間にページを開き直しても、見ていたタブに戻る
    const [activeTab, setActiveTab] = useState<TabKey>(() => {
        const last = runningTask.load<TabKey>('tab');
        return TABS.some(tab => tab.key === last) ? last! : 'prompt';
    });
    const tabBar = useRef<HTMLElement>(null);
    useEffect(() => {
        runningTask.save('tab', activeTab);
        tabBar.current?.querySelector('[aria-current]')?.scrollIntoView({ block: 'nearest', inline: 'center' });   // 狭い画面では帯が横に流れる
    }, [activeTab]);
    // 起動ファイルから開いた直後は、画面のほうが先に出る。黙って待たせず、何を待っているかを示す
    const [backend, setBackend] = useState<'ready' | 'starting' | 'down'>('ready');
    useEffect(() => {
        let closed = false;
        const slow = window.setTimeout(() => setBackend('starting'), 2500);
        apiClient.get('/').then(() => 'ready' as const, () => 'down' as const).then(found => {
            window.clearTimeout(slow);
            if (!closed) setBackend(found);
        });
        return () => {
            closed = true;
            window.clearTimeout(slow);
        };
    }, []);
    const [state, setState] = useState<AppState>({
        inputText: '',
        youtubeUrl: '',
        mediaFile: null,
        mediaType: MediaType.NONE,
        generationMode: GenerationMode.VOCAL,
        isLoading: false,
        result: null,
        error: null,
        searchEngine: 'none',
        modelName: 'gemini-2.5-flash',
        enableVideoAnalysis: false,
        lyricsLanguage: 'Japanese',
    });

    const handleTextChange = (text: string) => setState(prev => ({ ...prev, inputText: text }));
    const handleUrlChange = (url: string) => setState(prev => ({ ...prev, youtubeUrl: url }));
    const handleSearchEngineChange = (engine: SearchEngine) => setState(prev => ({ ...prev, searchEngine: engine }));
    const handleModelChange = (model: any) => setState(prev => ({ ...prev, modelName: model }));
    const handleVideoAnalysisToggle = (enabled: boolean) => setState(prev => ({ ...prev, enableVideoAnalysis: enabled }));
    const handleLyricsLanguageChange = (language: any) => setState(prev => ({ ...prev, lyricsLanguage: language }));
    const handleFileSelect = (file: File | null, type: MediaType) => setState(prev => ({ ...prev, mediaFile: file, mediaType: type, error: null }));
    const handleModeChange = (mode: GenerationMode) => setState(prev => ({ ...prev, generationMode: mode }));

    // 何回目の分析か。待っている間に新しく分析し直したら、前の分析への返事は捨てる
    const analysisRun = useRef(0);

    const handleSubmit = async () => {
        if (!state.inputText && !state.youtubeUrl && !state.mediaFile) return;
        analysisRun.current += 1;
        setState(prev => ({ ...prev, isLoading: true, error: null, result: null }));
        try {
            const result = await generateSunoPrompt(
                state.inputText,
                state.youtubeUrl,
                state.mediaFile,
                state.generationMode,
                {
                    searchEngine: state.searchEngine,
                    modelName: state.modelName,
                    enableVideoAnalysis: state.enableVideoAnalysis,
                    lyricsLanguage: state.lyricsLanguage
                }
            );

            if ((result as any).error) {
                throw new Error((result as any).error);
            }

            if (
                !result ||
                typeof result.analysis !== 'string'
            ) {
                console.error('Invalid Gemini response:', result);
                throw new Error('Geminiの分析結果が取得できませんでした。もう一度お試しください。');
            }

            // Phase 1: Clear bestSelection/alternativeSelection to show title selection UI
            const phase1Result = {
                ...result,
                titleCandidates: result.titleCandidates ?? [],
                styleCandidates: result.styleCandidates ?? [],
                generatedSelections: [],
                generatedTitles: [],
                bestSelection: { title: '', style: '', instrumental: false, content: '', comment: '' },
                alternativeSelection: { title: '', style: '', instrumental: false, content: '', comment: '' },
            };
            setState(prev => ({ ...prev, isLoading: false, result: phase1Result }));
        } catch (error: any) {
            setState(prev => ({ ...prev, isLoading: false, error: error.message || "予期せぬエラーが発生しました。" }));
        }
    };

    const [isGeneratingPhase2, setIsGeneratingPhase2] = useState(false);

    const handleTitleSelect = async (selectedTitle: string) => {
        if (!state.result) return;
        // Skip if already generated
        if (state.result.generatedTitles?.includes(selectedTitle)) return;

        const run = analysisRun.current;
        setIsGeneratingPhase2(true);
        setState(prev => ({ ...prev, error: null }));
        try {
            const phase2Result = await generateFromSelectedTitle(
                selectedTitle,
                state.result.analysis,
                state.result.styleCandidates,
                state.generationMode,
                { modelName: state.modelName, lyricsLanguage: state.lyricsLanguage }
            );

            if (run !== analysisRun.current) return;

            // Append to generatedSelections array
            const newSelection = {
                ...phase2Result.bestSelection,
                title: selectedTitle,
                tokenUsage: phase2Result.tokenUsage,
            };

            setState(prev => ({
                ...prev,
                result: prev.result ? {
                    ...prev.result,
                    generatedSelections: [...(prev.result.generatedSelections || []), newSelection],
                    generatedTitles: [...(prev.result.generatedTitles || []), selectedTitle],
                } : null,
            }));
        } catch (error: any) {
            if (run !== analysisRun.current) return;
            setState(prev => ({ ...prev, error: error.message || "生成でエラーが発生しました。" }));
        } finally {
            setIsGeneratingPhase2(false);
        }
    };

    const handleMinimaxGenerate = async (_title: string, style: string, content: string, index: number) => {
        const run = analysisRun.current;
        /** その曲のカードだけを書き換える。待っている間に増えたほかの曲は残す。 */
        const updateSong = (change: Partial<SongSelection>) => setState(prev => {
            if (run !== analysisRun.current || !prev.result?.generatedSelections) return prev;
            return {
                ...prev,
                result: {
                    ...prev.result,
                    generatedSelections: prev.result.generatedSelections.map((song, i) => (i === index ? { ...song, ...change } : song)),
                },
            };
        });

        updateSong({ isMinimaxGenerating: true, minimaxError: null });
        try {
            const data = await apiClient.post<{ audio_url: string }>('/acestep/minimax/generate', { lyrics: content, prompt: style });
            updateSong({ isMinimaxGenerating: false, minimaxAudioUrl: toApiUrl(data.audio_url) });
        } catch (error: any) {
            console.error("MiniMax Error:", error);
            updateSong({ isMinimaxGenerating: false, minimaxError: error.message || 'MiniMax生成に失敗しました。' });
        }
    };

    return (
        <div className="min-h-screen flex flex-col bg-[radial-gradient(ellipse_at_top,_var(--tw-gradient-stops))] from-indigo-950 via-slate-950 to-black text-slate-200">

            {/* Header */}
            <header className="border-b border-white/5 bg-slate-950/50 backdrop-blur-sm sticky top-0 z-50">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
                    <div className="flex items-center gap-2.5 shrink-0">
                        <div className="relative">
                            <Waveform className="w-8 h-8 text-indigo-500" />
                            <div className="absolute inset-0 blur-sm bg-indigo-500/50 animate-pulse" />
                        </div>
                        <h1 className="hidden xl:block text-xl font-bold tracking-tight text-white">
                            Suno<span className="text-indigo-400">Architect</span>
                        </h1>
                    </div>

                    <nav ref={tabBar} className="flex items-center gap-1 min-w-0 overflow-x-auto bg-slate-900/50 p-1 rounded-xl border border-white/5">
                        {TABS.map(({ key, label, icon: Icon, active }) => (
                            <button
                                key={key}
                                onClick={() => setActiveTab(key)}
                                aria-current={activeTab === key ? 'page' : undefined}
                                className={`flex items-center gap-2 px-3 xl:px-4 py-2 rounded-lg text-xs xl:text-sm font-bold whitespace-nowrap shrink-0 transition-all ${activeTab === key
                                    ? `${active} text-white shadow-lg`
                                    : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800'
                                    }`}
                            >
                                <Icon className="w-4 h-4 shrink-0" />
                                {label}
                            </button>
                        ))}
                    </nav>

                    <div className="hidden xl:flex items-center shrink-0">
                        <span className="text-[10px] text-slate-400 uppercase tracking-widest font-black bg-slate-900 px-2 py-1 rounded border border-white/5">v4.5 Hybrid</span>
                    </div>
                </div>
            </header>

            {/* Main Content */}
            <main className="flex-grow w-full max-w-7xl mx-auto px-4 py-8 overflow-hidden flex flex-col">
                {backend !== 'ready' && (
                    <p role="status" className="mb-6 px-4 py-2 rounded-lg text-sm border bg-amber-500/10 border-amber-500/30 text-amber-200">
                        {backend === 'starting'
                            ? `バックエンド（${API_BASE_URL}）の起動を待っています…`
                            : `バックエンド（${API_BASE_URL}）に接続できません。起動した画面にエラーが出ていないか確かめて、このページを開き直してください。`}
                    </p>
                )}
                <div style={{ display: activeTab === 'prompt' ? 'block' : 'none' }}
                    className="space-y-12 overflow-y-auto custom-scrollbar pr-2">
                    <InputSection
                        inputText={state.inputText}
                        youtubeUrl={state.youtubeUrl}
                        onTextChange={handleTextChange}
                        onUrlChange={handleUrlChange}
                        onFileSelect={handleFileSelect}
                        onSubmit={handleSubmit}
                        isLoading={state.isLoading}
                        mediaType={state.mediaType}
                        mediaFile={state.mediaFile}
                        generationMode={state.generationMode}
                        onModeChange={handleModeChange}
                        searchEngine={state.searchEngine}
                        onSearchEngineChange={handleSearchEngineChange}
                        modelName={state.modelName}
                        onModelChange={handleModelChange}
                        enableVideoAnalysis={state.enableVideoAnalysis}
                        onVideoAnalysisToggle={handleVideoAnalysisToggle}
                        lyricsLanguage={state.lyricsLanguage}
                        onLyricsLanguageChange={handleLyricsLanguageChange}
                    />

                    {state.error && (
                        <div className="max-w-2xl mx-auto p-4 bg-red-950/40 border border-red-500/40 rounded-xl text-red-200 flex items-start gap-3 shadow-lg">
                            <AlertCircle className="w-6 h-6 text-red-400 shrink-0 mt-0.5" />
                            <div><h3 className="font-bold text-red-300 mb-1">生成エラー</h3><p className="text-sm text-red-200/80">{state.error}</p></div>
                        </div>
                    )}

                    {state.result && (
                        <ResultSection
                            data={state.result}
                            onTitleSelect={handleTitleSelect}
                            isGeneratingPhase2={isGeneratingPhase2}
                            onMinimaxGenerate={handleMinimaxGenerate}
                        />
                    )}
                </div>

                <div style={{ display: activeTab === 'ace' ? 'block' : 'none' }}>
                    <AceStepTab />
                </div>
                <div style={{ display: activeTab === 'mv' ? 'block' : 'none' }}>
                    <MvProductionTab />
                </div>
                <div style={{ display: activeTab === 'vocal' ? 'block' : 'none' }}>
                    <VocalStudioTab />
                </div>
                <div style={{ display: activeTab === 'yue2' ? 'block' : 'none' }}>
                    <YuE2StudioTab />
                </div>
                <div style={{ display: activeTab === 'song' ? 'block' : 'none' }}>
                    <SongStudioTab />
                </div>
                <div style={{ display: activeTab === 'acemusic' ? 'block' : 'none' }}>
                    <AceMusicTab />
                </div>
            </main>

            {/* Footer */}
            <footer className="border-t border-white/5 py-4 bg-black/20">
                <div className="max-w-7xl mx-auto px-4 flex flex-col md:flex-row items-center justify-between text-slate-400 text-[10px] uppercase tracking-widest font-bold">
                    <p className="flex items-center gap-2"><Sparkles className="w-3 h-3" /> Powered by Gemini & ACE-Step</p>
                    <p>© 2026 Suno Architect Suite</p>
                </div>
            </footer>
        </div>
    );
};

export default App;
