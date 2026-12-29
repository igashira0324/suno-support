import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Loader2, Pause, Play, Redo2, Undo2, X, ZoomIn, ZoomOut } from 'lucide-react';
import { countOf, Moves, NOTHING, same, setBlock, setTake, setTrack, snap, TrackMove } from './moves';
import { DeskPlayer, Opened } from './player';
import { clock, LineEditor } from './LineEditor';
import { SIDE, TrackRow } from './TrackRow';

interface MixerProps {
    title: string;
    draftKey: string;                                   // 途中の内容を、このブラウザに残しておく名前
    disabled: boolean;                                  // ほかの曲を作っているあいだは、仕上げられない
    load: () => Promise<Opened>;
    onFinish: (moves: Moves) => void;
    onClose: () => void;
}

const NOBODY: ReadonlySet<string> = new Set();
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** 前に開いたときの、途中の内容。仕上げが新しくなっていたら (stamp)、行や候補が変わっているので使わない */
const draftOf = (key: string, stamp: string): Moves | null => {
    try {
        const kept = JSON.parse(localStorage.getItem(key) ?? 'null');
        return kept?.stamp === stamp ? kept.moves : null;
    } catch {
        return null;
    }
};
const button = 'flex items-center gap-1.5 px-2 py-1.5 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40';

/**
 * ミキサー: 仕上げた曲の、歌・コーラス・楽器を、聴きながら 1 つずつ動かす。DAW (REAPER など) の考え方のうち、AI ミックスに足りなかったもの
 * (その場で聴きながら・1 行ずつ・消す・これだけ・元に戻す・歌い直しの候補から選ぶ) を、自分たちで作ったもの。仕上げは research/vocal_add_v4/mix_engineer.py。
 */
