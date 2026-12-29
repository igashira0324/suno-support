import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Mic2, Play, Upload, X } from 'lucide-react';
import { isFinal, runningTask, watchTask } from '../../../api/client';
import { isAudioFile } from '../../../audioFile';
import { useObjectUrl } from '../../../hooks/useObjectUrl';
import { PlacementPanel } from '../../acestep/components/PlacementPanel';
import { OverlayPlan } from '../../acestep/types';
import { songVocalApi } from '../api';
import { Moves } from '../mixer/moves';
import { Health, Kind, readBand, Song, SongTask, StartParams } from '../types';
import { HoldChoice } from './HoldChoice';
import { MelodyGuide } from './MelodyGuide';
import { SongProgress } from './SongProgress';
import { SongResultCard } from './SongResultCard';

const field = 'w-full bg-slate-900 border border-white/10 rounded-lg px-3 py-2 text-sm text-slate-200 focus:outline-none focus:border-cyan-500';
const RUNNING_KEY = 'song-vocal';
const KEYS = Array.from({ length: 13 }, (_, k) => 6 - k);        // 伴奏ごと変えられるキー (半音)
const steps = (key: number) => `${Math.abs(key)} 半音${key < 0 ? '下げる' : '上げる'}`;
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
    const [wantedSinger, setSinger] = useState<string | null>(null);      // 選ぶまでは null (Singer の default に従う)。'' は標準の歌声
    const [band, setBand] = useState('');                          // 空なら元の伴奏のまま
    const [own, setOwn] = useState(false);                         // 新しい伴奏に、元の演奏も重ねる
    const [key, setKey] = useState(0);
    const [advice, setAdvice] = useState<OverlayPlan['key']>(null);       // 歌う位置を確かめたときに分かる、旋律が歌いやすいキー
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

    const scored = songs.some(song => song.versions.some(made => made.score));      // OpenUtau で開いた楽譜がある。直して戻ってきたら、直した音の数を出す
    useEffect(() => {
        if (!scored) return undefined;
        const back = () => { void refresh(); };
        window.addEventListener('focus', back);
        return () => window.removeEventListener('focus', back);
    }, [scored, refresh]);

    const choose = (picked?: File | null) => {
        if (!picked) return;
        if (!isAudioFile(picked)) {
            setError('音源のファイル（MP3・WAV・FLAC など）を選んでください。');
            return;
        }
        setError(null);
        setFile(picked);
        setKept(null);
        setKey(0);
        setAdvice(null);
        setTitle(picked.name.replace(/\.[^/.]+$/, ''));
    };

    /** 前に作った曲の、伴奏はそのままで、歌詞だけを直す。 */
    const edit = (song: Song) => {
        setFile(null);
        setKept(song);
        setTitle(song.title);
        setLyrics(song.lyrics);
        setCaption(song.caption);
        setKey(song.key);
        setAdvice(null);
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

    const where = async (text: string) => {
        const plan = await songVocalApi.where(await path(), text);
        setAdvice(plan.key ?? null);
        return plan;
    };

    /** 同じ高さの短い音の続きを、1 つの長い音として読むかを替える */
    const hold = async (on: boolean) => { await songVocalApi.hold(await path(), on); };

    /** 仕事を始めて、終わるまで様子を見る。first = 様子が届くまでの表示 */
    const begin = async (ask: () => Promise<{ task_id: string }>, first: SongTask | null = null) => {
        if (starting || taskId) return;
        setStarting(true);
        setError(null);
        setTask(first);
        try {
            follow((await ask()).task_id);
            void refresh();                                       // 一覧の「途中で止まっています」を消す
        } catch (e) {
            if (first) setTask({ ...first, status: 'failed', error: message(e) });      // 混ぜ直しの失敗は、押したカードの中に出す
            else setError(message(e));
        } finally {
            setStarting(false);
            check().catch(() => undefined);                       // GPU の知らせを、いまのものにする
        }
    };
    const start = (params: () => Promise<StartParams>) => begin(async () => songVocalApi.start(await params()));
    const mix = (song: string) => (kind: Kind, moves: Moves, tracks: boolean) =>
        begin(() => songVocalApi.mix(song, kind, moves, tracks), { status: 'processing', progress: 0, stage: '準備中', mixing: true, song, ...kind });
    /** 楽譜を OpenUtau で開く・はじめの楽譜に戻す */
    const scoreOf = (song: string, version: number) => {
        const ask = (action: 'open' | 'first') => async () => { await songVocalApi.score(song, version, action); await refresh(); };
        return { open: ask('open'), reset: ask('first') };
    };
    const sing = (song: string) => (kind: Kind, first: boolean) =>
        begin(async () => { await songVocalApi.score(song, kind.version, first ? 'first' : 'use'); return songVocalApi.start({ song, ...kind }); });
    /** この版の混ぜ直しの様子 */
    const mixOf = (song: string, kind: Kind) => (task?.mixing && task.song === song && task.version === kind.version && task.chorus === kind.chorus && (task.singer ?? '') === kind.singer && !kind.band ? task : null);

    const busy = starting || taskId !== null;
    const chosen = version ?? health?.versions.find(v => v.default)?.number ?? 6;
    const hasSource = !!file || !!kept;
    const canStart = !busy && !!health?.ready && hasSource && !!lyrics.trim();
    const again = (song: string) => (kind: Kind) => start(async () => ({ song, ...kind }));
    /** 前に作った曲を、新しい作り方で、別の曲として作り直す (前の曲は残る) */
    const renew = ({ instrumental, lyrics, title, caption, key, versions: [{ version, chorus, singer, band }] }: Song) =>
        start(async () => ({ instrumental_url: instrumental, lyrics, title, caption, key, version, chorus, singer, band }));
    const singers = health?.singers ?? [];
    const singer = wantedSinger ?? singers.find(s => s.default)?.key ?? '';
    const bands = health?.bands ?? [];
    const picked = singers.find(s => s.key === singer);
    const nameOf = ({ version, chorus, singer, band }: Kind) => [`${version} 番`, singer && `${singers.find(s => s.key === singer)?.name ?? singer}の声`,
        band && `伴奏は${bands.find(b => b.key === readBand(band).style)?.name ?? band}${readBand(band).own ? ' + 元の演奏' : ''}`].filter(Boolean).join('・') + (chorus ? '' : '（コーラスなし）');

    return (
        <div className="space-y-5">
            <div ref={form} className="scroll-mt-24">
                <h2 className="flex items-center gap-2 text-lg font-black text-slate-100">
                    <Mic2 className="w-5 h-5 text-cyan-400" />
                    インストに歌を付ける
                </h2>
                <p className="text-xs text-slate-400 mt-1">
                    インストの主旋律をなぞって歌い、後半へ向けてソプラノ・アルトのコーラスが厚くなります。4 分の曲で 30〜40 分かかります。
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

            <MelodyGuide source={file ?? kept?.instrumental ?? null} disabled={busy} onAsk={async () => songVocalApi.melody(await path())} onHold={hold} />

            <label className="block space-y-1">
                <span className="text-xs font-bold text-slate-400">歌詞（1 行を 1 フレーズに。見出しで区切る）</span>
                <textarea className={field} rows={12} value={lyrics} maxLength={8000} onChange={e => setLyrics(e.target.value)}
                    placeholder={'[Verse 1]\n…\n[Chorus]\n…\n[Bridge]\n…\n[Chorus]\n…'} />
            </label>

            <PlacementPanel source={file ?? kept?.instrumental ?? null} lyrics={lyrics}
                waitNote="伴奏と主旋律を読んでいます（初めての曲は 1〜2 分）"
                disabled={busy} onLyrics={setLyrics} onPlan={where}
                extra={(plan, listen, again) => plan.hold && <HoldChoice hold={plan.hold} disabled={busy} onListen={listen} onChange={async on => { await hold(on); await again(); }} />} />

            <div className="space-y-1">
                <label className="flex flex-wrap items-center gap-2 text-xs font-bold text-slate-400">
                    キー（伴奏ごと高さを変える）
                    <select value={key} onChange={e => setKey(Number(e.target.value))} className="bg-slate-900 border border-white/10 rounded px-2 py-1 text-sm font-normal text-slate-200">
                        {KEYS.map(k => <option key={k} value={k}>{k ? steps(k) : '元のまま'}</option>)}
                    </select>
                </label>
                {advice && (
                    <p className="text-[11px] text-amber-300 leading-relaxed">
                        この曲は旋律の音域が広く、元のキーのままだと、歌の途中で 1 オクターブ上がり下がりする所が出ます。{steps(advice.steps).replace(/る$/, '')}ると、旋律の形のまま歌えます。
                        {key !== advice.steps && (
                            <button type="button" onClick={() => setKey(advice.steps)} className="ml-2 px-2 py-0.5 rounded border border-amber-500/40 hover:bg-amber-900/40">{steps(advice.steps)}</button>
                        )}
                    </p>
                )}
            </div>

            {bands.length > 1 && (
                <fieldset className="space-y-2">
                    <legend className="text-xs font-bold text-slate-400">伴奏</legend>
                    <div className="grid gap-2 sm:grid-cols-3">
                        {bands.map(b => (
                            <label key={b.key} className={`p-3 rounded-lg border cursor-pointer space-y-1 focus-within:ring-2 focus-within:ring-cyan-500 ${band === b.key ? 'border-cyan-500 bg-cyan-500/10' : 'border-white/10 bg-slate-900/40 hover:border-white/25'}`}>
                                <span className="flex items-center gap-2 text-sm font-bold text-slate-100">
                                    <input type="radio" name="song-vocal-band" className="accent-cyan-500" checked={band === b.key} onChange={() => setBand(b.key)} />
                                    {b.name}
                                    {!b.key && <span className="px-1.5 py-0.5 rounded bg-slate-800 text-[10px] font-normal text-slate-300">標準</span>}
                                </span>
                                <span className="block text-[11px] text-slate-400 leading-relaxed">{b.about}</span>
                            </label>
                        ))}
                    </div>
                    {band && (
                        <label className="flex items-start gap-2 text-xs text-slate-300">
                            <input type="checkbox" className="mt-0.5 accent-cyan-500" checked={own} onChange={e => setOwn(e.target.checked)} />
                            元の演奏も、小さく重ねる（ピアノの曲なら、そのピアノの上に楽器を足した形になります）
                        </label>
                    )}
                    {band && (
                        <p className="text-[11px] text-slate-400 leading-relaxed">
                            旋律・和音・テンポ・構成はそのままで、伴奏を新しく演奏し直し、そこに同じ歌とコーラスを載せます。ピアノだけの曲や、音の薄い曲に向いています。4 分の曲で、さらに 10 分ほどかかります。
                        </p>
                    )}
                </fieldset>
            )}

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
                    {picked?.credit && (
                        <p className="text-[11px] text-slate-400 leading-relaxed">
                            {picked.key && `主役の声だけを替えます（コーラスは標準の歌声）。${picked.minutes ? `標準の歌ができてから、さらに ${picked.minutes} 分ほどかかります。` : 'かかる時間は、標準の歌声と同じです。'}`}
                            できた曲を公開するときは「{picked.credit}」と書いてください（<a href={picked.terms} target="_blank" rel="noreferrer" className="text-cyan-400 underline">利用規約</a>）。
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
                    onClick={() => start(async () => ({ instrumental_url: await path(), lyrics, title, caption, version: chosen, chorus, singer, band: band && own ? `${band}_own` : band, key }))}
                    className="flex items-center gap-2 px-5 py-2 rounded-lg text-sm font-bold bg-cyan-600 text-white disabled:opacity-40">
                    <Play className="w-4 h-4" />
                    {busy ? '作っています…' : '歌を付ける'}
                </button>
                {!busy && health?.ready && !canStart && <span className="text-xs text-slate-500">{!hasSource ? '伴奏を選んでください' : '歌詞を入れてください'}</span>}
            </div>

            {error && <p role="alert" className="whitespace-pre-wrap p-3 rounded-lg bg-red-950/40 border border-red-500/40 text-xs text-red-200">{error}</p>}
            {busy && !task?.mixing && <SongProgress task={task} kind={task?.version ? nameOf({ version: task.version, chorus: task.chorus ?? true, singer: task.singer ?? '', band: task.band ?? '' }) : ''} onCancel={taskId ? () => { songVocalApi.cancel(taskId).catch(e => setError(message(e))); } : undefined} />}
            {!busy && !task?.mixing && task?.status === 'failed' && <p role="alert" className="whitespace-pre-wrap p-3 rounded-lg bg-red-950/40 border border-red-500/40 text-xs text-red-200">{task.error}</p>}
            {!busy && !task?.mixing && task?.status === 'completed' && task.missed && <p role="alert" className="whitespace-pre-wrap break-words p-3 rounded-lg bg-amber-950/40 border border-amber-500/40 text-xs text-amber-200">{task.missed}</p>}
            {!busy && !task?.mixing && task?.status === 'cancelled' && <p className="text-sm text-slate-400">止めました。下の一覧から、続きを始められます。</p>}

            {songs.length > 0 && (
                <section className="space-y-3">
                    <h3 className="text-sm font-black text-slate-200">作った曲</h3>
                    {songs.map(song => (
                        <div key={song.song} className="space-y-2">
                            <div className="flex items-center justify-between gap-3 text-xs">
                                <span className="min-w-0 truncate font-bold text-slate-300">{song.title}{song.key !== 0 && <span className="ml-2 font-normal text-slate-400">キーを {steps(song.key).replace(/る$/, 'た')}</span>}</span>
                                <button type="button" disabled={busy} onClick={() => edit(song)} className="flex-shrink-0 px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">歌詞を直して作る</button>
                            </div>
                            {song.unfinished && !song.task_id && (
                                <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl border border-amber-500/30 bg-amber-500/5 text-xs text-amber-100">
                                    <span>{nameOf(song.unfinished)}は、途中で止まっています</span>
                                    <button type="button" disabled={busy} onClick={() => again(song.song)(song.unfinished!)}
                                        className="px-2 py-1 rounded bg-amber-600 text-white font-bold disabled:opacity-40">続きから作る</button>
                                </div>
                            )}
                            {song.anew && song.versions.length > 0 && !song.task_id && (
                                <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl border border-cyan-500/30 bg-cyan-500/5 text-xs text-cyan-100">
                                    <span className="min-w-0 flex-1 basis-64">{song.anew}。下の曲は残したまま、作り直せます</span>
                                    <button type="button" disabled={busy || !health?.ready} onClick={() => renew(song)}
                                        className="flex-shrink-0 px-2 py-1 rounded border border-cyan-500/40 font-bold hover:bg-cyan-900/40 disabled:opacity-40">新しい作り方で作り直す</button>
                                </div>
                            )}
                            {song.versions.map(result => {
                                const mixing = mixOf(song.song, result);
                                return (
                                    <SongResultCard key={`${result.version}-${result.chorus}-${result.singer}-${result.band}`} result={result} made={song.versions} versions={health?.versions ?? []} singers={singers} bands={bands} disabled={busy}
                                        mixing={busy && mixing ? { progress: Math.round(mixing.progress ?? 0), stage: mixing.stage ?? '準備中' } : null} mixError={!busy && mixing?.status === 'failed' ? mixing.error ?? '混ぜ直しが止まりました' : null}
                                        score={health?.openutau ? scoreOf(song.song, result.version) : undefined} onSing={sing(song.song)}
                                        onMake={again(song.song)} onMix={mix(song.song)} onDesk={kind => songVocalApi.desk(song.song, kind)} onCancel={() => { if (taskId) songVocalApi.cancel(taskId).catch(e => setError(message(e))); }} />
                                );
                            })}
                        </div>
                    ))}
                </section>
            )}

            <p className="text-[11px] text-slate-500 leading-relaxed">
                自分で聴くぶんには、そのまま使えます。公開するときは、元の曲の権利者の許可と、歌声の表記（標準の歌声と、名前に高音・低音・中音・プロの付く歌声は「コシラズ」、キャラクターは「VOICEVOX:ずんだもん」など）が要ります。旋律の読み取りに使う AI（SheetSage2）は非商用の約束なので、商用では使えません。
            </p>
        </div>
    );
};
