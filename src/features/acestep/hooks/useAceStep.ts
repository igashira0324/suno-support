import { useState, useRef, useEffect, useCallback } from 'react';
import { AceStepState, OverlayPlan, PastRun, VoiceChangeState } from '../types';
import { overlayResultOf } from '../overlayResult';
import { overlayStage } from '../overlayStage';
import { BASE, BASE_ONLY, NEEDS_SOURCE, TURBO, withModel } from '../models';
import { GenerationMode } from '../../../types';
import { aceStepApi as acestepApi } from '../api/aceStepApi';
import { ApiError, TaskSnapshot, downloadFile, isFinal, runningTask, toApiUrl, watchTask } from '../../../api/client';
import { geminiApi } from '../../../api/geminiApi';
import { DEFAULT_GEMINI_MODEL, generateSunoPrompt, structureLyrics } from '../../../services/geminiService';

const RUNNING_KEY = 'acestep';

/** 走らせている生成。ページを開き直しても続きを追えるように控えておく。 */
interface RunningJob {
    kind: 'overlay' | 'engine';      // overlay: 歌付与 (このアプリのサーバーが進める) / engine: ACE-Step にそのまま頼む
    taskId: string;
    startTime: number;
    postProcess?: { fade_duration: number; auto_trim: boolean };
    withSource?: boolean;            // 伴奏付与: 終わったら、元のトラックを重ねた版も作る
}

const STYLE_PRESETS: Record<AceStepState['stylePreset'], string> = {
    none: '',
    suno: '[Suno v4 Style] ',
    realistic: '[High Fidelity, Studio Quality] ',
    vintage: '[Lo-Fi, Analog Warmth, 90s Aesthetic] ',
};

const ENGINE_STAGES: Record<string, string> = { queued: '順番を待っています', running: '生成中', succeeded: '仕上げ中' };

// 歌付与タスクの結果 (サーバーの result) を、再生カード用のファイル一覧に直す。
const overlayFiles = (r: any): any[] => {
    const files: any[] = [];
    if (r?.merged_url) files.push({ url: toApiUrl(r.merged_url), label: '歌付与ミックス（元伴奏そのまま）', format: 'mp3' });
    if (r?.merged_wav_url) files.push({ url: toApiUrl(r.merged_wav_url), label: 'WAV（高音質・ロスレス）', format: 'wav' });
    return files;
};

const engineFiles = (files: any[] | undefined): any[] => (files ?? []).map(file => ({ ...file, url: toApiUrl(file.url) }));

const warningsOf = (r: any): string | null => (Array.isArray(r?.warnings) && r.warnings.length > 0 ? r.warnings.join(' / ') : null);

