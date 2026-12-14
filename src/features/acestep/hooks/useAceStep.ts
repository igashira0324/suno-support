import { useState, useRef, useEffect, useCallback } from 'react';
import { AceStepState, VoiceChangeState, AceStepTaskType } from '../types';
import { overlayResultOf } from '../overlayResult';
import { GenerationMode } from '../../../types';
import { aceStepApi as acestepApi } from '../api/aceStepApi';
import { toApiUrl, ApiError } from '../../../api/client';
import { generateSunoPrompt, generateTitle, structureLyrics, generateStyleFromLyrics } from '../../../services/geminiService';

// 歌付与タスクの結果 (サーバーの result) を、再生カード用のファイル一覧とテイク一覧に直す。
const overlayFiles = (r: any): any[] => {
    const files: any[] = [];
    if (r?.merged_url) files.push({ url: toApiUrl(r.merged_url), label: '歌付与ミックス（元伴奏そのまま）', format: 'mp3' });
    if (r?.merged_wav_url) files.push({ url: toApiUrl(r.merged_wav_url), label: 'WAV（高音質・ロスレス）', format: 'wav' });
    return files;
};

export const useAceStep = () => {
    const [state, setState] = useState<AceStepState>({
        prompt: "A high-energy J-pop song with emotional piano and fast drums.",
        lyrics: "[Verse 1]\n空を見上げて 手をのばした\n届かない距離さえ 抱きしめて\n\n[Chorus]\n明日へ続く この道を行こう\n二度とない瞬間を 今きらめかせて",
        thinking: true,
        inference_steps: 8,
        batch_size: 1,
        duration: -1,
        language: "ja",
        model: "acestep-v15-turbo",
        sample_mode: false,
        sample_query: "",
        isGenerating: false,
        taskId: null,
        status: "idle",
        progress: 0,
        output_files: [],
        error: null,
        imageFile: null,
        isAnalyzing: false,
        theme: "",
        seed: -1,
        task_type: "text2music",
        coverAudioSourceType: 'upload',
        coverAudioUrl: '',
        coverAudioFile: null,
        audio_cover_strength: 0.8,
        coverLyricsMode: 'custom',
        isExtractingLyrics: false,
        useAdg: false,
        referenceAudioSourceType: 'upload',
        referenceAudioUrl: '',
        referenceAudioFile: null,
        isDownloadingSource: false,
        repainting_start: 0,
        repainting_end: -1,
        autoTrim: true,
        fadeDuration: 3,
        useRandomSeed: true,
        legoTrackName: 'vocals',
        vocalGain: 0.95,
        masterOverlay: false,
        useVoiceConversionOverlay: false,
        voiceConversionReferenceFile: null,
        voiceConversionDiffusionSteps: 50,
        voiceConversionPitchShift: 0,
        normalizeLyricsOverlay: true,
        lyricsScriptOverlay: 'kana',
        overlayTakes: 4,
        overlayMode: 'sections',
        overlayMaxTakes: 16,
        overlayResult: null,
        isSelectingOverlayTake: false,
        shift: 1.0,
        guidance_scale: 7.0,
        infer_method: 'ode',
        bpm: null,
        keyScale: '',
        timeSignature: '',
        isAnalyzingProfile: false,
        stylePreset: 'none',
        startTime: undefined,
        processingTime: undefined,
        isAceStepReady: false,
        healthError: null
    });

    const [visualProgress, setVisualProgress] = useState(0);
    const [voiceChange, setVoiceChange] = useState<VoiceChangeState>({
        activeIndex: null,
        status: 'idle',
        taskId: null,
        progress: 0,
        instrumentalUrl: null,
        vocalsUrl: null,
        originalUrl: null,
        newVocalsFile: null,
        mergedUrl: null,
        error: null,
        diffusionSteps: 50,
        pitchShift: 0,
        f0Condition: true,
        autoF0Adjust: false
    });

    const [isDownloading, setIsDownloading] = useState(false);
    const pollIntervalRef = useRef<NodeJS.Timeout | null>(null);
    const vcPollRef = useRef<NodeJS.Timeout | null>(null);

    // Cleanup on unmount
    useEffect(() => {
        return () => {
            if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
            if (vcPollRef.current) clearInterval(vcPollRef.current);
        };
    }, []);
    
    // P1: Periodic Health Check for ACE-Step readiness
    useEffect(() => {
        // If already ready, stop polling
        if (state.isAceStepReady) return;

        const checkHealth = async () => {
            try {
                await acestepApi.health();
                setState(prev => ({ ...prev, isAceStepReady: true, healthError: null }));
            } catch (err: any) {
                const isLoading = (err instanceof ApiError && err.status === 503) || err.message?.includes('starting up');
                setState(prev => ({ 
                    ...prev, 
                    isAceStepReady: false, 
                    healthError: isLoading ? 'ACE-Step 起動中...' : 'ACE-Step 接続エラー' 
                }));
            }
        };

        checkHealth();
        const interval = setInterval(checkHealth, 5000); // Check every 5s
        return () => clearInterval(interval);
    }, [state.isAceStepReady]);

    // Auto-switch model to base for base-only tasks (lego / vocal_overlay / complete).
    // Also lift turbo-oriented sampling defaults (8 steps / shift 1.0) to base-sane
    // values: the base model needs ~32 steps & shift 3.0 or vocals never materialize.
    useEffect(() => {
        const baseOnly = ['lego', 'vocal_overlay', 'complete'].includes(state.task_type);
        if (baseOnly && state.model !== 'acestep-v15-base') {
            setState(prev => ({
                ...prev,
                model: 'acestep-v15-base',
                inference_steps: prev.inference_steps < 16 ? 32 : prev.inference_steps,
                shift: prev.shift <= 1.0 ? 3.0 : prev.shift,
            }));
        }
    }, [state.task_type, state.model]);

    // Smooth progress simulation
    useEffect(() => {
        if (['running', 'queued', 'starting', 'processing'].includes(state.status)) {
            const interval = setInterval(() => {
                setVisualProgress(prevProgress => {
                    const target = state.progress;
                    if (target > prevProgress && target <= 100) return target;
                    if (prevProgress < 98) return prevProgress + 0.083;
                    return prevProgress;
                });
            }, 500);
            return () => clearInterval(interval);
        } else if (state.status === 'completed') {
            setVisualProgress(100);
        } else if (state.status === 'idle') {
            setVisualProgress(0);
        }
    }, [state.status, state.progress]);

    const startPolling = useCallback((taskId: string) => {
        if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);

        pollIntervalRef.current = setInterval(async () => {
            try {
                const data = await acestepApi.getStatus(taskId);
                const currentStatus = data.status;
                const progress = data.progress || 0;

                setState(prev => ({
                    ...prev,
                    status: currentStatus,
                    progress: progress,
                    output_files: (data.output_files || []).map((file: any) => ({
                        ...file,
                        url: toApiUrl(file.url)
                    })),
                    error: currentStatus === "failed" ? (data.error || "Generation failed") : null
                }));

                if (currentStatus === 'completed' || currentStatus === 'failed') {
                    if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
                    
                    setState(prev => {
                        const endTime = Date.now();
                        const pTime = prev.startTime ? (endTime - prev.startTime) / 1000 : undefined;
                        const outputFiles = data.output_files || [];
                        
                        return {
                            ...prev,
                            isGenerating: false,
                            processingTime: pTime,
                            error:
                                currentStatus === 'failed'
                                    ? (data.error || 'Generation failed')
                                    : outputFiles.length === 0
                                        ? 'ACE-Step の生成は完了しましたが、音声ファイルURLを取得できませんでした。バックエンドの result パースを確認してください。'
                                        : null
                        };
                    });

                    // Auto Post-Process for Repaint
                    if (currentStatus === 'completed' && state.task_type === 'repaint' && state.autoTrim && data.output_files?.length > 0) {
                        const firstFileUrl = data.output_files[0].url;
                        acestepApi.postProcess({
                            file_url: firstFileUrl,
                            fade_duration: state.fadeDuration,
                            auto_trim: state.autoTrim
                        }).then(postData => {
                            if (postData.url) {
                                setState(prev => ({
                                    ...prev,
                                    output_files: [{
                                        ...data.output_files[0],
                                        url: toApiUrl(postData.url),
                                        label: `Processed (Trimmed & Faded)`
                                    }, ...prev.output_files]
                                }));
                            }
                        }).catch(e => console.error("PostProcess error", e));
                    }
                }
            } catch (err: any) {
                console.error("Polling error:", err);
            }
        }, 2000);
    }, [state.task_type, state.autoTrim, state.fadeDuration]);

    // Poll a generic backend task (/task/{id}) for the vocal-overlay pipeline.
    const startOverlayPolling = useCallback((taskId: string) => {
        if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);

        pollIntervalRef.current = setInterval(async () => {
            try {
                const data = await acestepApi.getTaskStatus(taskId);
                const st = data.status;
                const progress = data.progress || 0;

                setState(prev => ({
                    ...prev,
                    status: st === 'completed' ? 'completed' : st === 'failed' ? 'failed' : 'processing',
                    progress
                }));

                if (st === 'completed') {
                    if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
                    const r = data.result || {};
                    const files = overlayFiles(r);
                    setState(prev => {
                        const endTime = Date.now();
                        const pTime = prev.startTime ? (endTime - prev.startTime) / 1000 : r.processing_time;
                        return {
                            ...prev,
                            isGenerating: false,
                            status: 'completed',
                            progress: 100,
                            output_files: files,
                            overlayResult: overlayResultOf(taskId, r),
                            processingTime: pTime,
                            // 声質変換が失敗して AI の歌声のまま仕上がった場合などはサーバーが
                            // warnings で知らせる。成功扱いのまま黙って渡さないよう表示する。
                            error: files.length === 0 ? '生成は完了しましたが出力ファイルを取得できませんでした。'
                                : (Array.isArray(r.warnings) && r.warnings.length > 0 ? r.warnings.join(' / ') : null)
                        };
                    });
                } else if (st === 'failed') {
                    if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
                    setState(prev => ({ ...prev, isGenerating: false, status: 'failed', error: data.error || 'Vocal overlay failed' }));
                }
            } catch (err: any) {
                console.error('Overlay polling error:', err);
            }
        }, 2000);
    }, []);

    // 自動で選ばれたテイクの代わりに、別のテイクでミックスし直す (再生成はしない)。
    const handleSelectOverlayTake = async (take: number) => {
        const current = state.overlayResult;
        if (!current || state.isSelectingOverlayTake || current.takes.find(t => t.take === take)?.selected) return;
        setState(prev => ({ ...prev, isSelectingOverlayTake: true, error: null }));
        try {
            const r = await acestepApi.selectOverlayTake(current.taskId, take);
            setState(prev => ({
                ...prev,
                isSelectingOverlayTake: false,
                output_files: overlayFiles(r),
                overlayResult: overlayResultOf(current.taskId, r),
                error: Array.isArray(r.warnings) && r.warnings.length > 0 ? r.warnings.join(' / ') : null,
            }));
        } catch (err: any) {
            setState(prev => ({ ...prev, isSelectingOverlayTake: false, error: err?.message || 'テイクの差し替えに失敗しました。' }));
        }
    };

    const handleGenerate = async () => {
        // P1: Pre-generation health check
        try {
            await acestepApi.health();
        } catch (err: any) {
            setState(prev => ({ 
                ...prev, 
                isGenerating: false, 
                status: 'failed', 
                error: 'ACE-Step is still starting or unreachable. Please wait 1-2 minutes and try again.' 
            }));
            return;
        }

        setState(prev => ({ ...prev, isGenerating: true, status: 'starting', progress: 0, error: null, startTime: Date.now(), overlayResult: null }));
        setVisualProgress(0);

        try {
            // Vocal Overlay mode: keep the ORIGINAL instrumental exactly, layer AI vocals on top.
            if (state.task_type === 'vocal_overlay') {
                let instPath: string | null = null;
                if (state.coverAudioSourceType === 'upload' && state.coverAudioFile) {
                    const up = await acestepApi.uploadSource(state.coverAudioFile);
                    instPath = up.path;
                } else if (state.coverAudioSourceType === 'url' && state.coverAudioUrl) {
                    setState(prev => ({ ...prev, isDownloadingSource: true }));
                    try {
                        const dl = await acestepApi.downloadUrl(state.coverAudioUrl);
                        instPath = dl.path;
                    } finally {
                        setState(prev => ({ ...prev, isDownloadingSource: false }));
                    }
                }

                if (!instPath) {
                    setState(prev => ({ ...prev, isGenerating: false, status: 'failed', error: '楽器音源（インストゥルメンタル）をアップロード、またはURLで指定してください。' }));
                    return;
                }

                if (state.useVoiceConversionOverlay && !state.voiceConversionReferenceFile) {
                    setState(prev => ({ ...prev, isGenerating: false, status: 'failed', error: '声質変換を使うには参照音声（お手本にしたい声）をアップロードしてください。' }));
                    return;
                }

                // Apply style presets to the vocal-style prompt
                let ovPrompt = state.prompt;
                if (state.stylePreset === 'suno') ovPrompt = `[Suno v4 Style] ${ovPrompt}`;
                else if (state.stylePreset === 'realistic') ovPrompt = `[High Fidelity, Studio Quality] ${ovPrompt}`;
                else if (state.stylePreset === 'vintage') ovPrompt = `[Lo-Fi, Analog Warmth, 90s Aesthetic] ${ovPrompt}`;

                // Voice conversion: pre-upload the reference voice so its server-side
                // path can travel in the same JSON request as the instrumental path.
                let refAudioPath: string | null = null;
                if (state.useVoiceConversionOverlay && state.voiceConversionReferenceFile) {
                    const refUp = await acestepApi.uploadSource(state.voiceConversionReferenceFile);
                    refAudioPath = refUp.path;
                }

                const ovData = await acestepApi.generateVocalsOverlay({
                    instrumental_url: instPath,
                    prompt: ovPrompt,
                    lyrics: state.lyrics,
                    language: state.language,
                    takes: state.overlayTakes,
                    mode: state.overlayMode,
                    max_takes: Math.max(state.overlayTakes, state.overlayMaxTakes),
                    vocal_gain: state.vocalGain,
                    master: state.masterOverlay,
                    inference_steps: state.inference_steps,
                    guidance_scale: state.guidance_scale,
                    shift: state.shift,
                    infer_method: state.infer_method,
                    seed: state.useRandomSeed ? -1 : state.seed,
                    use_voice_conversion: state.useVoiceConversionOverlay && !!refAudioPath,
                    reference_audio_path: refAudioPath,
                    vc_diffusion_steps: state.voiceConversionDiffusionSteps,
                    vc_pitch_shift: state.voiceConversionPitchShift,
                    normalize_lyrics: state.normalizeLyricsOverlay,
                    lyrics_script: state.lyricsScriptOverlay,
                });

                if (ovData.task_id) {
                    setState(prev => ({ ...prev, taskId: ovData.task_id, status: 'processing' }));
                    startOverlayPolling(ovData.task_id);
                }
                return;
            }

            // Background Title Gen - Disabled to avoid 429 quota errors
            /*
            generateTitle(state.lyrics, state.theme, state.prompt)
                .then(title => setState(prev => ({ ...prev, generatedTitle: title })))
                .catch(e => console.error("Title gen failed", e));
            */

            let srcAudioPath: string | null = null;
            if (['cover', 'repaint', 'lego', 'complete'].includes(state.task_type)) {
                if (state.coverAudioSourceType === 'upload' && state.coverAudioFile) {
                    const uploadData = await acestepApi.uploadSource(state.coverAudioFile);
                    srcAudioPath = uploadData.path;
                } else if (state.coverAudioSourceType === 'url' && state.coverAudioUrl) {
                    setState(prev => ({ ...prev, isDownloadingSource: true }));
                    try {
                        const downloadData = await acestepApi.downloadUrl(state.coverAudioUrl);
                        srcAudioPath = downloadData.path;
                    } finally {
                        setState(prev => ({ ...prev, isDownloadingSource: false }));
                    }
                }
            }

            // Apply style presets to prompt if selected
            let finalPrompt = state.prompt;
            if (state.stylePreset === 'suno') {
                finalPrompt = `[Suno v4 Style] ${finalPrompt}`;
            } else if (state.stylePreset === 'realistic') {
                finalPrompt = `[High Fidelity, Studio Quality] ${finalPrompt}`;
            } else if (state.stylePreset === 'vintage') {
                finalPrompt = `[Lo-Fi, Analog Warmth, 90s Aesthetic] ${finalPrompt}`;
            }

            const data = await acestepApi.generate({
                ...state,
                prompt: finalPrompt,
                src_audio_path: srcAudioPath,
                reference_audio_path: (state.useAdg && srcAudioPath) ? srcAudioPath : null,
                // lego/complete must hear the source directly (DiT-direct); thinking=true
                // would make the model cover the LM's blind plan instead of the source.
                thinking: ['lego', 'complete'].includes(state.task_type) ? false : state.thinking
            });
            
            if (data.task_id) {
                setState(prev => ({ ...prev, taskId: data.task_id }));
                startPolling(data.task_id);
            }
        } catch (err: any) {
            setState(prev => ({ ...prev, isGenerating: false, status: 'failed', error: err.message }));
        }
    };

    const handleStartVoiceChange = async (audioUrl: string, idx: number, title?: string) => {
        let originalWebPath: string | null = null;
        try {
            const urlObj = new URL(audioUrl);
            originalWebPath = urlObj.searchParams.get('path') || urlObj.pathname;
        } catch {
            originalWebPath = audioUrl;
        }

        setVoiceChange(prev => ({ 
            ...prev, 
            activeIndex: idx, 
            status: 'separating', 
            taskId: null, 
            progress: 0, 
            instrumentalUrl: null, 
            vocalsUrl: null, 
            originalUrl: originalWebPath, 
            newVocalsFile: null, 
            mergedUrl: null, 
            error: null, 
            songTitle: title 
        }));

        try {
            const data = await acestepApi.separate(originalWebPath!);
            setVoiceChange(prev => ({ ...prev, taskId: data.task_id }));

            if (vcPollRef.current) clearInterval(vcPollRef.current);
            vcPollRef.current = setInterval(async () => {
                try {
                    const statusData = await acestepApi.getTaskStatus(data.task_id);
                    setVoiceChange(prev => ({ ...prev, progress: statusData.progress || 0 }));
                    if (statusData.status === 'completed') {
                        if (vcPollRef.current) clearInterval(vcPollRef.current);
                        setVoiceChange(prev => ({
                            ...prev,
                            status: 'ready',
                            progress: 100,
                            instrumentalUrl: toApiUrl(statusData.result?.vocals_url?.replace('vocals.mp3', 'instrumental.mp3')), // Fallback if backend doesn't provide full URL
                            vocalsUrl: toApiUrl(statusData.result?.vocals_url)
                        }));
                        // Fix for instrumental URL if not explicitly returned
                        if (statusData.result?.instrumental_url) {
                            setVoiceChange(prev => ({ ...prev, instrumentalUrl: toApiUrl(statusData.result.instrumental_url) }));
                        }
                    } else if (statusData.status === 'failed') {
                        if (vcPollRef.current) clearInterval(vcPollRef.current);
                        setVoiceChange(prev => ({ ...prev, status: 'failed', error: statusData.error || 'Separation failed' }));
                    }
                } catch (e) { console.error('VC poll error', e); }
            }, 2000);
        } catch (err: any) {
            setVoiceChange(prev => ({ ...prev, status: 'failed', error: err.message }));
        }
    };

    const handleConvertAndMerge = async () => {
        if (!voiceChange.instrumentalUrl || !voiceChange.vocalsUrl || !voiceChange.newVocalsFile) return;
        setVoiceChange(prev => ({ ...prev, status: 'converting', progress: 0, error: null }));
        try {
            const formData = new FormData();
            formData.append('instrumental_url', voiceChange.instrumentalUrl);
            formData.append('vocals_url', voiceChange.vocalsUrl);
            if (voiceChange.originalUrl) formData.append('original_url', voiceChange.originalUrl);
            formData.append('reference_audio', voiceChange.newVocalsFile);
            formData.append('diffusion_steps', voiceChange.diffusionSteps.toString());
            formData.append('pitch_shift', voiceChange.pitchShift.toString());
            formData.append('f0_condition', voiceChange.f0Condition.toString());
            formData.append('auto_f0_adjust', voiceChange.autoF0Adjust.toString());

            const data = await acestepApi.voiceConvert(formData);
            setVoiceChange(prev => ({ ...prev, taskId: data.task_id }));

            if (vcPollRef.current) clearInterval(vcPollRef.current);
            vcPollRef.current = setInterval(async () => {
                try {
                    const statusData = await acestepApi.getTaskStatus(data.task_id);
                    setVoiceChange(prev => ({ ...prev, progress: statusData.progress || 0 }));
                    if (statusData.status === 'completed') {
                        if (vcPollRef.current) clearInterval(vcPollRef.current);
                        setVoiceChange(prev => ({
                            ...prev,
                            status: 'done',
                            progress: 100,
                            mergedUrl: toApiUrl(statusData.result?.merged_url),
                            processingTime: statusData.result?.processing_time
                        }));
                    } else if (statusData.status === 'failed') {
                        if (vcPollRef.current) clearInterval(vcPollRef.current);
                        setVoiceChange(prev => ({ ...prev, status: 'failed', error: statusData.error || 'Voice Conversion failed' }));
                    }
                } catch (e) { console.error('VC poll error', e); }
            }, 2000);
        } catch (err: any) {
            setVoiceChange(prev => ({ ...prev, status: 'failed', error: err.message }));
        }
    };

    // Analyze the source audio's BPM / key and lock them into the generation metadata,
    // so the LM plans music that actually fits the uploaded track.
    const handleAnalyzeProfile = async () => {
        setState(prev => ({ ...prev, isAnalyzingProfile: true, error: null }));
        try {
            let params: { audio_path?: string; url?: string } | null = null;
            if (state.coverAudioSourceType === 'upload' && state.coverAudioFile) {
                const up = await acestepApi.uploadSource(state.coverAudioFile);
                params = { audio_path: up.path };
            } else if (state.coverAudioSourceType === 'url' && state.coverAudioUrl) {
                params = { url: state.coverAudioUrl };
            }
            if (!params) {
                setState(prev => ({ ...prev, isAnalyzingProfile: false, error: '先に音源をアップロード、またはURLを指定してください。' }));
                return;
            }
            const profile = await acestepApi.analyzeProfile(params);
            setState(prev => ({
                ...prev,
                isAnalyzingProfile: false,
                bpm: profile.bpm ?? prev.bpm,
                keyScale: profile.key_scale || prev.keyScale,
            }));
        } catch (err: any) {
            setState(prev => ({ ...prev, isAnalyzingProfile: false, error: '曲情報の解析に失敗しました: ' + err.message }));
        }
    };

    const handleExtractLyrics = async () => {
        const url = state.coverAudioUrl;
        if (!url) {
            setState(prev => ({ ...prev, error: 'Please enter a URL first.' }));
            return;
        }
        setState(prev => ({ ...prev, isExtractingLyrics: true, error: null }));
        try {
            const data = await acestepApi.extractLyrics({ url, language: state.language });
            if (data.lyrics) {
                let currentPrompt = data.prompt || state.prompt;
                if (data.method?.startsWith('suno_')) {
                    setState(prev => ({ ...prev, lyrics: data.lyrics, prompt: currentPrompt, isExtractingLyrics: false }));
                    return;
                }
                const structured = await structureLyrics(data.lyrics, currentPrompt, state.theme, state.language);
                setState(prev => ({ ...prev, lyrics: structured, prompt: currentPrompt, isExtractingLyrics: false }));
            }
        } catch (err: any) {
            setState(prev => ({ ...prev, isExtractingLyrics: false, error: err.message }));
        }
    };

    const handleDownloadFile = async (url: string, filename: string) => {
        if (!url || isDownloading) return;
        setIsDownloading(true);
        try {
            const response = await fetch(url);
            const blob = await response.blob();
            const blobUrl = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = blobUrl;
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            window.URL.revokeObjectURL(blobUrl);
            document.body.removeChild(a);
        } catch (error: any) {
            alert("Download failed: " + error.message);
        } finally {
            setIsDownloading(false);
        }
    };

    const handleAnalyzeImage = async () => {
        if (!state.imageFile) return;
        setState(prev => ({ ...prev, isAnalyzing: true, error: null }));
        try {
            const result = await generateSunoPrompt(state.prompt || "Analyze this image", "", state.imageFile, GenerationMode.AUTO, { searchEngine: 'none', modelName: 'gemini-3.1-pro' }, state.theme);
            if (result.bestSelection) {
                setState(prev => ({ ...prev, prompt: result.bestSelection!.style, lyrics: result.bestSelection!.content, isAnalyzing: false }));
            }
        } catch (err: any) {
            setState(prev => ({ ...prev, isAnalyzing: false, error: "Analysis failed: " + err.message }));
        }
    };

    return {
        state,
        setState,
        visualProgress,
        voiceChange,
        setVoiceChange,
        handleGenerate,
        handleSelectOverlayTake,
        handleStartVoiceChange,
        handleConvertAndMerge,
        handleExtractLyrics,
        handleAnalyzeProfile,
        handleDownloadFile,
        handleAnalyzeImage,
        isDownloading
    };
};
