import React, { useEffect, useMemo, useRef } from 'react';
import { blockGains, Desk, DeskTrack, Moves, snap, TrackMove } from './moves';

export const SIDE = 216, HEIGHT = 58;                    // 左の欄の幅、1 段の高さ (px)
const COLOR = { voice: '#22d3ee', band: '#a78bfa' }, QUIET = '#475569';
const PIXELS = 8;                                       // 波形の上で、これだけ (px) 上下に動かすと 1 dB

export const inDb = (db: number) => `${db > 0 ? '+' : db < 0 ? '−' : ''}${Math.abs(db)} dB`;

const decoded = new Map<string, Uint8Array>();
const peaksOf = (desk: Desk, track: DeskTrack) => {
    const name = `${desk.stamp}/${track.key}`;
    if (!decoded.has(name)) decoded.set(name, Uint8Array.from(atob(track.peaks), c => c.charCodeAt(0)));
    return decoded.get(name)!;
};

interface TrackRowProps {
    desk: Desk;
    track: DeskTrack;
    moves: Moves;
    zoom: number;                                       // 1 秒の幅 (px)
    selected: string | null;                            // 選んでいるブロック (このトラックでなければ null)
    solo: boolean;
    dim: boolean;                                       // ほかのトラックだけを聴いている
    onTrack: (key: string, change: TrackMove) => void;
    onSolo: (key: string) => void;
    onPick: (key: string, block: string) => void;
    onBlock: (key: string, block: string, db: number) => void;
    onPlayFrom: (seconds: number) => void;
}

