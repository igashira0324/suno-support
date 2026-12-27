import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Mic2, Play, Upload, X } from 'lucide-react';
import { isFinal, runningTask, watchTask } from '../../../api/client';
import { isAudioFile } from '../../../audioFile';
import { useObjectUrl } from '../../../hooks/useObjectUrl';
import { PlacementPanel } from '../../acestep/components/PlacementPanel';
import { songVocalApi } from '../api';
import { Health, Song, SongTask, StartParams } from '../types';
import { MelodyGuide } from './MelodyGuide';
import { SongProgress } from './SongProgress';
import { SongResultCard } from './SongResultCard';

const field = 'w-full bg-slate-900 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 focus:outline-none focus:border-cyan-500';
const RUNNING_KEY = 'song-vocal';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** インストに歌を付ける。インストの主旋律をなぞって歌い、後半へ向けてコーラスが厚くなる (research/vocal_add_v4)。 */
export const SongVocalPanel: React.FC = () => {
    const [health, setHealth] = useState<Health | null>(null);
    const [songs, setSongs] = useState<Song[]>([]);
    const [file, setFile] = useState<File | null>(null);
    const [kept, setKept] = useState<Song | null>(null);           // 前に作った曲の伴奏を、もう一度使う
    const [title, setTitle] = useState('');
    const [lyrics, setLyrics] = useState('');
    const [caption, setCaption] = useState('');
    const [version, setVersion] = useState<number | null>(null);
    const [chorus, setChorus] = useState(true);
    const [singer, setSinger] = useState('');
    const [taskId, setTaskId] = useState<string | null>(null);
    const [task, setTask] = useState<SongTask | null>(null);
    const [starting, setStarting] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [isDragOver, setIsDragOver] = useState(false);
    const stopWatch = useRef<(() => void) | null>(null);
    const sent = useRef<{ file: File; path: Promise<string> } | null>(null);
    const form = useRef<HTMLDivElement>(null);
    const preview = useObjectUrl(file);

    const refresh = useCallback(() => songVocalApi.songs().then(setSongs).catch(e => setError(message(e))), []);
    const check = useCallback(async () => {
        const found = await songVocalApi.health();
        setHealth(found);
        return found;
    }, []);

    const follow = useCallback((id: string) => {
        stopWatch.current?.();
        setTaskId(id);
        runningTask.save(RUNNING_KEY, { taskId: id });
        stopWatch.current = watchTask<SongTask>(`/task/${id}`, state => {
            setTask(state);
            if (!isFinal(state.status)) return;
            runningTask.clear(RUNNING_KEY);
            setTaskId(null);
            void refresh();
        });
    }, [refresh]);

    useEffect(() => {
        check().then(found => {
            setVersion(now => now ?? found.versions.find(v => v.default)?.number ?? null);
            const known = found.task_id ?? runningTask.load<{ taskId: string }>(RUNNING_KEY)?.taskId;
            if (known) follow(known);
        }).catch(e => setError(message(e)));
        void refresh();
        return () => stopWatch.current?.();
    }, [check, follow, refresh]);

    const choose = (picked?: File | null) => {
        if (!picked) return;
        if (!isAudioFile(picked)) {
            setError('音源のファイル（MP3・WAV・FLAC など）を選んでください。');
            return;
        }
        setError(null);
        setFile(picked);
        setKept(null);
        setTitle(picked.name.replace(/\.[^/.]+$/, ''));
    };

    /** 前に作った曲の、伴奏はそのままで、歌詞だけを直す。 */
    const edit = (song: Song) => {
        setFile(null);
        setKept(song);
        setTitle(song.title);
        setLyrics(song.lyrics);
        setCaption(song.caption);
        form.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    };

    /** 同じファイルは 1 回だけ送る。 */
    const path = (): Promise<string> => {
        if (kept) return Promise.resolve(kept.instrumental);
        if (!file) return Promise.reject(new Error('先に伴奏の音源を選んでください。'));
        if (sent.current?.file !== file) {
            const going = songVocalApi.upload(file);
            sent.current = { file, path: going };
            going.catch(() => { sent.current = null; });
        }
        return sent.current!.path;
    };

    const start = async (params: () => Promise<StartParams>) => {
        if (starting || taskId) return;
        setStarting(true);
        setError(null);
        setTask(null);
        try {
            follow((await songVocalApi.start(await params())).task_id);
            void refresh();                                       // 一覧の「途中で止まっています」を消す
        } catch (e) {
            setError(message(e));
        } finally {
            setStarting(false);
            check().catch(() => undefined);                       // GPU の知らせを、いまのものにする
        }
    };

    const busy = starting || taskId !== null;
    const chosen = version ?? health?.versions.find(v => v.default)?.number ?? 6;
    const hasSource = !!file || !!kept;
    const canStart = !busy && !!health?.ready && hasSource && !!lyrics.trim();
    const again = (song: string) => (v: number, c: boolean, s: string) => start(async () => ({ song, version: v, chorus: c, singer: s }));
    const singers = health?.singers ?? [];
    const picked = singers.find(s => s.key === singer);
    const nameOf = (key: string) => (key ? `・${singers.find(s => s.key === key)?.name ?? key}の声` : '');

    return (
        <div className="space-y-5">
            <div ref={form} className="scroll-mt-24">
                <h2 className="flex items-center gap-2 text-lg font-black text-slate-100">
                    <Mic2 className="w-5 h-5 text-cyan-400" />
                    インストに歌を付ける
                </h2>
                <p className="text-xs text-slate-400 mt-1">
                    インストの主旋律をなぞって歌い、後半へ向けてソプラノ・アルトのコーラスが厚くなります。4 分の曲で 30 分ほどかかります。
                    日本語の歌詞と、4 拍子で、はっきりした旋律のある曲に向いています。
                </p>
            </div>

            {health && !health.ready && (
                <p role="alert" className="p-3 rounded-lg bg-amber-950/40 border border-amber-500/40 text-xs text-amber-200">足りないものがあるので、いまは作れません: {health.missing.join('、')}</p>
            )}

            {!busy && health?.busy && (
                <div role="alert" className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-lg bg-amber-950/40 border border-amber-500/40 text-xs text-amber-200">
                    <span className="min-w-0 flex-1 basis-64">{health.busy}</span>
                    <button type="button" onClick={() => { setError(null); check().catch(e => setError(message(e))); }} className="flex-shrink-0 px-2 py-1 rounded border border-amber-500/40 hover:bg-amber-900/40">もう一度確かめる</button>
                </div>
            )}

            <div onDragOver={e => { e.preventDefault(); setIsDragOver(true); }} onDragLeave={() => setIsDragOver(false)}
                onDrop={e => { e.preventDefault(); setIsDragOver(false); choose(e.dataTransfer.files[0]); }}
                className={`p-4 rounded-xl border border-dashed space-y-3 ${isDragOver ? 'border-cyan-400 bg-cyan-500/10' : 'border-white/15 bg-slate-900/40'}`}>
                <div className="flex items-center gap-3">
                    <label className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-bold bg-slate-800 text-slate-200 hover:bg-slate-700 cursor-pointer focus-within:ring-2 focus-within:ring-cyan-500">
                        <Upload className="w-4 h-4" /> 伴奏（インスト）を選ぶ
                        <input type="file" accept="audio/*,.mp3,.wav,.flac,.m4a,.ogg" className="sr-only" onChange={e => { choose(e.target.files?.[0]); e.target.value = ''; }} />
                    </label>
                    <span className="min-w-0 flex-1 text-xs text-slate-400 truncate">{file ? file.name : kept ? `「${kept.title}」の伴奏をもう一度使います` : 'ここにファイルを置いても選べます'}</span>
                    {hasSource && (
                        <button type="button" onClick={() => { setFile(null); setKept(null); }} aria-label="伴奏を外す" className="p-1 text-slate-400 hover:text-slate-200"><X className="w-4 h-4" /></button>
                    )}
                </div>
                {preview && <audio controls src={preview} aria-label="選んだ伴奏" className="w-full h-9" />}
            </div>

            <label className="block space-y-1">
                <span className="text-xs font-bold text-slate-400">曲名（ファイルの名前に使います）</span>
                <input className={field} value={title} maxLength={120} onChange={e => setTitle(e.target.value)} />
            </label>

            <MelodyGuide source={file ?? kept?.instrumental ?? null} disabled={busy} onAsk={async () => songVocalApi.melody(await path())} />

            <label className="block space-y-1">
                <span className="text-xs font-bold text-slate-400">歌詞（1 行を 1 フレーズに。見出しで区切る）</span>
                <textarea className={field} rows={12} value={lyrics} maxLength={8000} onChange={e => setLyrics(e.target.value)}
                    placeholder={'[Verse 1]\n…\n[Chorus]\n…\n[Bridge]\n…\n[Chorus]\n…'} />
            </label>

            <PlacementPanel source={file ?? kept?.instrumental ?? null} lyrics={lyrics}
                waitNote="伴奏と主旋律を読んでいます（初めての曲は 1〜2 分）"
                disabled={busy} onLyrics={setLyrics} onPlan={async text => songVocalApi.where(await path(), text)} />

            <fieldset className="space-y-2">
                <legend className="text-xs font-bold text-slate-400">歌い方</legend>
                <div className="grid gap-2 sm:grid-cols-3">
                    {health?.versions.map(v => (
                        <label key={v.number} className={`p-3 rounded-lg border cursor-pointer space-y-1 focus-within:ring-2 focus-within:ring-cyan-500 ${chosen === v.number ? 'border-cyan-500 bg-cyan-500/10' : 'border-white/10 bg-slate-900/40 hover:border-white/25'}`}>
                            <span className="flex items-center gap-2 text-sm font-bold text-slate-100">
                                <input type="radio" name="song-vocal-version" className="accent-cyan-500" checked={chosen === v.number} onChange={() => setVersion(v.number)} />
                                {v.number} 番
                                {v.default && <span className="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] font-normal text-slate-300">標準</span>}
                            </span>
                            <span className="block text-xs text-slate-300">{v.title}</span>
                            <span className="block text-[11px] text-slate-400 leading-relaxed">{v.about}</span>
                        </label>
                    ))}
                </div>
                <label className="flex items-center gap-2 text-sm text-slate-300">
                    <input type="checkbox" className="accent-cyan-500" checked={chorus} onChange={e => setChorus(e.target.checked)} />
                    バックコーラス（ソプラノ・アルト）を付ける
                </label>
            </fieldset>

            {singers.length > 1 && (
                <fieldset className="space-y-2">
                    <legend className="text-xs font-bold text-slate-400">歌声</legend>
                    <div className="flex flex-wrap gap-2">
                        {singers.map(s => (
                            <label key={s.key} title={s.ready ? undefined : 'VOICEVOX ENGINE が見つかりません'}
                                className={`flex items-center gap-2 px-3 py-2 rounded-lg border text-sm font-bold focus-within:ring-2 focus-within:ring-cyan-500 ${s.ready ? 'cursor-pointer' : 'opacity-40'} ${singer === s.key ? 'border-cyan-500 bg-cyan-500/10 text-slate-100' : 'border-white/10 bg-slate-900/40 text-slate-300 hover:border-white/25'}`}>
                                <input type="radio" name="song-vocal-singer" className="accent-cyan-500" disabled={!s.ready} checked={singer === s.key} onChange={() => setSinger(s.key)} />
                                {s.name}
                            </label>
                        ))}
                    </div>
                    {picked?.key && (
                        <p className="text-[11px] text-slate-400 leading-relaxed">
                            主役の声だけを替えます（コーラスは標準の歌声）。{picked.minutes ? `標準の歌ができてから、さらに ${picked.minutes} 分ほどかかります。` : 'かかる時間は、標準の歌声と同じです。'}
                            公開するときは「{picked.credit}」と書いてください（<a href={picked.terms} target="_blank" rel="noreferrer" className="text-cyan-400 underline">利用規約</a>）。
                        </p>
                    )}
                </fieldset>
            )}

            <details className="text-xs">
                <summary className="cursor-pointer text-slate-400 hover:text-slate-200">曲の雰囲気を伝える（任意・英語）</summary>
                <textarea className={`${field} mt-2`} rows={2} value={caption} maxLength={1000} onChange={e => setCaption(e.target.value)}
                    placeholder="空なら: An emotional J-pop song with a clear, expressive female lead vocal singing in Japanese, …" aria-label="曲の雰囲気" />
            </details>

            <div className="flex flex-wrap items-center gap-3">
                <button type="button" disabled={!canStart}
                    onClick={() => start(async () => ({ instrumental_url: await path(), lyrics, title, caption, version: chosen, chorus, singer }))}
                    className="flex items-center gap-2 px-5 py-2 rounded-lg text-sm font-bold bg-cyan-600 text-white disabled:opacity-40">
                    <Play className="w-4 h-4" />
                    {busy ? '作っています…' : '歌を付ける'}
                </button>
                {!busy && health?.ready && !canStart && <span className="text-xs text-slate-500">{!hasSource ? '伴奏を選んでください' : '歌詞を入れてください'}</span>}
            </div>

            {error && <p role="alert" className="whitespace-pre-wrap p-3 rounded-lg bg-red-950/40 border border-red-500/40 text-xs text-red-200">{error}</p>}
            {busy && <SongProgress task={task} onCancel={taskId ? () => { songVocalApi.cancel(taskId).catch(e => setError(message(e))); } : undefined} />}
            {!busy && task?.status === 'failed' && <p role="alert" className="whitespace-pre-wrap p-3 rounded-lg bg-red-950/40 border border-red-500/40 text-xs text-red-200">{task.error}</p>}
            {!busy && task?.status === 'cancelled' && <p className="text-sm text-slate-400">止めました。下の一覧から、続きを始められます。</p>}

            {songs.length > 0 && (
                <section className="space-y-3">
                    <h3 className="text-sm font-black text-slate-200">作った曲</h3>
                    {songs.map(song => (
                        <div key={song.song} className="space-y-2">
                            <div className="flex items-center justify-between gap-3 text-xs">
                                <span className="min-w-0 truncate font-bold text-slate-300">{song.title}</span>
                                <button type="button" disabled={busy} onClick={() => edit(song)} className="flex-shrink-0 px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">歌詞を直して作る</button>
                            </div>
                            {song.unfinished && !song.task_id && (
                                <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl border border-amber-500/30 bg-amber-500/5 text-xs text-amber-100">
                                    <span>{song.unfinished.version} 番{nameOf(song.unfinished.singer)}{song.unfinished.chorus ? '' : '（コーラスなし）'}は、途中で止まっています</span>
                                    <button type="button" disabled={busy} onClick={() => again(song.song)(song.unfinished!.version, song.unfinished!.chorus, song.unfinished!.singer)}
                                        className="px-2 py-1 rounded bg-amber-600 text-white font-bold disabled:opacity-40">続きから作る</button>
                                </div>
                            )}
                            {song.versions.map(result => (
                                <SongResultCard key={`${result.version}-${result.chorus}-${result.singer}`} result={result} made={song.versions} versions={health?.versions ?? []} singers={singers} disabled={busy} onMake={again(song.song)} />
                            ))}
                        </div>
                    ))}
                </section>
            )}

            <p className="text-[11px] text-slate-500 leading-relaxed">
                自分で聴くぶんには、そのまま使えます。公開するときは、元の曲の権利者の許可と、歌声の表記（標準の歌声と、高音・低音・中音の付く歌声は「コシラズ」、キャラクターは「VOICEVOX:ずんだもん」など）が要ります。旋律の読み取りに使う AI（SheetSage2）は非商用の約束なので、商用では使えません。
            </p>
        </div>
    );
};
