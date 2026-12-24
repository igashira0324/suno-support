import React, { useState, useRef, useEffect, useCallback } from 'react';
import {
    Music, Upload, Wand2, Download, ChevronRight, Info, Zap, Radio,
    RefreshCw, Mic, Disc, SquareSlash, AlertTriangle, CheckCircle2, XCircle, ScrollText,
} from 'lucide-react';
import { apiClient, isFinal, runningTask, toApiUrl, watchTask } from '../api/client';
import DownloadButton from './DownloadButton';
import NumberField from './NumberField';
import { clock } from '../clock';

// ── Types ────────────────────────────────────────────────────────────────────

interface Preset {
    id: string;
    name: string;
    description: string;
    style: string;
    vocal_gender: string;
    recommended_cot: string;
}

interface Analysis {
    upload_id: string;
    upload_path: string;
    file_name: string;
    duration: number;
    bpm: number;
    key: string;
    chords: string[];
    analysis_status: 'ok' | 'fallback';
    warning?: string | null;
}

interface CudaDevice {
    id: number;
    name: string;
    memory_gib: number;
    compute_capability: [number, number];
}

interface Health {
    install: {
        kit_dir: string;
        yue2_ready: boolean;
        sheetsage2_ready: boolean;
        components: Record<string, boolean>;
        setup_command: string;
        runtime: { budget_gib: number; offload_ar: boolean; quantization: string; backend: string; offline: boolean };
    };
    doctor: {
        dependencies_ready?: boolean;
        versions?: Record<string, string | null>;
        cuda?: CudaDevice[];
        model?: string;
        vae?: string;
    } | null;
    warnings: string[];
}

/** Shape of `GET /task/{id}` for every YuE2 task. */
interface TaskState<R> {
    status: 'processing' | 'completed' | 'failed' | 'cancelled';
    progress?: number;
    stage?: string;
    error?: string;
    needs_setup?: boolean;
    result?: R;
}

interface TranscribeResult {
    abc_score: string;
    melody_only: boolean;
    /** Set when the Ins melody of a pure instrumental was copied into the Vocal voice (server/abc_score.py). */
    melody_adoption?: Record<string, unknown>;
    /** Lyric morae vs Vocal note counts per section (server/abc_score.py compare_lyrics_to_score). */
    lyrics_fit?: Record<string, unknown>;
    /** Seconds to add to ABC-derived times to reach audio time (SheetSage2 anchors bar 1 to its beat grid). */
    abc_offset_seconds?: number | null;
    warnings: string[];
    processing_time: number;
}

interface PlanResult {
    abc_score: string;
    cot_mode: string;
    seed: number;
    truncated: boolean;
    style_used: string;
    processing_time: number;
}

interface GenerateResult {
    audio_url: string;
    master_url: string;
    lossless_url: string;
    vocal_url?: string | null;
    abc_score: string;
    seed: number;
    cot_mode: string;
    blend_mode: 'hybrid' | 'reimagine' | 'vocal_only';
    /** Sample rate of the file actually delivered (hybrid follows the instrumental, not YuE2's 48k). */
    sample_rate: number;
    yue2_sample_rate?: number;
    audio_seconds?: number | null;
    style_used: string;
    engine: string;
    model?: string | null;
    truncated?: Record<string, boolean>;
    yue2_timing?: Record<string, number>;
    /** Hybrid mix diagnostics: trimmed lead, vocal coverage, applied gain (see overlay_on_instrumental). */
    mix?: Record<string, number | string | boolean>;
    /** Vocal separation model actually used (Mel-Band RoFormer by default, htdemucs_ft as fallback). */
    separator?: string | null;
    /** The vocal stem after lyric/onset alignment and the manual offset, before mixing (for a DAW). */
    aligned_vocal_url?: string | null;
    /** Lyrics as sent to YuE2 after reading normalization; the editor keeps the original. */
    lyrics_used?: string;
    lyrics_changes?: string[];
    lyrics_fit?: Record<string, unknown>;
    warnings: string[];
    processing_time: number;
}

interface RemixResult {
    task_id: string;
    version: number;
    audio_url: string;
    lossless_url: string;
    aligned_vocal_url?: string | null;
    sample_rate: number;
    mix: Record<string, number | string | boolean>;
    warnings: string[];
}

type Step = 'upload' | 'lyrics' | 'score' | 'generate';
/** How the vocal stem is placed on the instrumental (server/vocal_align.py). */
type AlignMode = 'lyrics' | 'onset' | 'none';

/** 生成を頼んだときの入力。ページを開き直したときに、欄を元どおりに埋めるために残す。 */
interface GenerateSettings {
    analysis: Analysis | null;
    style: string;
    lyrics: string;
    cotMode: 'full' | 'melody' | 'off';
    blendMode: 'hybrid' | 'reimagine' | 'vocal_only';
    abcScore: string;
    abcOffsetSeconds: number | null;
    normalizeLyrics: boolean;
    lyricsKana: boolean;
}

const STEPS: { key: Step; label: string; icon: React.ReactNode }[] = [
    { key: 'upload', label: 'インスト解析', icon: <Upload className="w-4 h-4" /> },
    { key: 'lyrics', label: '歌詞 & スタイル', icon: <Mic className="w-4 h-4" /> },
    { key: 'score', label: 'ABC 譜 (採譜/プラン)', icon: <Radio className="w-4 h-4" /> },
    { key: 'generate', label: '生成 & ミックス', icon: <Disc className="w-4 h-4" /> },
];

const DEFAULT_LYRICS = `[Verse]
光の中で目覚めて
静かな朝が始まる
遠い記憶が揺れている
君の笑顔を思いながら

[Chorus]
走り出せ この道を
夢の向こうへ飛び立て
たとえ何が変わっても
ここにいるよ ずっと`;

// ── Helpers ──────────────────────────────────────────────────────────────────

const RUNNING_KEY = 'yue2';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

const extensionOf = (url: string) => url.split('.').pop() ?? 'mp3';

// ── Sub-components ───────────────────────────────────────────────────────────

const StepBadge: React.FC<{ step: typeof STEPS[0]; active: boolean; done: boolean; onClick: () => void }> = ({ step, active, done, onClick }) => (
    <button
        onClick={onClick}
        className={`flex items-center gap-2 px-3 py-2 rounded-lg text-xs font-bold transition-all whitespace-nowrap
            ${active ? 'bg-emerald-600 text-white shadow-lg shadow-emerald-500/25' : ''}
            ${done && !active ? 'text-emerald-400 hover:bg-emerald-900/30' : ''}
            ${!done && !active ? 'text-slate-400 cursor-default' : ''}`}
        disabled={!done && !active}
    >
        {done && !active ? <span className="text-emerald-400">✓</span> : step.icon}
        {step.label}
    </button>
);