/** ミキサーの 1 段: 名前・消す・これだけ・音量と、行ごとに区切った波形。 */
export const TrackRow: React.FC<TrackRowProps> = React.memo(({ desk, track, moves, zoom, selected, solo, dim, onTrack, onSolo, onPick, onBlock, onPlayFrom }) => {
    const { key, name } = track;
    const own = moves.tracks[key], blocks = moves.blocks[key], takes = key === 'lead' ? moves.takes : undefined;
    const off = !!own?.off, gain = own?.gain ?? 0;
    const gains = useMemo(() => blockGains(desk, moves, key), [desk, moves, key]);
    const canvas = useRef<HTMLCanvasElement>(null);
    const width = Math.ceil(desk.seconds * zoom);
    const look = `${gains.join()}|${JSON.stringify([blocks, takes])}|${selected}|${dim}`;

    useEffect(() => {
        const page = canvas.current, ink = page?.getContext('2d');
        if (!page || !ink) return;
        const fine = Math.min(window.devicePixelRatio || 1, 30000 / width);
        page.width = Math.round(width * fine);
        page.height = Math.round(HEIGHT * fine);
        ink.scale(fine, fine);
        const peaks = peaksOf(desk, track), middle = HEIGHT / 2;
        ink.font = '600 11px system-ui, sans-serif';
        desk.blocks.forEach((b, k) => {
            const from = b.start * zoom, to = b.end * zoom, here = b.id === selected;
            ink.fillStyle = here ? 'rgba(34,211,238,0.16)' : b.kind === 'rest' ? 'rgba(2,6,23,0.55)' : b.kind === 'chorus' ? 'rgba(148,163,184,0.10)' : 'rgba(148,163,184,0.04)';
            ink.fillRect(from, 0, to - from, HEIGHT);
            ink.fillStyle = gains[k] && !dim ? COLOR[track.group] : QUIET;
            ink.globalAlpha = gains[k] ? 0.85 : 0.35;
            const tall = Math.sqrt(gains[k] || 1) * (middle - 4);
            for (let x = Math.floor(from); x < to; x++) {
                let peak = 0;
                for (let i = Math.floor(x / zoom * desk.peak_rate); i <= Math.floor((x + 1) / zoom * desk.peak_rate) && i < peaks.length; i++) peak = Math.max(peak, peaks[i]);
                const h = Math.min(middle - 1, peak / 255 * tall);
                if (h > 0.4) ink.fillRect(x, middle - h, 1, 2 * h);
            }
            ink.globalAlpha = 1;
            ink.fillStyle = 'rgba(148,163,184,0.22)';
            ink.fillRect(from, 0, 1, HEIGHT);
            if (here) {
                ink.strokeStyle = '#67e8f9';
                ink.lineWidth = 2;
                ink.strokeRect(from + 1, 1, to - from - 2, HEIGHT - 2);
            }
        });
        desk.blocks.forEach(b => {                                          // 動かした量と、差しかえた候補の札。波形の上に重ねるので、あとから描く
            const db = blocks?.[b.id], other = desk.takes[b.id]?.find(x => x.name === takes?.[b.id]);
            let left = b.start * zoom + 3;
            const tag = (text: string, color: string) => {
                const wide = ink.measureText(text).width + 8;
                ink.fillStyle = color;
                ink.fillRect(left, 3, wide, 15);
                ink.fillStyle = '#020617';
                ink.fillText(text, left + 4, 14);
                left += wide + 2;
            };
            if (db) tag(`${db > 0 ? '+' : '−'}${Math.abs(db)}`, db > 0 ? '#f59e0b' : '#38bdf8');
            if (other) tag(`${other.number} 番`, '#a3e635');
        });
    }, [desk, track, zoom, width, look]);                                // eslint-disable-line react-hooks/exhaustive-deps

    const drag = useRef<{ block: string; y: number; from: number; moved: boolean } | null>(null);
    const blockAt = (e: React.MouseEvent<HTMLCanvasElement>) => {
        const at = (e.clientX - e.currentTarget.getBoundingClientRect().left) / zoom;
        return desk.blocks.find(b => at < b.end) ?? desk.blocks[desk.blocks.length - 1];
    };

    return (
        <div className="flex border-b border-white/5" style={{ height: HEIGHT }}>
            <div className="sticky left-0 z-20 flex-shrink-0 px-2 py-1.5 bg-slate-900 border-r border-white/10 space-y-1" style={{ width: SIDE }}>
                <div className="flex items-center gap-1">
                    <span className={`min-w-0 flex-1 truncate text-xs font-bold ${off || dim ? 'text-slate-500' : 'text-slate-100'}`} title={name}>{name}</span>
                    <button type="button" aria-pressed={off} aria-label={`${name}を消す`} onClick={() => onTrack(key, { off: !off })}
                        className={`px-1.5 py-0.5 rounded text-[11px] ${off ? 'bg-rose-600 text-white font-bold' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'}`}>消す</button>
                    <button type="button" aria-pressed={solo} aria-label={`${name}だけを聴く`} title="聴くときだけのもので、仕上げには入りません" onClick={() => onSolo(key)}
                        className={`px-1.5 py-0.5 rounded text-[11px] ${solo ? 'bg-amber-400 text-slate-950 font-bold' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'}`}>だけ</button>
                </div>
                <div className="flex items-center gap-2">
                    <input type="range" min={desk.least} max={desk.most} step={0.5} value={gain} disabled={off} aria-label={`${name}の音量`} aria-valuetext={inDb(gain)} title="ダブルクリックで 0 に戻ります"
                        onChange={e => onTrack(key, { gain: Number(e.target.value) })} onDoubleClick={() => onTrack(key, { gain: 0 })} className="min-w-0 flex-1 h-4 accent-cyan-500 disabled:opacity-30" />
                    <span className={`w-14 text-right text-[11px] tabular-nums ${gain ? 'text-cyan-300 font-bold' : 'text-slate-500'}`}>{off ? '消音' : inDb(gain)}</span>
                </div>
            </div>
            <canvas ref={canvas} style={{ width, height: HEIGHT, touchAction: 'pan-x pan-y' }} className="flex-shrink-0 cursor-pointer" aria-hidden
                title="押すと選べます。上下に動かすと、そこだけ音量が変わります。ダブルクリックで、そこから聴けます"
                onPointerDown={e => {
                    const block = blockAt(e);
                    onPick(key, block.id);
                    if (e.pointerType === 'touch' || e.button) return;
                    drag.current = { block: block.id, y: e.clientY, from: blocks?.[block.id] ?? 0, moved: false };
                    e.currentTarget.setPointerCapture(e.pointerId);
                }}
                onPointerMove={e => {
                    const now = drag.current;
                    if (!now) return;
                    const up = now.y - e.clientY;
                    if (!now.moved && Math.abs(up) < 4) return;
                    now.moved = true;
                    onBlock(key, now.block, snap(desk, now.from + up / PIXELS));
                }}
                onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
                onDoubleClick={e => onPlayFrom(blockAt(e).start)} />
        </div>
    );
});
TrackRow.displayName = 'TrackRow';
