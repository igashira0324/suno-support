import React, { useEffect, useRef, useState } from 'react';
import WaveSurfer from 'wavesurfer.js';
import { Play, Pause, Volume2, VolumeX } from 'lucide-react';
import { clock } from '../clock';

const COLORS = {
    indigo: '#6366f1',
    emerald: '#10b981',
    amber: '#f59e0b',
    purple: '#a855f7',
} as const;

interface WaveformPlayerProps {
    src: string;
    subtitle?: string;
    theme?: keyof typeof COLORS;
}

const WaveformPlayer: React.FC<WaveformPlayerProps> = ({ src, subtitle, theme = 'indigo' }) => {
    const containerRef = useRef<HTMLDivElement>(null);
    const wavesurfer = useRef<WaveSurfer | null>(null);
    const [isPlaying, setIsPlaying] = useState(false);
    const [duration, setDuration] = useState(0);
    const [currentTime, setCurrentTime] = useState(0);
    const [volume, setVolume] = useState(1);
    const [isMuted, setIsMuted] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const loudness = isMuted ? 0 : volume;
    const latestLoudness = useRef(loudness);
    latestLoudness.current = loudness;

    useEffect(() => {
        if (!containerRef.current || !src) return;
        let gone = false;
        const ws = WaveSurfer.create({
            container: containerRef.current,
            waveColor: `${COLORS[theme]}66`,
            progressColor: COLORS[theme],
            cursorColor: COLORS[theme],
            url: src,
            barWidth: 2,
            barGap: 3,
            height: 60,
            normalize: true,
        });
        wavesurfer.current = ws;
        setError(null);
        setIsPlaying(false);
        setDuration(0);
        setCurrentTime(0);

        ws.on('ready', () => {
            if (gone) return;
            setDuration(ws.getDuration());
            ws.setVolume(latestLoudness.current);
        });
        ws.on('error', () => { if (!gone) setError('音源を読み込めませんでした'); });
        ws.on('play', () => setIsPlaying(true));
        ws.on('pause', () => setIsPlaying(false));
        ws.on('finish', () => setIsPlaying(false));
        ws.on('timeupdate', setCurrentTime);

        return () => {
            gone = true;
            wavesurfer.current = null;
            ws.destroy();
        };
    }, [src, theme]);

    useEffect(() => {
        wavesurfer.current?.setVolume(loudness);
    }, [loudness]);

    return (
        <div className="bg-slate-900/50 rounded-xl p-4 border border-white/5 flex gap-4 items-center w-full">
            <div className="flex flex-col items-center gap-3 shrink-0">
                <button
                    type="button"
                    onClick={() => { wavesurfer.current?.playPause().catch(() => undefined); }}
                    aria-label={isPlaying ? '一時停止' : '再生'}
                    className="w-12 h-12 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white flex items-center justify-center transition-all shadow-lg shadow-indigo-500/20"
                >
                    {isPlaying ? <Pause className="w-5 h-5 fill-current" /> : <Play className="w-5 h-5 fill-current ml-0.5" />}
                </button>

                <div className="flex items-center justify-center bg-slate-950/50 rounded-lg p-1 border border-white/5 w-24">
                    <button
                        type="button"
                        onClick={() => setIsMuted(!isMuted)}
                        aria-label={isMuted ? '消音を解除' : '消音'}
                        className="p-1 text-slate-400 hover:text-white rounded-md transition-colors"
                    >
                        {loudness === 0 ? <VolumeX className="w-3 h-3" /> : <Volume2 className="w-3 h-3" />}
                    </button>
                    <input
                        type="range"
                        min="0"
                        max="1"
                        step="0.05"
                        value={loudness}
                        aria-label="音量"
                        onChange={(e) => {
                            setVolume(parseFloat(e.target.value));
                            setIsMuted(false);
                        }}
                        className="w-14 h-1 mx-1.5 bg-slate-700 rounded-lg appearance-none cursor-pointer accent-indigo-500"
                    />
                </div>
            </div>

            <div className="flex-1 min-w-0 flex flex-col justify-center">
                <div className="mb-2 flex items-baseline justify-between text-[10px] font-mono">
                    <span className="text-slate-400 truncate pr-4">{subtitle}</span>
                    <span className="text-slate-400 shrink-0">{clock(currentTime)} / {clock(duration)}</span>
                </div>
                <div ref={containerRef} className="w-full" />
                {error && <p className="text-xs text-rose-400">{error}</p>}
            </div>
        </div>
    );
};

export default WaveformPlayer;