/** 試聴と保存。files は保存できる形式 (試聴用の MP3、可逆の WAV など)。 */
const AudioPlayer: React.FC<{
    label: string; url: string; files: { url?: string | null; name: string; label: string }[];
}> = ({ label, url, files }) => (
    <div className="bg-slate-900/50 border border-emerald-500/20 rounded-xl p-3 space-y-2">
        <p className="text-xs font-semibold text-slate-300">{label}</p>
        <audio controls preload="none" src={toApiUrl(url)} className="w-full h-10" />
        <div className="flex flex-wrap gap-2">
            {files.filter(f => f.url).map(f => (
                <DownloadButton key={f.url} url={f.url!} filename={`${f.name}.${extensionOf(f.url!)}`}
                    className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-slate-700 text-[11px] text-slate-300 hover:border-emerald-500/50 hover:text-emerald-300 transition-colors">
                    <Download className="w-3 h-3" />{f.label}（{extensionOf(f.url!).toUpperCase()}）
                </DownloadButton>
            ))}
        </div>
    </div>
);

const TaskProgress: React.FC<{ label: string; progress: number; stage?: string; onCancel?: () => void }> = ({ label, progress, stage, onCancel }) => (
    <div className="p-4 bg-slate-900/60 border border-emerald-500/20 rounded-xl space-y-2">
        <div className="flex items-center justify-between gap-3">
            <p className="text-xs font-bold text-emerald-400 flex items-center gap-2">
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />{label}
            </p>
            <div className="flex items-center gap-3">
                <span className="text-xs font-mono text-slate-400">{progress}%</span>
                {onCancel && (
                    <button onClick={onCancel} className="text-[10px] text-slate-400 hover:text-red-400 underline underline-offset-2">
                        中断
                    </button>
                )}
            </div>
        </div>
        <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
            <div className="h-full bg-emerald-500 transition-all duration-500" style={{ width: `${Math.max(2, progress)}%` }} />
        </div>
        {stage && <p className="text-[10px] text-slate-400">{stage}</p>}
    </div>
);

const WarningList: React.FC<{ items: string[] }> = ({ items }) =>
    items.length === 0 ? null : (
        <ul className="space-y-1">
            {items.map((w, i) => (
                <li key={`${i}-${w.slice(0, 24)}`} className="text-[10px] text-amber-400/90 flex gap-1.5">
                    <AlertTriangle className="w-3 h-3 shrink-0 mt-0.5" /><span>{w}</span>
                </li>
            ))}
        </ul>
    );