const emptyVoiceChange: VoiceChangeState = {
    activeIndex: null,
    source: null,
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
        model: TURBO,
        sample_mode: false,
        sample_query: "",
        isGenerating: false,
        jobKind: null,
        taskId: null,
        status: "idle",
        progress: 0,
        stage: '',
        output_files: [],
        error: null,
        notice: null,
        imageFile: null,
        isAnalyzing: false,
        theme: "",
        seed: 1,
        task_type: "text2music",
        coverAudioSourceType: 'upload',
        coverAudioUrl: '',
        coverAudioFile: null,
        audio_cover_strength: 0.8,
        coverLyricsMode: 'custom',
        isExtractingLyrics: false,
        isStructuringLyrics: false,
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
        vocalLevelDb: 3,
        masterOverlay: false,
        useVoiceConversionOverlay: false,
        voiceConversionReferenceFile: null,
        voiceConversionDiffusionSteps: 50,
        voiceConversionPitchShift: 0,
        normalizeLyricsOverlay: true,
        lyricsScriptOverlay: 'kana',
        repeatChorusOverlay: true,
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
        healthError: null,
        loadedModels: null
    });
    const [voiceChange, setVoiceChange] = useState<VoiceChangeState>(emptyVoiceChange);
    const [isDownloading, setIsDownloading] = useState(false);

    const stopWatch = useRef<(() => void) | null>(null);
    const stopVoiceWatch = useRef<(() => void) | null>(null);
    const busy = useRef(false);                                   // 二重に始めないため (state は次の描画まで変わらない)
    const run = useRef(0);                                        // 何回目の生成か。中止した回の続きを捨てる
    const voiceRun = useRef(0);
    const uploaded = useRef(new WeakMap<File, string>());         // 同じファイルを何度も送らない
    const fetched = useRef<{ url: string; path: string } | null>(null);      // 同じ URL を何度も取りに行かない
    const profileFromSource = useRef(false);                      // BPM・キーは今の音源を解析して入れたものか
    const sourceTurn = useRef(0);                                 // 何番目に選んだ音源か。前の音源の解析結果を捨てる

    useEffect(() => () => {
        stopWatch.current?.();
        stopVoiceWatch.current?.();
    }, []);

    // ── ACE-Step が使えるか・どのモデルを読み込んでいるか ──
    useEffect(() => {
        let misses = 0;
        const checkHealth = async () => {
            try {
                const { models } = await acestepApi.health();
                misses = 0;
                const loaded = Array.isArray(models) && models.length > 0 ? models : null;
                setState(prev => {
                    const next = { ...prev, isAceStepReady: true, healthError: null, loadedModels: loaded };
                    // 読み込んでいないモデルを頼んでも別のモデルで生成されるので、使えるモデルを選んでおく
                    if (loaded && !loaded.includes(prev.model) && !BASE_ONLY.includes(prev.task_type)) {
                        return withModel(next, loaded.includes(TURBO) ? TURBO : loaded[0]);
                    }
                    return next;
                });
            } catch (err: any) {
                misses += 1;
                // 503 は ACE-Step がまだ応答しない。モデルを読み込んでいる間も、起動していないときも同じ応答になる
                const waiting = err instanceof ApiError && err.status === 503;
                // 生成中は応答が遅れることがある。1 回だけの失敗では「使えない」としない
                setState(prev => (prev.isAceStepReady && misses < 2 ? prev : {
                    ...prev,
                    isAceStepReady: false,
                    healthError: waiting ? 'ACE-Step の応答を待っています'
                        : err instanceof ApiError ? 'ACE-Step がエラーを返しています'
                            : 'アプリのサーバーに接続できません'
                }));
            }
        };

        checkHealth();
        const interval = setInterval(checkHealth, state.isAceStepReady ? 30000 : 5000);
        return () => clearInterval(interval);
    }, [state.isAceStepReady]);

    // 歌付与などは Base モデルでしか動かない。選んだときに切り替える
    useEffect(() => {
        if (BASE_ONLY.includes(state.task_type) && state.model !== BASE) {
            setState(prev => withModel(prev, BASE));
        }
    }, [state.task_type, state.model]);

    // 音源を替えたら、前の音源を解析して入れた BPM・キーは使えない
    useEffect(() => {
        sourceTurn.current += 1;
        if (!profileFromSource.current) return;
        profileFromSource.current = false;
        setState(prev => ({ ...prev, bpm: null, keyScale: '' }));
    }, [state.coverAudioFile, state.coverAudioUrl, state.coverAudioSourceType]);

    // ── 生成の進み具合を追う ──
    const settle = useCallback((job: RunningJob, task: TaskSnapshot) => {
        runningTask.clear(RUNNING_KEY);
        busy.current = false;
        const done = { isGenerating: false, stage: '', processingTime: (Date.now() - job.startTime) / 1000 };
        if (task.status === 'cancelled') {
            setState(prev => ({ ...prev, ...done, status: 'cancelled', progress: 0 }));
            return;
        }
        if (task.status !== 'completed') {
            setState(prev => ({ ...prev, ...done, status: 'failed', error: task.error || '生成に失敗しました。' }));
            return;
        }
        const files = job.kind === 'overlay' ? overlayFiles(task.result) : engineFiles(task.output_files);
        setState(prev => ({
            ...prev,
            ...done,
            status: 'completed',
            progress: 100,
            output_files: files,
            overlayResult: job.kind === 'overlay' ? overlayResultOf(job.taskId, task.result) : null,
            // 声質変換だけ失敗して AI の歌声のまま仕上がった場合などは、サーバーが warnings で知らせる
            notice: job.kind === 'overlay' ? warningsOf(task.result) : null,
            error: files.length === 0 ? '生成は終わりましたが、音声ファイルを受け取れませんでした。' : null,
        }));

        if (job.postProcess && files.length > 0) {
            const first = task.output_files[0];
            acestepApi.postProcess({ file_url: first.url, ...job.postProcess }).then(post => {
                if (!post.url) return;
                setState(prev => (prev.output_files !== files ? prev : {          // 別の結果を開いていたら足さない
                    ...prev,
                    output_files: [{ ...first, url: toApiUrl(post.url), label: '前後を整えた版（無音カット・フェード）' }, ...files]
                }));
            }).catch((e: any) => {
                setState(prev => ({ ...prev, notice: `無音カットとフェードはできませんでした: ${e?.message ?? e}` }));
            });
        }
        if (job.withSource && files.length > 0) {
            // できた音に元の歌は残らないので、元のトラックを重ねた版を先頭に足す
            const show = (change: Partial<AceStepState>) => setState(prev => (prev.output_files !== files ? prev : { ...prev, ...change }));
            const failed = (reason: string) => show({ notice: `元のトラックを重ねた版は作れませんでした: ${reason}` });
            show({ notice: '元のトラックを重ねた版を作っています。1 分ほどかかります。' });
            acestepApi.withSource(job.taskId).then(({ task_id }) => {
                stopWatch.current = watchTask(`/task/${task_id}`, step => {
                    if (!isFinal(step.status)) return;
                    if (step.status === 'completed') show({ notice: null, output_files: engineFiles(step.result?.files) });
                    else failed(step.error || '途中で止まりました');
                });
            }).catch((e: any) => failed(e?.message ?? String(e)));
        }
    }, []);

    const follow = useCallback((job: RunningJob) => {
        stopWatch.current?.();
        busy.current = true;
        runningTask.save(RUNNING_KEY, job);
        setState(prev => ({ ...prev, jobKind: job.kind }));
        const path = job.kind === 'overlay' ? `/task/${job.taskId}` : `/acestep/status/${job.taskId}`;
        stopWatch.current = watchTask(path, task => {
            if (isFinal(task.status)) {
                settle(job, task);
                return;
            }
            setState(prev => ({
                ...prev,
                isGenerating: true,
                status: 'processing',
                taskId: job.taskId,
                startTime: job.startTime,
                progress: Math.max(0, Math.min(100, task.progress ?? prev.progress)),
                stage: job.kind === 'overlay'
                    ? overlayStage(task.stage)
                    : ENGINE_STAGES[task.stage ?? ''] ?? task.stage ?? '生成中',
            }));
        });
    }, [settle]);

    // ページを開き直したとき、走らせていた生成の続きを追う
    useEffect(() => {
        const job = runningTask.load<RunningJob>(RUNNING_KEY);
        if (job?.taskId) {
            setState(prev => ({ ...prev, isGenerating: true, status: 'processing', stage: '前回の生成の続きを確認しています', startTime: job.startTime }));
            follow(job);
        }
    }, [follow]);

    // ── 元になる音源 ──
    const upload = async (file: File): Promise<string> => {
        const known = uploaded.current.get(file);
        if (known) return known;
        const { path } = await acestepApi.uploadSource(file);
        uploaded.current.set(file, path);
        return path;
    };

    const resolveSource = async (): Promise<{ path: string; name: string } | null> => {
        if (state.coverAudioSourceType === 'upload') {
            return state.coverAudioFile ? { path: await upload(state.coverAudioFile), name: state.coverAudioFile.name } : null;
        }
        const url = state.coverAudioUrl.trim();
        if (!url) return null;
        if (fetched.current?.url !== url) {
            setState(prev => ({ ...prev, isDownloadingSource: true }));
            try {
                fetched.current = { url, path: (await acestepApi.downloadUrl(url)).path };
            } finally {
                setState(prev => ({ ...prev, isDownloadingSource: false }));
            }
        }
        return { path: fetched.current.path, name: url };
    };

    /** 渡してある音源を使わず、次は送り直す (サーバー側で消されていた場合に備える)。 */
    const forgetSource = () => {
        if (state.coverAudioFile) uploaded.current.delete(state.coverAudioFile);
        fetched.current = null;
    };

    /** 歌付与が各セクションを歌う位置。始める前に確かめる。 */
    const planOverlay = async (lyrics: string): Promise<OverlayPlan> => {
        const source = await resolveSource();
        if (!source) throw new Error('先に伴奏の音源を選んでください。');
        try {
            return await acestepApi.planOverlay({ instrumental_url: source.path, lyrics, repeat_chorus: state.repeatChorusOverlay });
        } catch (err) {
            forgetSource();
            throw err;
        }
    };

    // ── 生成 ──
    const handleGenerate = async () => {
        if (busy.current) return;
        busy.current = true;
        const thisRun = ++run.current;
        const abandoned = () => thisRun !== run.current;
        const isOverlay = state.task_type === 'vocal_overlay';
        const startTime = Date.now();
        setState(prev => ({
            ...prev, isGenerating: true, jobKind: isOverlay ? 'overlay' : 'engine', status: 'starting', stage: '準備しています', progress: 0, error: null, notice: null,
            startTime, processingTime: undefined, output_files: [], overlayResult: null
        }));

        try {
            await acestepApi.health().catch(() => {
                throw new Error('ACE-Step に接続できません。起動してから 1〜2 分は、モデルの読み込みで待ちます。');
            });
            const source = NEEDS_SOURCE.includes(state.task_type) ? await resolveSource() : null;
            if (NEEDS_SOURCE.includes(state.task_type) && !source) {
                throw new Error(isOverlay
                    ? '楽器音源（インストゥルメンタル）をアップロード、またはURLで指定してください。'
                    : '元になる音源をアップロード、またはURLで指定してください。');
            }
            const prompt = STYLE_PRESETS[state.stylePreset] + state.prompt;

            let taskId: string;
            if (isOverlay) {
                if (state.useVoiceConversionOverlay && !state.voiceConversionReferenceFile) {
                    throw new Error('声質変換を使うには参照音声（お手本にしたい声）をアップロードしてください。');
                }
                const reference = state.useVoiceConversionOverlay && state.voiceConversionReferenceFile
                    ? await upload(state.voiceConversionReferenceFile) : null;
                if (abandoned()) return;
                taskId = (await acestepApi.generateVocalsOverlay({
                    instrumental_url: source!.path,
                    source_name: source!.name,
                    prompt,
                    lyrics: state.lyrics,
                    language: state.language,
                    takes: state.overlayTakes,
                    mode: state.overlayMode,
                    max_takes: Math.max(state.overlayTakes, state.overlayMaxTakes),
                    vocal_level_db: state.vocalLevelDb,
                    master: state.masterOverlay,
                    inference_steps: state.inference_steps,
                    guidance_scale: state.guidance_scale,
                    shift: state.shift,
                    infer_method: state.infer_method,
                    seed: state.useRandomSeed ? -1 : state.seed,
                    use_voice_conversion: !!reference,
                    reference_audio_path: reference,
                    vc_diffusion_steps: state.voiceConversionDiffusionSteps,
                    vc_pitch_shift: state.voiceConversionPitchShift,
                    normalize_lyrics: state.normalizeLyricsOverlay,
                    lyrics_script: state.lyricsScriptOverlay,
                    repeat_chorus: state.repeatChorusOverlay,
                })).task_id;
            } else {
                if (abandoned()) return;
                taskId = (await acestepApi.generate({
                    ...state,
                    prompt,
                    src_audio_path: source?.path ?? null,
                    reference_audio_path: state.useAdg && source ? source.path : null,
                    // lego / complete は元の音源を直接聴かせる。thinking = true だと、音源を聴けない LM の計画をなぞってしまう
                    thinking: ['lego', 'complete'].includes(state.task_type) ? false : state.thinking
                })).task_id;
            }
            if (!taskId) throw new Error('処理の番号を受け取れませんでした。もう一度試してください。');
            if (abandoned()) {                                     // 送っている間に中止された
                if (isOverlay) await acestepApi.cancelTask(taskId).catch(() => undefined);
                return;
            }
            follow({
                kind: isOverlay ? 'overlay' : 'engine',
                taskId,
                startTime,
                ...(state.task_type === 'repaint' && state.autoTrim
                    ? { postProcess: { fade_duration: state.fadeDuration, auto_trim: true } } : {}),
                ...(state.task_type === 'complete' ? { withSource: true } : {})
            });
        } catch (err: any) {
            if (abandoned()) return;
            busy.current = false;
            forgetSource();
            setState(prev => ({ ...prev, isGenerating: false, status: 'failed', stage: '', error: err?.message || '生成を始められませんでした。' }));
        }
    };

    /** 歌付与は本当に中止する。ACE-Step に頼んだ生成は途中で止める手段が無いので、待つのをやめるだけ。 */
    const handleCancel = async () => {
        run.current += 1;
        const job = runningTask.load<RunningJob>(RUNNING_KEY);
        if (job?.kind === 'overlay') await acestepApi.cancelTask(job.taskId).catch(() => undefined);
        stopWatch.current?.();
        runningTask.clear(RUNNING_KEY);
        busy.current = false;
        setState(prev => ({
            ...prev, isGenerating: false, status: 'cancelled', stage: '', progress: 0,
            notice: job?.kind === 'engine' ? '待つのをやめました。ACE-Step 側の生成は最後まで続くので、次の生成はその後に始まります。' : null
        }));
    };

    // ── 歌付与の結果 ──
    // 自動で選ばれたテイクの代わりに、別のテイクでミックスし直す (再生成はしない)。
    const handleSelectOverlayTake = async (take: number) => {
        const current = state.overlayResult;
        if (!current || state.isSelectingOverlayTake || current.takes.find(t => t.take === take)?.selected) return;
        setState(prev => ({ ...prev, isSelectingOverlayTake: true, error: null }));
        try {
            const r = await acestepApi.selectOverlayTake(current.taskId, take);
            setState(prev => (prev.overlayResult !== current ? { ...prev, isSelectingOverlayTake: false } : {     // 別の結果を開いていたら差し替えない
                ...prev,
                isSelectingOverlayTake: false,
                output_files: overlayFiles(r),
                overlayResult: overlayResultOf(current.taskId, r),
                notice: warningsOf(r),
            }));
        } catch (err: any) {
            setState(prev => ({ ...prev, isSelectingOverlayTake: false, error: err?.message || 'テイクの差し替えに失敗しました。' }));
        }
    };

    /** 履歴から、前に作った結果を開く。 */
    const handleOpenRun = async (past: PastRun) => {
        if (busy.current) return;
        try {
            const overlay = past.kind === 'overlay' ? (await acestepApi.getOverlayRun(past.taskId)).result : null;
            setState(prev => ({
                ...prev,
                status: 'completed',
                error: null,
                processingTime: undefined,
                output_files: overlay ? overlayFiles(overlay) : engineFiles(past.files),
                overlayResult: overlay ? overlayResultOf(past.taskId, overlay) : null,
                notice: warningsOf(overlay),
            }));
        } catch (err: any) {
            setState(prev => ({ ...prev, error: err?.message || '結果を開けませんでした。' }));
        }
    };

    // ── できた曲の声を別の声に替える ──
    const followVoice = (taskId: string, onDone: (result: any) => Partial<VoiceChangeState>, onFail: Partial<VoiceChangeState>) => {
        stopVoiceWatch.current?.();
        stopVoiceWatch.current = watchTask(`/task/${taskId}`, task => {
            if (!isFinal(task.status)) {
                setVoiceChange(prev => ({ ...prev, progress: task.progress ?? prev.progress }));
            } else if (task.status === 'completed') {
                setVoiceChange(prev => ({ ...prev, progress: 100, error: null, ...onDone(task.result ?? {}) }));
            } else {
                setVoiceChange(prev => ({ ...prev, ...onFail, error: task.error || (task.status === 'cancelled' ? '中止しました。' : '処理に失敗しました。') }));
            }
        });
    };

    const handleStartVoiceChange = async (audioUrl: string, idx: number, title?: string) => {
        if (voiceChange.source === audioUrl && voiceChange.status !== 'failed') {       // 同じ曲を開き直した → 続きから
            setVoiceChange(prev => ({ ...prev, activeIndex: idx }));
            return;
        }
        let originalWebPath = audioUrl;
        try {
            const urlObj = new URL(audioUrl);
            originalWebPath = urlObj.searchParams.get('path') || urlObj.pathname;
        } catch {
            /* 絶対 URL でなければそのまま使う */
        }
        stopVoiceWatch.current?.();
        const thisRun = ++voiceRun.current;
        setVoiceChange(prev => ({
            ...emptyVoiceChange,
            diffusionSteps: prev.diffusionSteps,
            pitchShift: prev.pitchShift,
            activeIndex: idx,
            source: audioUrl,
            status: 'separating',
            originalUrl: originalWebPath,
            songTitle: title
        }));
        try {
            const { task_id } = await acestepApi.separate(originalWebPath);
            if (thisRun !== voiceRun.current) return;
            setVoiceChange(prev => ({ ...prev, taskId: task_id }));
            followVoice(task_id, result => ({
                status: 'ready',
                vocalsUrl: toApiUrl(result.vocals_url),
                instrumentalUrl: toApiUrl(result.instrumental_url ?? result.vocals_url?.replace('vocals.mp3', 'instrumental.mp3')),
            }), { status: 'failed' });
        } catch (err: any) {
            if (thisRun === voiceRun.current) setVoiceChange(prev => ({ ...prev, status: 'failed', error: err?.message }));
        }
    };

    const handleConvertAndMerge = async () => {
        if (!voiceChange.instrumentalUrl || !voiceChange.vocalsUrl || !voiceChange.newVocalsFile || voiceChange.status === 'converting') return;
        const thisRun = voiceRun.current;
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

            const { task_id } = await acestepApi.voiceConvert(formData);
            if (thisRun !== voiceRun.current) return;
            setVoiceChange(prev => ({ ...prev, taskId: task_id }));
            // 失敗しても分離の結果は使えるので、参照音声を選ぶ画面に戻す
            followVoice(task_id, result => ({
                status: 'done',
                mergedUrl: toApiUrl(result.merged_url),
                processingTime: result.processing_time
            }), { status: 'ready' });
        } catch (err: any) {
            if (thisRun === voiceRun.current) setVoiceChange(prev => ({ ...prev, status: 'ready', error: err?.message }));
        }
    };

    // ── 入力の手伝い ──
    // 元の音源の BPM・キーを調べ、生成の条件として固定する
    const handleAnalyzeProfile = async () => {
        const turn = sourceTurn.current;
        setState(prev => ({ ...prev, isAnalyzingProfile: true, error: null }));
        try {
            const source = await resolveSource();
            if (!source) throw new Error('先に音源をアップロード、またはURLを指定してください。');
            const profile = await acestepApi.analyzeProfile({ audio_path: source.path });
            if (turn !== sourceTurn.current) {
                setState(prev => ({ ...prev, isAnalyzingProfile: false }));
                return;
            }
            profileFromSource.current = true;
            setState(prev => ({
                ...prev,
                isAnalyzingProfile: false,
                bpm: profile.bpm ?? prev.bpm,
                keyScale: profile.key_scale || prev.keyScale,
            }));
        } catch (err: any) {
            setState(prev => ({ ...prev, isAnalyzingProfile: false, ...(turn === sourceTurn.current && { error: '曲情報の解析に失敗しました: ' + err.message }) }));
        }
    };

    const handleExtractLyrics = async () => {
        const url = state.coverAudioUrl.trim();
        if (!url) {
            setState(prev => ({ ...prev, error: '先に音源の URL を入れてください。' }));
            return;
        }
        const turn = sourceTurn.current;
        setState(prev => ({ ...prev, isExtractingLyrics: true, error: null }));
        try {
            const heard = (await acestepApi.extractLyrics({ url, language: state.language })).lyrics;
            if (!heard?.trim()) throw new Error('この音源からは歌詞を取り出せませんでした。');
            const lyrics = await structureLyrics(heard, state.language);
            if (turn === sourceTurn.current) setState(prev => ({ ...prev, lyrics }));
        } catch (err: any) {
            if (turn === sourceTurn.current) setState(prev => ({ ...prev, error: err?.message || '歌詞の抽出に失敗しました。' }));
        } finally {
            setState(prev => ({ ...prev, isExtractingLyrics: false }));
        }
    };

    // 歌詞に [Verse] [Chorus] などの区切りを付ける (Gemini)
    const handleStructureLyrics = async () => {
        const sent = state.lyrics;
        if (!sent.trim()) return;
        setState(prev => ({ ...prev, isStructuringLyrics: true, error: null }));
        try {
            const { lyrics } = await geminiApi.structureLyrics({ lyrics: sent, language: state.language, model_name: DEFAULT_GEMINI_MODEL });
            if (lyrics?.trim()) setState(prev => (prev.lyrics === sent ? { ...prev, lyrics }
                : { ...prev, notice: '待っている間に歌詞が書き換えられたので、区切りを付けた歌詞は反映しませんでした。' }));
        } catch (err: any) {
            setState(prev => ({ ...prev, error: '歌詞の区切りを付けられませんでした: ' + err.message }));
        } finally {
            setState(prev => ({ ...prev, isStructuringLyrics: false }));
        }
    };

    const handleAnalyzeImage = async () => {
        if (!state.imageFile) return;
        setState(prev => ({ ...prev, isAnalyzing: true, error: null }));
        try {
            const result = await generateSunoPrompt(state.prompt || "Analyze this image", "", state.imageFile, GenerationMode.AUTO, { searchEngine: 'none', modelName: DEFAULT_GEMINI_MODEL }, state.theme);
            const best = result.bestSelection;
            if (!best?.style && !best?.content) throw new Error('画像から曲の案を作れませんでした。');
            setState(prev => ({ ...prev, prompt: best.style || prev.prompt, lyrics: best.content || prev.lyrics }));
        } catch (err: any) {
            setState(prev => ({ ...prev, error: '画像の解析に失敗しました: ' + err.message }));
        } finally {
            setState(prev => ({ ...prev, isAnalyzing: false }));
        }
    };

    const handleDownloadFile = async (url: string, filename: string) => {
        if (!url || isDownloading) return;
        setIsDownloading(true);
        try {
            await downloadFile(url, filename);
        } catch (err: any) {
            setState(prev => ({ ...prev, error: err?.message || 'ダウンロードできませんでした。' }));
        } finally {
            setIsDownloading(false);
        }
    };

    return {
        state,
        setState,
        voiceChange,
        setVoiceChange,
        planOverlay,
        handleGenerate,
        handleCancel,
        handleSelectOverlayTake,
        handleOpenRun,
        handleStartVoiceChange,
        handleConvertAndMerge,
        handleExtractLyrics,
        handleStructureLyrics,
        handleAnalyzeProfile,
        handleDownloadFile,
        handleAnalyzeImage,
        isDownloading
    };
};