export const Mixer: React.FC<MixerProps> = ({ title, draftKey, disabled, load, onFinish, onClose }) => {
    const box = useRef<HTMLDialogElement>(null), view = useRef<HTMLDivElement>(null), head = useRef<HTMLDivElement>(null), time = useRef<HTMLSpanElement>(null);
    const [opened, setOpened] = useState<Opened | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [steps, setSteps] = useState<{ past: Moves[]; now: Moves; next: Moves[] }>({ past: [], now: NOTHING, next: [] });
    const [solo, setSolo] = useState<ReadonlySet<string>>(NOBODY);
    const [before, setBefore] = useState(false);        // いまの仕上げのほうを聴いている (聴き比べ)
    const [spot, setSpot] = useState<{ track: string; block: string } | null>(null);
    const [looping, setLooping] = useState(false);
    const [zoom, setZoom] = useState(14);
    const [resumed, setResumed] = useState(false);      // 前の途中の内容から始めた
    const [, redraw] = useState(0);
    const player = useRef<DeskPlayer | null>(null);
    const last = useRef<{ what: string; at: number }>({ what: '', at: 0 });
    const { desk } = opened ?? {}, moves = steps.now;

    useEffect(() => {                                   // 開いているあいだ、後ろのページは動かさない
        const page = document.documentElement.style, was = page.overflow;
        page.overflow = 'hidden';
        return () => { page.overflow = was; };
    }, []);
    useEffect(() => {
        if (!box.current?.open) box.current?.showModal();
        box.current?.focus();                           // はじめのボタン (閉じる) でなく、画面全体でキーを受ける
        let gone = false;
        load().then(got => {
            if (gone) return;
            const draft = draftOf(draftKey, got.desk.stamp), start = draft && !same(draft, got.desk.moves) ? draft : got.desk.moves;
            const made = new DeskPlayer(got.desk, got.power, got.sounds);
            made.onChange = () => redraw(n => n + 1);
            made.onError = e => setError(message(e));
            player.current = made;
            setSteps({ past: start === got.desk.moves ? [] : [got.desk.moves], now: start, next: [] });
            setResumed(start !== got.desk.moves);
            setSpot({ track: 'lead', block: (got.desk.blocks.find(b => b.kind !== 'rest') ?? got.desk.blocks[0]).id });
            setOpened(got);
        }).catch(e => { if (!gone) setError(message(e)); });
        return () => { gone = true; player.current?.close(); player.current = null; };
    }, []);                                             // eslint-disable-line react-hooks/exhaustive-deps

    useEffect(() => { if (desk) player.current?.set(before ? desk.moves : moves, solo); }, [desk, moves, before, solo]);
    useEffect(() => { if (desk) localStorage.setItem(draftKey, JSON.stringify({ stamp: desk.stamp, moves })); }, [desk, moves, draftKey]);

    // 再生位置の線と時刻。1 秒に何十回も動くので、React を通さずに直接動かす。線が見えているあいだは、画面もいっしょに進む (ほかの所を見ているときは、引き戻さない)
    useEffect(() => {
        if (!desk) return undefined;
        let frame = 0, was = 0, played = false;
        const draw = () => {
            frame = requestAnimationFrame(draw);
            const now = player.current, page = view.current;
            if (!now || !page || !head.current || !time.current) return;
            const x = now.position * zoom, wide = page.clientWidth - SIDE, from = page.scrollLeft;
            head.current.style.transform = `translateX(${SIDE + x}px)`;
            time.current.textContent = `${clock(now.position)} / ${clock(desk.seconds)}`;
            if (now.playing && (!played || (was >= from && was <= from + wide)) && (x < from || x > from + wide * 0.9)) page.scrollLeft = Math.max(0, x - wide * 0.1);
            was = x;
            played = now.playing;
        };
        draw();
        return () => cancelAnimationFrame(frame);
    }, [desk, zoom]);

    /** 1 つ動かす。同じ所を続けて動かしているあいだは、まとめて 1 回と数える (元に戻すとき) */
    const edit = useCallback((what: string, change: (was: Moves) => Moves) => {
        const now = Date.now(), on = what !== '' && last.current.what === what && now - last.current.at < 900;
        last.current = { what, at: now };
        setBefore(false);
        setSteps(s => {
            const to = change(s.now);
            return same(to, s.now) ? s : { past: on && s.past.length ? s.past : [...s.past.slice(-99), s.now], now: to, next: [] };
        });
    }, []);
    const undo = useCallback(() => { last.current.what = ''; setBefore(false); setSteps(s => (s.past.length ? { past: s.past.slice(0, -1), now: s.past[s.past.length - 1], next: [s.now, ...s.next] } : s)); }, []);
    const redo = useCallback(() => { last.current.what = ''; setBefore(false); setSteps(s => (s.next.length ? { past: [...s.past, s.now], now: s.next[0], next: s.next.slice(1) } : s)); }, []);
    const onTrack = useCallback((key: string, change: TrackMove) => edit(`${key}/${Object.keys(change)}`, was => setTrack(was, key, change)), [edit]);
    const onBlock = useCallback((key: string, block: string, db: number) => edit(`${key}/${block}`, was => setBlock(was, key, block, db)), [edit]);
    const onSolo = useCallback((key: string) => setSolo(was => { const now = new Set(was); if (!now.delete(key)) now.add(key); return now; }), []);
    const onPlayFrom = useCallback((seconds: number) => { void player.current?.play(seconds); }, []);

    const block = useMemo(() => desk?.blocks.find(b => b.id === spot?.block), [desk, spot]);
    useEffect(() => {                                   // 前の行・次の行で、画面の外へ出たとき
        const page = view.current;
        if (!page || !block) return;
        const wide = page.clientWidth - SIDE;
        if (block.end * zoom < page.scrollLeft || block.start * zoom > page.scrollLeft + wide) page.scrollLeft = Math.max(0, block.start * zoom - wide * 0.2);
    }, [block, zoom]);
    const loopTo = useCallback((id: string | null) => {                    // 選んだ行の少し前から、少し後まで
        const found = id && desk ? desk.blocks.find(b => b.id === id) : null, now = player.current;
        setLooping(!!found);
        if (!now || !desk) return;
        now.loop = found ? [Math.max(0, found.start - 0.7), Math.min(desk.seconds - 0.1, found.end + 0.5)] : null;
        if (found) void now.play(now.loop![0]);
    }, [desk]);
    const onPick = useCallback((track: string, id: string) => {
        setSpot(was => (was?.track === track && was.block === id ? was : { track, block: id }));
        if (looping && id !== spot?.block) loopTo(id);
    }, [looping, spot, loopTo]);
    const toggle = () => { const now = player.current; if (now) { if (now.playing || now.waiting) now.stop(); else void now.play(); } };

    /** マウスで押したボタンにキーが残ると、次のスペースキーで、もう一度そのボタンを押してしまう。スペースは、いつも再生と停止にする */
    const release = (e: React.MouseEvent) => { if (e.detail && (e.target as HTMLElement).closest('button')) box.current?.focus(); };
    const keys = (e: React.KeyboardEvent) => {
        const on = (e.target as HTMLElement).tagName, typing = on === 'INPUT' || on === 'SELECT';
        if ((e.ctrlKey || e.metaKey) && !e.altKey && 'zy'.includes(e.key.toLowerCase())) {
            e.preventDefault();
            if (e.key.toLowerCase() === 'y' || e.shiftKey) redo(); else undo();
        } else if (e.key === ' ' && on !== 'BUTTON' && on !== 'SELECT') {
            e.preventDefault();
            toggle();
        } else if (!typing && desk && spot && /^Arrow/.test(e.key)) {
            e.preventDefault();
            const at = desk.blocks.findIndex(b => b.id === spot.block), up = e.key === 'ArrowUp' ? 0.5 : e.key === 'ArrowDown' ? -0.5 : 0;
            if (up) onBlock(spot.track, spot.block, snap(desk, (moves.blocks[spot.track]?.[spot.block] ?? 0) + up));
            else onPick(spot.track, (desk.blocks[at + (e.key === 'ArrowRight' ? 1 : -1)] ?? desk.blocks[at]).id);
        }
    };

    const now = player.current, changed = !!desk && !same(moves, desk.moves), count = countOf(moves);
    const parts = useMemo(() => desk?.blocks.reduce<{ label: string; start: number; end: number }[]>((out, b) => {      // 区間の見出し
        const part = out[out.length - 1];
        if (part && part.label === b.label && !(b.kind !== 'rest' && Number(b.id) % 100 === 0)) part.end = b.end;
        else out.push({ label: b.label, start: b.start, end: b.end });
        return out;
    }, []), [desk]);

    return (
        <dialog ref={box} tabIndex={-1} aria-label="ミキサー" onClose={onClose} onKeyDown={keys} onClick={release} className="!m-0 p-0 outline-none w-full h-full max-w-none max-h-none bg-slate-950 text-slate-200">
            <div className="h-full flex flex-col">
                <header className="flex-shrink-0 px-3 py-2 space-y-2 border-b border-white/10 text-xs">
                    <div className="flex items-center gap-3">
                        <h2 className="min-w-0 flex-1 truncate text-sm font-black text-slate-100">ミキサー<span className="ml-2 text-xs font-normal text-slate-400">{title}</span></h2>
                        <button type="button" onClick={() => box.current?.close()} className={button}><X className="w-3.5 h-3.5" /> 閉じる</button>
                    </div>
                    {desk && (
                        <div className="flex flex-wrap items-center gap-2">
                            <button type="button" onClick={toggle} className="flex items-center gap-1.5 w-24 justify-center py-1.5 rounded-lg font-bold bg-cyan-600 text-white">
                                {now?.waiting ? <Loader2 className="w-4 h-4 animate-spin" /> : now?.playing ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                                {now?.playing || now?.waiting ? '止める' : '聴く'}
                            </button>
                            <span ref={time} className="w-24 text-center tabular-nums text-slate-300" />
                            <div role="group" aria-label="聴き比べ" className="flex rounded-lg overflow-hidden border border-white/10">
                                {([[true, 'いまの仕上げ'], [false, '動かしたあと']] as const).map(([value, label]) => (
                                    <button key={label} type="button" aria-pressed={before === value} disabled={!changed} onClick={() => setBefore(value)} title="鳴らしたまま切り替えられます。全体の大きさは、自動でそろえています"
                                        className={`px-3 py-1.5 font-bold disabled:opacity-40 ${before === value ? 'bg-cyan-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-slate-200'}`}>{label}</button>
                                ))}
                            </div>
                            <button type="button" className={button} disabled={!steps.past.length} onClick={undo} title="Ctrl + Z"><Undo2 className="w-3.5 h-3.5" /> 元に戻す</button>
                            <button type="button" className={button} disabled={!steps.next.length} onClick={redo} title="Ctrl + Y"><Redo2 className="w-3.5 h-3.5" /> やり直す</button>
                            <button type="button" className={button} disabled={!count} onClick={() => edit('', () => NOTHING)}>全部、自動に戻す</button>
                            <span className="flex items-center gap-1">
                                <button type="button" className={button} aria-label="波形を縮める" disabled={zoom <= 4} onClick={() => setZoom(z => Math.max(4, z / 1.5))}><ZoomOut className="w-3.5 h-3.5" /></button>
                                <button type="button" className={button} aria-label="波形を広げる" disabled={zoom >= 45} onClick={() => setZoom(z => Math.min(45, z * 1.5))}><ZoomIn className="w-3.5 h-3.5" /></button>
                            </span>
                            <button type="button" disabled={disabled || !changed} title={disabled ? 'ほかの曲を作っています。終わってから押してください' : undefined} onClick={() => { onFinish(moves); box.current?.close(); }} className="ml-auto px-3 py-1.5 rounded-lg font-bold bg-emerald-600 text-white disabled:opacity-40">
                                この内容で仕上げる（1〜2 分）
                            </button>
                        </div>
                    )}
                    {desk && (
                        <p className="text-slate-500">
                            左のつまみで、曲を通した音量。波形を上下に動かすと、その行だけの音量。{resumed ? '前に動かした内容の続きです。' : ''}
                            {changed ? `${count ? `動かした所 ${count}。` : '全部、自動に戻してあります。'}まだ仕上げていません（閉じても、途中の内容は残ります）` : '仕上げるまで、曲は変わりません'}
                        </p>
                    )}
                    {error && <p role="alert" className="whitespace-pre-wrap p-2 rounded bg-red-950/40 border border-red-500/40 text-red-200">{error}</p>}
                </header>

                {!desk && !error && <p className="flex-1 flex items-center justify-center gap-2 text-sm text-slate-400"><Loader2 className="w-4 h-4 animate-spin" /> 音を並べています…</p>}
                {desk && (
                    <div ref={view} className="flex-1 min-h-0 overflow-auto overscroll-contain">
                        <div className="relative" style={{ width: SIDE + Math.ceil(desk.seconds * zoom) }}>
                            <div className="sticky top-0 z-30 flex bg-slate-950 border-b border-white/10 text-[11px]">
                                <div className="sticky left-0 z-10 flex-shrink-0 px-2 py-1 bg-slate-950 border-r border-white/10 text-slate-500" style={{ width: SIDE }}>押すと、そこへ移ります</div>
                                <div className="relative h-10 cursor-pointer" style={{ width: Math.ceil(desk.seconds * zoom) }}
                                    onClick={e => player.current?.seek((e.clientX - e.currentTarget.getBoundingClientRect().left) / zoom)}>
                                    {parts?.map(p => <span key={p.start} className="absolute top-0 h-5 px-1 truncate border-l border-white/20 text-slate-400" style={{ left: p.start * zoom, width: (p.end - p.start) * zoom }}>{p.label}</span>)}
                                    {desk.blocks.filter(b => b.text).map(b => (
                                        <span key={b.id} title={b.text} className={`absolute top-5 h-5 px-1 truncate border-l border-white/10 ${b.id === spot?.block ? 'text-cyan-300 font-bold' : 'text-slate-300'}`} style={{ left: b.start * zoom, width: (b.end - b.start) * zoom }}>{b.text}</span>
                                    ))}
                                </div>
                            </div>
                            {desk.tracks.map(track => (
                                <TrackRow key={track.key} desk={desk} track={track} moves={before ? desk.moves : moves} zoom={zoom} selected={spot?.track === track.key ? spot.block : null} solo={solo.has(track.key)}
                                    dim={solo.size > 0 && !solo.has(track.key)} onTrack={onTrack} onSolo={onSolo} onPick={onPick} onBlock={onBlock} onPlayFrom={onPlayFrom} />
                            ))}
                            <div ref={head} aria-hidden className="absolute top-0 bottom-0 left-0 z-10 w-px bg-amber-300 pointer-events-none" />
                        </div>
                    </div>
                )}
                {desk && block && spot && (
                    <footer className="flex-shrink-0 px-3 py-2 border-t border-white/10 bg-slate-900">
                        <LineEditor desk={desk} moves={before ? desk.moves : moves} track={spot.track} block={block} looping={looping} onPick={onPick} onBlock={onBlock}
                            onTake={(line, name) => edit('', was => setTake(desk, was, line, name))} onLoop={() => loopTo(looping ? null : block.id)} />
                    </footer>
                )}
            </div>
        </dialog>
    );
};