/** Hybrid mix controls, shared by the pre-generation settings and the post-generation remix panel. */
const MixControls: React.FC<{
    vocalGain: number; setVocalGain: (v: number) => void;
    vocalOffset: number; setVocalOffset: (v: number) => void;
    autoLevel: boolean; setAutoLevel: (v: boolean) => void;
    levelRatio: number; setLevelRatio: (v: number) => void;
    master: boolean; setMaster: (v: boolean) => void;
    alignMode: AlignMode; setAlignMode: (v: AlignMode) => void;
    tempoCorrection: boolean; setTempoCorrection: (v: boolean) => void;
}> = p => (
    <div className="space-y-3">
        <div>
            <div className="flex justify-between text-[10px] text-slate-400 mb-1">
                <span>ボーカル音量</span><span>{(p.vocalGain * 100).toFixed(0)}%</span>
            </div>
            <input type="range" min={0} max={2} step={0.05} value={p.vocalGain}
                onChange={e => p.setVocalGain(Number(e.target.value))} className="w-full accent-emerald-500" />
        </div>
        <label className="flex items-center gap-2 text-[10px] text-slate-400">
            <input type="checkbox" checked={p.autoLevel} onChange={e => p.setAutoLevel(e.target.checked)} className="accent-emerald-500" />
            歌声レベルをインストに自動整合(有声区間のRMS基準。分離後の歌声は控えめなため推奨)
        </label>
        {p.autoLevel && (
            <div>
                <div className="flex justify-between text-[10px] text-slate-400 mb-1">
                    <span>目標比(インスト = 1.0)</span><span>{p.levelRatio.toFixed(2)}</span>
                </div>
                <input type="range" min={0.5} max={2} step={0.05} value={p.levelRatio}
                    onChange={e => p.setLevelRatio(Number(e.target.value))} className="w-full accent-emerald-500" />
            </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
            <label className="text-[10px] text-slate-400 whitespace-nowrap">歌い出しの整列</label>
            <select value={p.alignMode} onChange={e => p.setAlignMode(e.target.value as AlignMode)}
                className="bg-slate-900/50 border border-slate-700 rounded-lg px-2 py-1 text-xs text-slate-200 focus:outline-none focus:border-emerald-500/60">
                <option value="lyrics">歌詞で合わせる（Whisper で歌い出しを探し、譜面の時刻に揃える）</option>
                <option value="onset">先頭の無声部をトリム</option>
                <option value="none">そのまま重ねる</option>
            </select>
            {p.alignMode === 'lyrics' && (
                <label className="flex items-center gap-1.5 text-[10px] text-slate-400">
                    <input type="checkbox" checked={p.tempoCorrection} onChange={e => p.setTempoCorrection(e.target.checked)} className="accent-emerald-500" />
                    テンポも譜面に合わせる（±15% まで）
                </label>
            )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
            <label className="text-[10px] text-slate-400 whitespace-nowrap">歌い出しオフセット(秒)</label>
            <NumberField step={0.1} value={p.vocalOffset} onCommit={v => p.setVocalOffset(v ?? 0)}
                className="w-24 bg-slate-900/50 border border-slate-700 rounded-lg px-2 py-1 text-xs font-mono text-slate-200 focus:outline-none focus:border-emerald-500/60" />
            <span className="text-[10px] text-slate-400">整列のあとにさらにずらす。＋で遅らせ、−で早める</span>
        </div>
        <label className="flex items-center gap-2 text-[10px] text-slate-400">
            <input type="checkbox" checked={p.master} onChange={e => p.setMaster(e.target.checked)} className="accent-emerald-500" />
            元インストを基準にマスタリングする (matchering)
        </label>
    </div>
);

// ── Main Component ───────────────────────────────────────────────────────────

const YuE2StudioTab: React.FC = () => {
    const [step, setStep] = useState<Step>('upload');
    const [completedSteps, setCompletedSteps] = useState<Set<Step>>(new Set(['upload']));

    // Environment
    const [health, setHealth] = useState<Health | null>(null);
    const [healthLoading, setHealthLoading] = useState(true);
    const [healthError, setHealthError] = useState<string | null>(null);

    // Upload / analysis
    const [isDragging, setIsDragging] = useState(false);
    const [isUploading, setIsUploading] = useState(false);
    const [analysis, setAnalysis] = useState<Analysis | null>(null);
    const [uploadError, setUploadError] = useState<string | null>(null);
    const fileInputRef = useRef<HTMLInputElement>(null);

    // Lyrics / style
    const [lyrics, setLyrics] = useState(DEFAULT_LYRICS);
    const [style, setStyle] = useState('');
    const [cotMode, setCotMode] = useState<'full' | 'melody' | 'off'>('melody');
    const [blendMode, setBlendMode] = useState<'hybrid' | 'reimagine' | 'vocal_only'>('hybrid');
    const [presets, setPresets] = useState<Preset[]>([]);
    const [selectedPreset, setSelectedPreset] = useState('');
    const [vocalGain, setVocalGain] = useState(1.0);
    const [master, setMaster] = useState(false);
    // Japanese lyric preprocessing (server/lyrics_ja.py): particles は/へ/を → わ/え/お and digits read in
    // kana before the text reaches YuE2; lyricsKana additionally sends everything as hiragana.
    const [normalizeLyrics, setNormalizeLyrics] = useState(true);
    const [lyricsKana, setLyricsKana] = useState(false);
    // 歌い出しの整列: lyrics = Whisper で歌詞の歌い出しを譜面に合わせる / onset = 無声部トリム / none
    const [alignMode, setAlignMode] = useState<AlignMode>('lyrics');
    const [tempoCorrection, setTempoCorrection] = useState(true);
    // SheetSage2 の譜面と音声の時刻差（採譜結果から）。プランナの譜面では null。
    const [abcOffsetSeconds, setAbcOffsetSeconds] = useState<number | null>(null);
    const [vocalOffset, setVocalOffset] = useState(0);
    const [autoLevel, setAutoLevel] = useState(true);
    const [levelRatio, setLevelRatio] = useState(1.0);
    const [seedText, setSeedText] = useState('');

    // Remix (re-overlay an existing task's vocal stem without regenerating)
    const [genTaskId, setGenTaskId] = useState<string | null>(null);
    const [remixing, setRemixing] = useState(false);
    const [remixError, setRemixError] = useState<string | null>(null);

    // Score (SheetSage2 transcription / YuE2 planner)
    const [abcScore, setAbcScore] = useState('');
    const [abcOrigin, setAbcOrigin] = useState<'none' | 'sheetsage2' | 'planner' | 'manual'>('none');

    // Tasks
    const [transcribeTask, setTranscribeTask] = useState<TaskState<TranscribeResult> | null>(null);
    const [planTask, setPlanTask] = useState<TaskState<PlanResult> | null>(null);
    const [genTask, setGenTask] = useState<TaskState<GenerateResult> | null>(null);
    const [genError, setGenError] = useState<string | null>(null);       // 頼むところで断られた。前の結果は残す
    const activeTaskId = useRef<string | null>(null);
    const stopWatch = useRef<(() => void) | null>(null);
    const busy = transcribeTask?.status === 'processing' || planTask?.status === 'processing' || genTask?.status === 'processing';

    const refreshHealth = useCallback(async (refresh = false) => {
        setHealthLoading(true);
        setHealthError(null);
        try {
            setHealth(await apiClient.get<Health>(`/api/yue2/health${refresh ? '?refresh=true' : ''}`));
        } catch (err) {
            setHealthError(message(err));
        } finally {
            setHealthLoading(false);
        }
    }, []);

    useEffect(() => {
        refreshHealth();
        apiClient.get<{ presets?: Preset[] }>('/api/yue2/presets')
            .then(d => setPresets(d.presets || []))
            .catch(err => console.error('[YuE2] プリセット読み込みに失敗しました:', err));
    }, [refreshHealth]);

    /** `/task/{id}` を、終わるまで見続ける。show は途中経過も受け取り、done は完成したときだけ呼ばれる。 */
    const follow = useCallback(<R,>(taskId: string, show: (t: TaskState<R>) => void, done?: (result: R) => void) => {
        stopWatch.current?.();
        activeTaskId.current = taskId;
        stopWatch.current = watchTask<TaskState<R>>(`/task/${taskId}`, task => {
            show(task);
            if (!isFinal(task.status)) return;
            activeTaskId.current = null;
            if (task.status === 'completed' && task.result) done?.(task.result);
        });
    }, []);

    const followGeneration = useCallback((taskId: string, settings?: GenerateSettings) => {
        setGenTaskId(taskId);
        runningTask.save(RUNNING_KEY, { taskId, settings });
        follow<GenerateResult>(taskId, task => {
            setGenTask(task);
            if (isFinal(task.status)) runningTask.clear(RUNNING_KEY);
        });
    }, [follow]);

    // 生成は数十分かかることがある。ページを開き直したら続きを追う。画面を離れたら止める
    useEffect(() => {
        const job = runningTask.load<{ taskId: string; settings?: GenerateSettings }>(RUNNING_KEY);
        if (job?.taskId) {
            const s = job.settings;
            if (s) {
                setAnalysis(s.analysis);
                setStyle(s.style);
                setLyrics(s.lyrics);
                setCotMode(s.cotMode);
                setBlendMode(s.blendMode);
                setAbcScore(s.abcScore);
                setAbcOrigin(s.abcScore ? 'manual' : 'none');
                setAbcOffsetSeconds(s.abcOffsetSeconds);
                setNormalizeLyrics(s.normalizeLyrics);
                setLyricsKana(s.lyricsKana);
            }
            setGenTask({ status: 'processing' });
            setCompletedSteps(new Set(s ? ['upload', 'lyrics', 'score', 'generate'] : ['upload', 'generate']));
            setStep('generate');
            followGeneration(job.taskId, s);
        }
        return () => stopWatch.current?.();
    }, [followGeneration]);

    const cancelActiveTask = useCallback(async () => {
        const taskId = activeTaskId.current;
        if (taskId) await apiClient.post(`/task/${taskId}/cancel`, {}).catch(() => undefined);
    }, []);

    const advance = (from: Step, to: Step) => {
        setCompletedSteps(prev => new Set([...prev, from, to]));
        setStep(to);
    };

    // ── Step 1: upload + analysis ────────────────────────────────────────────
    const handleFile = async (file: File) => {
        if (isUploading) return;
        if (busy) {
            setUploadError('処理中です。音源を替えるときは、先に実行中の処理を中断してください。');
            return;
        }
        // ステップを最初からやり直させる (残したままだと ABC 譜なしで「生成 & ミックス」へ飛べてしまう)。
        setCompletedSteps(new Set(['upload']));
        setIsUploading(true);
        setUploadError(null);
        setAnalysis(null);
        setAbcScore('');
        setAbcOrigin('none');
        setAbcOffsetSeconds(null);
        setTranscribeTask(null);
        setPlanTask(null);
        setGenTask(null);
        setGenError(null);
        try {
            const form = new FormData();
            form.append('audio', file);
            setAnalysis(await apiClient.upload<Analysis>('/api/yue2/upload', form));
        } catch (e) {
            setUploadError(message(e));
        } finally {
            setIsUploading(false);
        }
    };

    // ── Step 3: SheetSage2 transcription ─────────────────────────────────────
    const startTranscribe = async () => {
        if (!analysis || busy) return;
        setTranscribeTask({ status: 'processing', progress: 0, stage: '採譜を開始します' });
        try {
            const { task_id } = await apiClient.post<{ task_id: string }>('/api/yue2/transcribe', {
                upload_id: analysis.upload_id,
                melody_only: cotMode !== 'full',
                adopt_instrumental_melody: true,
                lyrics: lyrics.trim() || null,
                style: style.trim() || null,
            });
            follow<TranscribeResult>(task_id, setTranscribeTask, result => {
                setAbcScore(result.abc_score);
                setAbcOrigin('sheetsage2');
                setAbcOffsetSeconds(result.abc_offset_seconds ?? null);
            });
        } catch (e) {
            setTranscribeTask({ status: 'failed', error: message(e) });
        }
    };

    // ── Step 3: YuE2 planner ─────────────────────────────────────────────────
    const startPlan = async () => {
        if (busy) return;
        setPlanTask({ status: 'processing', progress: 0, stage: 'プラン生成を開始します' });
        try {
            const { task_id } = await apiClient.post<{ task_id: string }>('/api/yue2/plan', {
                style, lyrics, cot_mode: cotMode === 'off' ? 'melody' : cotMode,
                seed: seedText.trim() === '' ? null : Number(seedText),
                instrumental_upload_id: analysis?.upload_id ?? null,
                normalize_lyrics: normalizeLyrics,
                lyrics_kana: lyricsKana,
            });
            follow<PlanResult>(task_id, setPlanTask, result => {
                setAbcScore(result.abc_score);
                setAbcOrigin('planner');
                setAbcOffsetSeconds(null);
            });
        } catch (e) {
            setPlanTask({ status: 'failed', error: message(e) });
        }
    };

    // ── Step 4: generate ─────────────────────────────────────────────────────
    /** newSeed: 「別シードで再生成」用。シード欄の値を使わず、サーバーにランダムに選ばせる。 */
    const startGenerate = async (newSeed = false) => {
        if (busy) return;
        const before = genTask;
        setGenError(null);
        setGenTask({ status: 'processing', progress: 0, stage: 'YuE2 生成を開始します' });
        try {
            const { task_id } = await apiClient.post<{ task_id: string }>('/api/yue2/generate', {
                style, lyrics, cot_mode: cotMode,
                abc_score: cotMode === 'off' ? null : (abcScore.trim() || null),
                seed: newSeed || seedText.trim() === '' ? null : Number(seedText),
                instrumental_upload_id: analysis?.upload_id ?? null,
                blend_mode: blendMode,
                vocal_gain: vocalGain,
                master,
                align_onset: true,
                vocal_offset: vocalOffset,
                auto_level: autoLevel,
                level_ratio: levelRatio,
                normalize_lyrics: normalizeLyrics,
                lyrics_kana: lyricsKana,
                adopt_instrumental_melody: true,
                align_mode: alignMode,
                tempo_correction: tempoCorrection,
                abc_offset_seconds: abcOffsetSeconds,
            });
            followGeneration(task_id, { analysis, style, lyrics, cotMode, blendMode, abcScore, abcOffsetSeconds, normalizeLyrics, lyricsKana });
        } catch (e) {
            setGenTask(before?.status === 'completed' ? before : null);
            setGenError(message(e));
        }
    };

    // ── Remix: re-overlay the existing vocal stem (CPU, seconds) ────────────
    // 歌詞・譜面・時刻差は送らない。欄を書き換えた後でも、生成したときのものが使われる。
    const startRemix = async () => {
        if (!genTaskId) return;
        setRemixing(true);
        setRemixError(null);
        try {
            const data = await apiClient.post<RemixResult>('/api/yue2/remix', {
                task_id: genTaskId,
                vocal_gain: vocalGain,
                vocal_offset: vocalOffset,
                align_onset: true,
                auto_level: autoLevel,
                level_ratio: levelRatio,
                master,
                align_mode: alignMode,
                tempo_correction: tempoCorrection,
            });
            setGenTask(prev => (prev && prev.result)
                ? { ...prev, result: { ...prev.result, audio_url: data.audio_url, lossless_url: data.lossless_url, aligned_vocal_url: data.aligned_vocal_url, sample_rate: data.sample_rate, mix: data.mix, warnings: data.warnings } }
                : prev);
        } catch (e) {
            setRemixError(message(e));
        } finally {
            setRemixing(false);
        }
    };

    const install = health?.install;
    const yue2Ready = !!install?.yue2_ready;
    const sheetSageReady = !!install?.sheetsage2_ready;
    const genResult = genTask?.status === 'completed' ? genTask.result : undefined;

    // ── Render ───────────────────────────────────────────────────────────────
    return (
        <div className="max-w-5xl mx-auto px-4 py-8 space-y-6">

            {/* Header */}
            <div className="flex items-start justify-between gap-4">
                <div>
                    <div className="flex items-center gap-3 mb-1">
                        <div className="relative">
                            <Music className="w-7 h-7 text-emerald-400" />
                            <div className="absolute inset-0 blur-sm bg-emerald-500/40 animate-pulse" />
                        </div>
                        <h2 className="text-2xl font-black text-white tracking-tight">YuE <span className="text-emerald-400">2</span> Studio</h2>
                        <span className="text-[10px] font-black uppercase tracking-widest bg-emerald-600/20 border border-emerald-500/30 text-emerald-400 px-2 py-0.5 rounded-full">m-a-p/YuE2-3B</span>
                    </div>
                    <p className="text-sm text-slate-400">
                        インストを <span className="text-emerald-400 font-semibold">SheetSage2</span> で採譜し、
                        <span className="text-emerald-400 font-semibold">YuE2</span> が 48kHz ステレオで歌を付与します
                    </p>
                </div>
                <a href="https://github.com/multimodal-art-projection/YuE" target="_blank" rel="noopener noreferrer"
                    className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-emerald-400 transition-colors border border-slate-700 hover:border-emerald-600/50 rounded-lg px-3 py-1.5 shrink-0">
                    <Info className="w-3.5 h-3.5" /> 公式リポジトリ
                </a>
            </div>

            {/* Environment status */}
            <div className="bg-slate-900/40 border border-slate-700/50 rounded-xl p-4 space-y-3">
                <div className="flex items-center justify-between gap-3">
                    <p className="text-xs font-bold text-slate-400 uppercase tracking-widest flex items-center gap-2">
                        <Zap className="w-3.5 h-3.5 text-emerald-400" /> 実行環境
                    </p>
                    <button onClick={() => refreshHealth(true)} disabled={healthLoading}
                        className="text-[10px] text-slate-400 hover:text-emerald-400 flex items-center gap-1 disabled:opacity-50">
                        <RefreshCw className={`w-3 h-3 ${healthLoading ? 'animate-spin' : ''}`} /> 再診断
                    </button>
                </div>

                {healthError && (
                    <p className="text-xs text-amber-400">実行環境を確認できませんでした（{healthError}）。バックエンドが起動しているか確かめて「再診断」を押してください。</p>
                )}

                <div className="flex flex-wrap gap-2">
                    {install && [
                        { label: 'YuE2-3B', ok: yue2Ready },
                        { label: 'SheetSage2 (採譜)', ok: sheetSageReady },
                    ].map(item => (
                        <span key={item.label}
                            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-bold border ${item.ok
                                ? 'bg-emerald-600/15 border-emerald-500/30 text-emerald-400'
                                : 'bg-red-600/10 border-red-500/30 text-red-400'}`}>
                            {item.ok ? <CheckCircle2 className="w-3 h-3" /> : <XCircle className="w-3 h-3" />}
                            {item.label}{item.ok ? '' : ' 未導入'}
                        </span>
                    ))}
                    {health?.doctor?.cuda?.map(device => (
                        <span key={device.id} className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-bold border bg-slate-800/60 border-slate-600/50 text-slate-300">
                            {device.name} · {device.memory_gib.toFixed(1)}GB · compute {device.compute_capability.join('.')}
                        </span>
                    ))}
                    {install && (
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-mono border bg-slate-800/60 border-slate-600/50 text-slate-400">
                            {install.runtime.backend} / budget {install.runtime.budget_gib}GiB / offload_ar {String(install.runtime.offload_ar)} / {install.runtime.quantization}
                        </span>
                    )}
                </div>

                {!!health?.warnings?.length && <WarningList items={health.warnings} />}

                {install && !yue2Ready && (
                    <div className="p-3 bg-red-900/20 border border-red-500/30 rounded-lg space-y-1">
                        <p className="text-xs font-bold text-red-400">YuE2 が未導入のため生成できません</p>
                        <p className="text-[10px] text-slate-400">次を実行して公式モデルと専用 venv を用意してください（約10GBのダウンロード）:</p>
                        <code className="block text-[10px] font-mono text-emerald-300 bg-slate-950/70 rounded px-2 py-1">{install.setup_command}</code>
                    </div>
                )}
            </div>

            {/* Step navigator */}
            <div className="flex items-center gap-1 bg-slate-900/50 border border-white/5 rounded-xl p-1 overflow-x-auto">
                {STEPS.map((s, i) => (
                    <React.Fragment key={s.key}>
                        <StepBadge step={s} active={step === s.key} done={completedSteps.has(s.key)}
                            onClick={() => { if (completedSteps.has(s.key)) setStep(s.key); }} />
                        {i < STEPS.length - 1 && <ChevronRight className="w-3 h-3 text-slate-400 shrink-0" />}
                    </React.Fragment>
                ))}
            </div>

            {/* ── Step 1: Upload ─────────────────────────────────────────── */}
            {step === 'upload' && (
                <div className="space-y-4">
                    <div className="p-4 bg-emerald-900/10 border border-emerald-500/20 rounded-xl">
                        <h3 className="text-sm font-bold text-emerald-400 mb-1 flex items-center gap-2"><Zap className="w-4 h-4" />インスト音源をアップロード</h3>
                        <p className="text-xs text-slate-400">BPM・キー・コード進行を解析してスタイルプロンプトに反映します。採譜（SheetSage2）は ABC 譜ステップで実行します。最大200MB。</p>
                    </div>

                    <div
                        onDragOver={e => { e.preventDefault(); setIsDragging(true); }}
                        onDragLeave={() => setIsDragging(false)}
                        onDrop={e => { e.preventDefault(); setIsDragging(false); const f = e.dataTransfer.files[0]; if (f) handleFile(f); }}
                        onClick={() => fileInputRef.current?.click()}
                        className={`relative border-2 border-dashed rounded-2xl p-10 text-center cursor-pointer transition-all
                            ${isDragging ? 'border-emerald-400 bg-emerald-900/20 scale-[1.01]' : 'border-slate-700 hover:border-emerald-600/50 hover:bg-emerald-900/5'}`}
                    >
                        <input ref={fileInputRef} type="file" accept="audio/*,.mp3,.wav,.flac,.ogg,.aac,.m4a" className="hidden"
                            onChange={e => { const f = e.target.files?.[0]; e.target.value = ''; if (f) handleFile(f); }} />
                        {isUploading ? (
                            <div className="flex flex-col items-center gap-3">
                                <RefreshCw className="w-10 h-10 text-emerald-400 animate-spin" />
                                <p className="text-sm font-semibold text-emerald-400">アップロード & 音響解析中...</p>
                            </div>
                        ) : (
                            <div className="flex flex-col items-center gap-3">
                                <Upload className="w-10 h-10 text-slate-400" />
                                <p className="text-base font-bold text-slate-300">インスト音源をドロップ、またはクリックして選択</p>
                                <p className="text-xs text-slate-400">MP3 / WAV / FLAC / OGG / AAC / M4A · 最大 200MB</p>
                            </div>
                        )}
                    </div>

                    {analysis?.warning && <WarningList items={[analysis.warning]} />}
                    {uploadError && <p className="text-sm text-red-400 bg-red-900/20 border border-red-500/20 rounded-lg px-4 py-2">⚠️ {uploadError}</p>}

                    {analysis && (
                        <>
                            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                                {[
                                    { label: 'BPM', value: analysis.bpm.toFixed(1) },
                                    { label: 'Key', value: analysis.key },
                                    { label: '尺', value: clock(analysis.duration) },
                                    { label: 'Chords', value: analysis.chords.slice(0, 4).join(' / ') || '—' },
                                ].map(kv => (
                                    <div key={kv.label} className="bg-slate-900/50 border border-emerald-500/10 rounded-xl p-3 text-center">
                                        <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest mb-0.5">{kv.label}</p>
                                        <p className="text-sm font-black text-emerald-400 truncate">{kv.value}</p>
                                    </div>
                                ))}
                            </div>
                            <button onClick={() => advance('upload', 'lyrics')}
                                className="w-full py-3 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-sm transition-all shadow-lg shadow-emerald-500/20">
                                歌詞 & スタイルへ進む <ChevronRight className="w-4 h-4 inline-block" />
                            </button>
                        </>
                    )}

                    <div className="flex justify-center">
                        <button onClick={() => {
                            // hybrid は元インストが必須 (無効化したラジオが選択されたまま残ると必ず 400 になる)。
                            setBlendMode(m => (m === 'hybrid' ? 'reimagine' : m));
                            advance('upload', 'lyrics');
                        }}
                            className="text-xs text-slate-400 hover:text-slate-300 underline underline-offset-2 transition-colors">
                            インストなしで新曲として生成する →
                        </button>
                    </div>
                </div>
            )}

            {/* ── Step 2: Lyrics & Style ─────────────────────────────────── */}
            {step === 'lyrics' && (
                <div className="space-y-5">
                    <div>
                        <p className="text-xs font-bold text-slate-400 uppercase tracking-widest mb-2">ボーカル & スタイルプリセット</p>
                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                            {presets.map(p => (
                                <button key={p.id}
                                    onClick={() => { setStyle(p.style); setCotMode(p.recommended_cot as 'full' | 'melody'); setSelectedPreset(p.id); }}
                                    className={`text-left p-3 rounded-xl border transition-all ${selectedPreset === p.id
                                        ? 'border-emerald-500 bg-emerald-900/20 shadow-md shadow-emerald-500/10'
                                        : 'border-slate-700/50 bg-slate-900/30 hover:border-emerald-600/40'}`}>
                                    <p className="text-xs font-bold text-slate-200">{p.name}</p>
                                    <p className="text-[10px] text-slate-400 mt-0.5 line-clamp-2">{p.description}</p>
                                </button>
                            ))}
                        </div>
                    </div>

                    <div>
                        <label className="block text-xs font-bold text-slate-400 uppercase tracking-widest mb-1.5">
                            スタイルプロンプト <span className="text-red-400">*</span>
                            <span className="text-slate-400 font-normal normal-case ml-2">言語・ジャンル・声質・楽器を英語で（BPM は解析値を自動付与。キーは ABC 譜の K: が優先）</span>
                        </label>
                        <input value={style} onChange={e => setStyle(e.target.value)}
                            placeholder="例: Japanese, bright female vocal, anime pop, electric piano"
                            className="w-full bg-slate-900/50 border border-slate-700 rounded-xl px-4 py-2.5 text-sm text-slate-200 placeholder-slate-600 focus:outline-none focus:border-emerald-500/60 transition-colors" />
                    </div>

                    <div>
                        <label className="block text-xs font-bold text-slate-400 uppercase tracking-widest mb-1.5">
                            歌詞 <span className="text-slate-400 font-normal normal-case">[Verse] / [Chorus] などのセクションタグを付ける</span>
                        </label>
                        <textarea value={lyrics} onChange={e => setLyrics(e.target.value)} rows={12}
                            className="w-full bg-slate-900/50 border border-slate-700 rounded-xl px-4 py-3 text-sm text-slate-200 focus:outline-none focus:border-emerald-500/60 transition-colors font-mono resize-y" />
                        <div className="mt-2 space-y-1">
                            <label className="flex items-center gap-2 text-[10px] text-slate-400">
                                <input type="checkbox" checked={normalizeLyrics} onChange={e => setNormalizeLyrics(e.target.checked)} className="accent-emerald-500" />
                                歌詞の読みを整えて渡す（助詞 は/へ/を → わ/え/お、数字をかな読み。表示の歌詞は変わりません）
                            </label>
                            <label className="flex items-center gap-2 text-[10px] text-slate-400">
                                <input type="checkbox" checked={lyricsKana} onChange={e => setLyricsKana(e.target.checked)} className="accent-emerald-500" />
                                歌詞をすべてひらがなにして渡す（漢字の読み間違いが多いときに）
                            </label>
                        </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                        <div>
                            <label className="block text-xs font-bold text-slate-400 uppercase tracking-widest mb-1.5">シンボリック計画モード (cot)</label>
                            <div className="space-y-1.5">
                                {([
                                    { val: 'melody', label: 'melody', desc: 'メロディ譜だけ固定し伴奏は自由（カバー推奨）' },
                                    { val: 'full', label: 'full', desc: 'メロディ＋コードを固定（新曲・和声を揃えたい時）' },
                                    { val: 'off', label: 'off', desc: 'ABC 譜を使わず歌詞とスタイルから直接生成' },
                                ] as const).map(opt => (
                                    <label key={opt.val} className={`flex items-start gap-2.5 p-2.5 rounded-lg border cursor-pointer transition-all
                                        ${cotMode === opt.val ? 'border-emerald-500/60 bg-emerald-900/10' : 'border-slate-700/50 hover:border-slate-600'}`}>
                                        <input type="radio" name="cot" value={opt.val} checked={cotMode === opt.val}
                                            onChange={() => setCotMode(opt.val)} className="mt-0.5 accent-emerald-500" />
                                        <span>
                                            <span className="text-xs font-bold text-slate-200 block">cot = &quot;{opt.label}&quot;</span>
                                            <span className="text-[10px] text-slate-400">{opt.desc}</span>
                                        </span>
                                    </label>
                                ))}
                            </div>
                        </div>
                        <div>
                            <label className="block text-xs font-bold text-slate-400 uppercase tracking-widest mb-1.5">仕上げモード</label>
                            <div className="space-y-1.5">
                                {([
                                    { val: 'hybrid', label: 'Hybrid（歌だけ乗せる）', desc: 'YuE2の歌声を分離モデル（Mel-Band RoFormer）で抽出し、元インストにそのまま重ねる', needsInst: true },
                                    { val: 'reimagine', label: 'Reimagine（YuE2フル）', desc: 'YuE2が生成した48kHz完成曲をそのまま使う（公式カバー手順）', needsInst: false },
                                    { val: 'vocal_only', label: 'Vocal Stem のみ', desc: '抽出した歌声トラックのみ出力（DAW用）', needsInst: false },
                                ] as const).map(opt => (
                                    <label key={opt.val} className={`flex items-start gap-2.5 p-2.5 rounded-lg border transition-all
                                        ${opt.needsInst && !analysis ? 'opacity-40 cursor-not-allowed' : 'cursor-pointer'}
                                        ${blendMode === opt.val ? 'border-emerald-500/60 bg-emerald-900/10' : 'border-slate-700/50 hover:border-slate-600'}`}>
                                        <input type="radio" name="blend" value={opt.val} checked={blendMode === opt.val}
                                            disabled={opt.needsInst && !analysis}
                                            onChange={() => setBlendMode(opt.val)} className="mt-0.5 accent-emerald-500" />
                                        <span>
                                            <span className="text-xs font-bold text-slate-200 block">{opt.label}</span>
                                            <span className="text-[10px] text-slate-400">{opt.desc}</span>
                                        </span>
                                    </label>
                                ))}
                            </div>

                            {blendMode === 'hybrid' && (
                                <div className="mt-3">
                                    <MixControls
                                        vocalGain={vocalGain} setVocalGain={setVocalGain}
                                        vocalOffset={vocalOffset} setVocalOffset={setVocalOffset}
                                        autoLevel={autoLevel} setAutoLevel={setAutoLevel}
                                        levelRatio={levelRatio} setLevelRatio={setLevelRatio}
                                        master={master} setMaster={setMaster}
                                        alignMode={alignMode} setAlignMode={setAlignMode}
                                        tempoCorrection={tempoCorrection} setTempoCorrection={setTempoCorrection} />
                                </div>
                            )}

                            <div className="mt-3">
                                <label className="block text-[10px] text-slate-400 mb-1">シード（空欄でランダム・同じ値で再現）</label>
                                <input value={seedText} onChange={e => setSeedText(e.target.value.replace(/[^0-9]/g, ''))}
                                    placeholder="831001"
                                    className="w-full bg-slate-900/50 border border-slate-700 rounded-lg px-3 py-1.5 text-xs font-mono text-slate-200 focus:outline-none focus:border-emerald-500/60" />
                            </div>
                        </div>
                    </div>

                    <button onClick={() => advance('lyrics', 'score')} disabled={!style.trim() || !lyrics.trim()}
                        className="w-full py-3 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 disabled:cursor-not-allowed text-white font-bold text-sm transition-all shadow-lg shadow-emerald-500/20">
                        ABC 譜ステップへ進む <ChevronRight className="w-4 h-4 inline-block" />
                    </button>
                </div>
            )}

            {/* ── Step 3: Score ──────────────────────────────────────────── */}
            {step === 'score' && (
                <div className="space-y-5">
                    <div className="p-4 bg-emerald-900/10 border border-emerald-500/20 rounded-xl">
                        <h3 className="text-sm font-bold text-emerald-400 mb-1 flex items-center gap-2"><Radio className="w-4 h-4" />ABC 譜（シンボリックプラン）</h3>
                        <p className="text-xs text-slate-400">
                            YuE2 は ABC 記譜法の譜面を土台に歌を合成します。<strong className="text-slate-300">インストのメロディを引き継ぐなら SheetSage2 で採譜</strong>、
                            新曲なら <strong className="text-slate-300">YuE2 プランナ</strong>で生成します。どちらも下のエディタで修正できます。
                            <span className="block mt-1 text-slate-400">cot = off を選んだ場合はこのステップを飛ばせます。</span>
                        </p>
                    </div>

                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
                        <div className="bg-slate-900/40 border border-slate-700/50 rounded-xl p-4 space-y-2">
                            <p className="text-xs font-bold text-slate-300">① インストを採譜 (SheetSage2)</p>
                            <p className="text-[10px] text-slate-400">
                                アップロードしたインストからメロディ譜を書き起こします。GPU を使い数分かかります。
                            </p>
                            <button onClick={startTranscribe}
                                disabled={!analysis || !sheetSageReady || busy}
                                className="w-full py-2 rounded-lg bg-emerald-700/60 hover:bg-emerald-700 disabled:opacity-40 disabled:cursor-not-allowed text-emerald-200 text-xs font-bold border border-emerald-600/40 transition-all flex items-center justify-center gap-1.5">
                                <ScrollText className="w-3.5 h-3.5" />
                                {analysis ? (sheetSageReady ? 'このインストを採譜する' : 'SheetSage2 未導入') : 'インスト未アップロード'}
                            </button>
                            {transcribeTask?.status === 'processing' && (
                                <TaskProgress label="採譜中" progress={transcribeTask.progress ?? 0}
                                    stage={transcribeTask.stage} onCancel={cancelActiveTask} />
                            )}
                            {transcribeTask?.status === 'failed' && (
                                <p className="text-[10px] text-red-400 bg-red-900/20 border border-red-500/20 rounded-lg px-3 py-2 whitespace-pre-wrap">{transcribeTask.error}</p>
                            )}
                            {transcribeTask?.status === 'completed' && transcribeTask.result && (
                                <div className="space-y-1">
                                    <p className="text-[10px] text-emerald-400">✓ 採譜完了 ({transcribeTask.result.processing_time}s)</p>
                                    <WarningList items={transcribeTask.result.warnings} />
                                </div>
                            )}
                        </div>

                        <div className="bg-slate-900/40 border border-slate-700/50 rounded-xl p-4 space-y-2">
                            <p className="text-xs font-bold text-slate-300">② YuE2 プランナで譜面を生成</p>
                            <p className="text-[10px] text-slate-400">
                                歌詞とスタイルから YuE2 自身がメロディ（cot=full ならコードも）を作ります。
                                実行するとエディタの内容は新しい譜面で置き換わります。
                            </p>
                            <button onClick={startPlan} disabled={!yue2Ready || busy || !style.trim() || !lyrics.trim()}
                                className="w-full py-2 rounded-lg bg-emerald-700/60 hover:bg-emerald-700 disabled:opacity-40 disabled:cursor-not-allowed text-emerald-200 text-xs font-bold border border-emerald-600/40 transition-all flex items-center justify-center gap-1.5">
                                <Wand2 className="w-3.5 h-3.5" /> YuE2 でプランを生成
                            </button>
                            {planTask?.status === 'processing' && (
                                <TaskProgress label="プラン生成中" progress={planTask.progress ?? 0}
                                    stage={planTask.stage} onCancel={cancelActiveTask} />
                            )}
                            {planTask?.status === 'failed' && (
                                <p className="text-[10px] text-red-400 bg-red-900/20 border border-red-500/20 rounded-lg px-3 py-2 whitespace-pre-wrap">{planTask.error}</p>
                            )}
                            {planTask?.status === 'completed' && planTask.result && (
                                <p className="text-[10px] text-emerald-400">
                                    ✓ プラン完了 (seed {planTask.result.seed} · {planTask.result.processing_time}s)
                                    {planTask.result.truncated && ' ⚠ 上限到達で途中まで'}
                                </p>
                            )}
                        </div>
                    </div>

                    <div>
                        <div className="flex items-center justify-between mb-1.5">
                            <label className="text-xs font-bold text-slate-400 uppercase tracking-widest">ABC スコア（編集可）</label>
                            <span className="text-[10px] text-slate-400">
                                出典: {abcOrigin === 'sheetsage2' ? 'SheetSage2 採譜' : abcOrigin === 'planner' ? 'YuE2 プランナ' : abcOrigin === 'manual' ? '手動編集' : '未設定'}
                            </span>
                        </div>
                        <textarea value={abcScore}
                            onChange={e => { setAbcScore(e.target.value); setAbcOrigin(e.target.value.trim() ? 'manual' : 'none'); }}
                            rows={16} spellCheck={false}
                            placeholder={'ここに ABC 譜が入ります。\n採譜またはプラン生成を実行するか、自分で貼り付けてください。\ncot = off の場合は空のままでも生成できます。'}
                            className="w-full bg-slate-950/80 border border-slate-700 rounded-xl px-4 py-3 text-xs text-emerald-300 font-mono focus:outline-none focus:border-emerald-500/60 transition-colors resize-y leading-relaxed" />
                    </div>

                    <button onClick={() => advance('score', 'generate')}
                        disabled={cotMode !== 'off' && !abcScore.trim()}
                        className="w-full py-3 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 disabled:cursor-not-allowed text-white font-bold text-sm transition-all shadow-lg shadow-emerald-500/20">
                        {cotMode !== 'off' && !abcScore.trim() ? 'ABC 譜が必要です（採譜またはプランを実行）' : '生成ステップへ進む'}
                        <ChevronRight className="w-4 h-4 inline-block" />
                    </button>
                </div>
            )}

            {/* ── Step 4: Generate ───────────────────────────────────────── */}
            {step === 'generate' && (
                <div className="space-y-5">
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                        {[
                            { label: 'cot', value: cotMode },
                            { label: '仕上げ', value: blendMode },
                            { label: 'BPM', value: analysis ? `${analysis.bpm.toFixed(0)}` : '—' },
                            { label: 'Key', value: analysis?.key ?? '—' },
                        ].map(kv => (
                            <div key={kv.label} className="bg-slate-900/50 border border-emerald-500/10 rounded-xl p-3 text-center">
                                <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest mb-0.5">{kv.label}</p>
                                <p className="text-xs font-black text-emerald-400 truncate">{kv.value}</p>
                            </div>
                        ))}
                    </div>

                    {cotMode !== 'off' && (
                        <div className="bg-slate-950/70 border border-slate-700 rounded-xl p-4">
                            <p className="text-[10px] font-bold text-slate-400 uppercase tracking-widest mb-2">使用する ABC 譜</p>
                            <pre className="text-[10px] text-emerald-400/80 font-mono overflow-auto max-h-32 leading-relaxed">{abcScore.slice(0, 1200)}</pre>
                        </div>
                    )}

                    <button onClick={() => startGenerate()} disabled={!yue2Ready || busy}
                        className="w-full py-4 rounded-2xl bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 disabled:opacity-50 disabled:cursor-not-allowed text-white font-black text-base transition-all shadow-xl shadow-emerald-500/20">
                        {genTask?.status === 'processing' ? (
                            <span className="flex items-center justify-center gap-3"><RefreshCw className="w-5 h-5 animate-spin" />YuE2 が生成中...</span>
                        ) : (
                            <span className="flex items-center justify-center gap-2"><Disc className="w-5 h-5" />YuE 2 で楽曲を生成する</span>
                        )}
                    </button>

                    {genTask?.status === 'processing' && (
                        <TaskProgress label="YuE2 生成中（数分〜数十分かかります）" progress={genTask.progress ?? 0}
                            stage={genTask.stage} onCancel={cancelActiveTask} />
                    )}

                    {genTask?.status === 'cancelled' && (
                        <p className="text-sm text-slate-400 bg-slate-800/50 border border-slate-700 rounded-lg px-4 py-2">生成を中断しました。</p>
                    )}

                    {genError && (
                        <p className="p-4 bg-red-900/20 border border-red-500/30 rounded-xl text-sm text-red-400 flex items-center gap-2">
                            <AlertTriangle className="w-4 h-4 shrink-0" />生成を始められませんでした: {genError}
                        </p>
                    )}

                    {genTask?.status === 'failed' && (
                        <div className="p-4 bg-red-900/20 border border-red-500/30 rounded-xl space-y-1">
                            <p className="text-sm text-red-400 font-semibold flex items-center gap-2"><AlertTriangle className="w-4 h-4" />生成エラー</p>
                            <pre className="text-[10px] text-red-400/80 whitespace-pre-wrap font-mono max-h-48 overflow-auto">{genTask.error}</pre>
                            {genTask.needs_setup && install && (
                                <code className="block text-[10px] font-mono text-emerald-300 bg-slate-950/70 rounded px-2 py-1">{install.setup_command}</code>
                            )}
                        </div>
                    )}

                    {genResult && (
                        <div className="space-y-4">
                            <div className="flex flex-wrap items-center gap-2">
                                <div className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                                <p className="text-sm font-bold text-emerald-400">生成完了</p>
                                <span className="text-[9px] font-black uppercase tracking-widest bg-emerald-600/20 border border-emerald-500/30 text-emerald-400 px-2 py-0.5 rounded-full">
                                    {genResult.engine}
                                </span>
                                <span className="text-[10px] font-mono text-slate-400">
                                    seed {genResult.seed} · {genResult.sample_rate.toLocaleString()}Hz · {clock(genResult.audio_seconds)} · 所要 {genResult.processing_time}s
                                </span>
                            </div>

                            <div className="p-3 bg-emerald-900/10 border border-emerald-500/20 rounded-xl space-y-2">
                                <p className="text-[10px] text-slate-400 font-mono break-all">style: {genResult.style_used}</p>
                                <WarningList items={genResult.warnings} />
                            </div>

                            {genResult.blend_mode === 'hybrid' && genTaskId && (
                                <div className="p-4 bg-slate-900/40 border border-slate-700/50 rounded-xl space-y-3">
                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                        <p className="text-xs font-bold text-slate-300">再ミックス(再生成なし・数秒)</p>
                                        {genResult.mix && (
                                            <span className="text-[10px] font-mono text-slate-400">
                                                先頭トリム {String(genResult.mix.trimmed_lead_seconds ?? 0)}s ·
                                                歌声カバー {String(genResult.mix.vocal_coverage_seconds ?? '?')}s / {String(genResult.mix.mixed_seconds ?? '?')}s ·
                                                gain ×{String(genResult.mix.total_gain ?? 1)}
                                            </span>
                                        )}
                                    </div>
                                    <MixControls
                                        vocalGain={vocalGain} setVocalGain={setVocalGain}
                                        vocalOffset={vocalOffset} setVocalOffset={setVocalOffset}
                                        autoLevel={autoLevel} setAutoLevel={setAutoLevel}
                                        levelRatio={levelRatio} setLevelRatio={setLevelRatio}
                                        master={master} setMaster={setMaster}
                                        alignMode={alignMode} setAlignMode={setAlignMode}
                                        tempoCorrection={tempoCorrection} setTempoCorrection={setTempoCorrection} />
                                    <button onClick={startRemix} disabled={remixing || busy}
                                        className="w-full py-2 rounded-lg bg-emerald-700/60 hover:bg-emerald-700 disabled:opacity-40 disabled:cursor-not-allowed text-emerald-200 text-xs font-bold border border-emerald-600/40 transition-all flex items-center justify-center gap-1.5">
                                        {remixing ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Wand2 className="w-3.5 h-3.5" />}
                                        この設定で重ね直す
                                    </button>
                                    {remixError && <p className="text-[10px] text-red-400 bg-red-900/20 border border-red-500/20 rounded-lg px-3 py-2">{remixError}</p>}
                                </div>
                            )}

                            <div className="space-y-2">
                                <AudioPlayer url={genResult.audio_url}
                                    label={genResult.blend_mode === 'vocal_only' ? '歌声ステム'
                                        : genResult.blend_mode === 'reimagine' ? '完成曲（YuE2 フル 48kHz）'
                                            : '完成曲（元インスト + YuE2 ボーカル）'}
                                    files={[
                                        { url: genResult.audio_url, name: `yue2_${genResult.seed}`, label: '保存' },
                                        ...(genResult.lossless_url !== genResult.audio_url
                                            ? [{ url: genResult.lossless_url, name: `yue2_${genResult.seed}`, label: '劣化なしで保存' }] : []),
                                    ]} />
                                {genResult.vocal_url && genResult.blend_mode !== 'vocal_only' && (
                                    <AudioPlayer url={genResult.vocal_url} label="歌声ステム（DAW用）"
                                        files={[
                                            { url: genResult.vocal_url, name: `yue2_${genResult.seed}_vocal`, label: '分離したまま' },
                                            { url: genResult.aligned_vocal_url, name: `yue2_${genResult.seed}_vocal_aligned`, label: 'インストの位置に合わせたもの' },
                                        ]} />
                                )}
                                {genResult.blend_mode !== 'reimagine' && (
                                    <AudioPlayer url={genResult.master_url} label="YuE2 オリジナル出力（48kHz・伴奏込み）"
                                        files={[{ url: genResult.master_url, name: `yue2_${genResult.seed}_yue2full`, label: '保存' }]} />
                                )}
                            </div>

                            <div className="flex flex-wrap items-center gap-4">
                                <button onClick={() => startGenerate(true)} disabled={busy}
                                    className="flex items-center gap-2 text-xs text-slate-400 hover:text-emerald-400 transition-colors disabled:opacity-40">
                                    <RefreshCw className="w-3.5 h-3.5" /> 別シードで再生成
                                </button>
                                <button onClick={() => { setAbcScore(genResult.abc_score); setAbcOrigin('manual'); setStep('score'); }}
                                    className="flex items-center gap-2 text-xs text-slate-400 hover:text-emerald-400 transition-colors">
                                    <SquareSlash className="w-3.5 h-3.5" /> この譜面を編集して作り直す
                                </button>
                            </div>
                        </div>
                    )}
                </div>
            )}
        </div>
    );
};

export default YuE2StudioTab;
