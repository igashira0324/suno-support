import { useState, useRef, useEffect, useCallback } from 'react';
import WaveSurfer from 'wavesurfer.js';
import RegionsPlugin from 'wavesurfer.js/dist/plugins/regions.esm.js';
import TimelinePlugin from 'wavesurfer.js/dist/plugins/timeline.esm.js';
import { SeparationResult, TrackType } from '../types';
import { toApiUrl } from '../../../api/client';
import { trackPath } from './useMvProduction';
import { clock } from '../../../clock';

export interface TimeRange {
    start: number;
    end: number;
}

const COLORS: Record<TrackType, { wave: string; progress: string }> = {
    original: { wave: '#059669', progress: '#10b981' },
    vocals: { wave: '#4338ca', progress: '#6366f1' },
    instrumental: { wave: '#6d28d9', progress: '#8b5cf6' },
};

const REGION_COLOR = 'rgba(255, 255, 255, 0.2)';
const MIN_RANGE = 0.05;                     // 秒。これより短い範囲は選ばせない
export const MAX_ZOOM = 200;                // 1 秒あたりのピクセル数。0 は曲全体を幅に収める

/**
 * 波形の表示と再生。作り直すのは曲・トラックが変わったときと、再読み込みを押したときだけ。
 * 音量やループは作り直さずに反映する (作り直すと再生が途切れ、音源をまた読み込む)。
 */
export const useWaveform = (
    result: SeparationResult | null,
    activeTrack: TrackType,
    volume: number,
    isLooping: boolean,
) => {
    const [isPlaying, setIsPlaying] = useState(false);
    const [duration, setDuration] = useState(0);
    const [currentTime, setCurrentTime] = useState(0);
    const [zoom, setZoom] = useState(0);
    const [selectedRegion, setSelectedRegion] = useState<TimeRange | null>(null);
    const [wavesurferError, setWavesurferError] = useState<string | null>(null);
    const [reloads, setReloads] = useState(0);

    const waveformRef = useRef<HTMLDivElement>(null);
    const wavesurfer = useRef<WaveSurfer | null>(null);
    const regions = useRef<RegionsPlugin | null>(null);
    const latest = useRef({ volume, isLooping, region: null as TimeRange | null });
    const resume = useRef({ time: 0, playing: false });
    const shown = useRef<SeparationResult | null>(null);

    latest.current = { volume, isLooping, region: selectedRegion };

    useEffect(() => {
        const container = waveformRef.current;
        if (!result || !container) return;

        if (shown.current !== result) {                         // 別の曲: 前の曲の位置と範囲を持ち込まない
            shown.current = result;
            resume.current = { time: 0, playing: false };
            latest.current.region = null;
            setSelectedRegion(null);
            setCurrentTime(0);
            setDuration(0);
        }
        setWavesurferError(null);

        const path = trackPath(result, activeTrack);
        if (!path) {
            setWavesurferError('このトラックの音源がありません。');
            return;
        }

        let ws: WaveSurfer | null = null;
        let ready = false;
        // 開発時は画面が 2 度続けて組み立てられる。少し待ってから作り、同じ音源を 2 回読み込まない
        const timer = window.setTimeout(() => {
            const marks = RegionsPlugin.create();
            const player = WaveSurfer.create({
                container,
                waveColor: COLORS[activeTrack].wave,
                progressColor: COLORS[activeTrack].progress,
                cursorColor: '#ffffff',
                barWidth: 2,
                barGap: 3,
                height: 128,
                url: toApiUrl(path),
                plugins: [
                    marks,
                    TimelinePlugin.create({             // 置き場所を渡すと、拡大して横に動かしたとき目盛りが付いてこない
                        height: 20,
                        style: { color: '#94a3b8', fontSize: '10px' },
                        formatTimeCallback: clock,
                    }),
                ],
                normalize: true,
                interact: true,
            });
            ws = player;
            wavesurfer.current = player;
            regions.current = marks;

            player.on('ready', () => {
                if (ws !== player) return;                      // 読み込んでいる間に別のトラックへ移った
                ready = true;
                setDuration(player.getDuration());
                player.setVolume(latest.current.volume);
                setZoom(0);
                if (resume.current.time > 0) player.setTime(Math.min(resume.current.time, player.getDuration()));
                const range = latest.current.region;
                const end = Math.min(range?.end ?? 0, player.getDuration());
                if (range && end - range.start >= MIN_RANGE) marks.addRegion({ start: range.start, end, color: REGION_COLOR });
                else setSelectedRegion(null);
                if (resume.current.playing) player.play().catch(() => undefined);
            });
            player.on('error', error => {
                if (ws === player) setWavesurferError(`音源を読み込めませんでした: ${error?.message || error}`);
            });
            player.on('timeupdate', setCurrentTime);
            player.on('play', () => setIsPlaying(true));
            player.on('pause', () => setIsPlaying(false));
            player.on('finish', () => setIsPlaying(false));

            marks.on('region-created', region => {
                marks.getRegions().forEach(other => { if (other.id !== region.id) other.remove(); });
                setSelectedRegion({ start: region.start, end: region.end });
            });
            marks.on('region-updated', region => setSelectedRegion({ start: region.start, end: region.end }));
            marks.on('region-out', region => { if (latest.current.isLooping) region.play(); });
            marks.enableDragSelection({ color: REGION_COLOR });
        }, 50);

        return () => {
            window.clearTimeout(timer);
            const player = ws;
            ws = null;
            wavesurfer.current = null;
            regions.current = null;
            if (!player) return;
            if (ready) resume.current = { time: player.getCurrentTime(), playing: player.isPlaying() };
            player.destroy();
            setIsPlaying(false);
        };
    }, [result, activeTrack, reloads]);

    useEffect(() => {
        wavesurfer.current?.setVolume(volume);
    }, [volume]);

    const handlePlayPause = () => { wavesurfer.current?.playPause().catch(() => undefined); };

    const handleZoom = (delta: number) => {
        if (!wavesurfer.current || !duration) return;
        const next = Math.max(0, Math.min(MAX_ZOOM, zoom + delta * 20));
        setZoom(next);
        wavesurfer.current.zoom(next);
    };

    /** 選ぶ範囲を置き直す。 */
    const selectRange = useCallback((start: number, end: number, color = REGION_COLOR) => {
        if (!regions.current || !wavesurfer.current) return;
        const last = wavesurfer.current.getDuration() || end;
        const from = Math.max(0, Math.min(start, last));
        const to = Math.max(from, Math.min(end, last));
        if (to - from < MIN_RANGE) return;
        regions.current.clearRegions();
        regions.current.addRegion({ start: from, end: to, color });
    }, []);

    const setStartHere = () => {
        const now = wavesurfer.current?.getCurrentTime() ?? 0;
        selectRange(now, selectedRegion && selectedRegion.end > now ? selectedRegion.end : now + 5);
    };

    const setEndHere = () => {
        const now = wavesurfer.current?.getCurrentTime() ?? 0;
        selectRange(selectedRegion && selectedRegion.start < now ? selectedRegion.start : now - 5, now);
    };

    const reload = () => setReloads(n => n + 1);

    return {
        waveformRef,
        isPlaying,
        duration,
        currentTime,
        zoom,
        selectedRegion,
        wavesurferError,
        handlePlayPause,
        handleZoom,
        selectRange,
        setStartHere,
        setEndHere,
        reload,
    };
};
