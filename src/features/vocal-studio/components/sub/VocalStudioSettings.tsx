import React from 'react';
import { AudioLines, Info, FileAudio, Music, Mic, Sparkles } from 'lucide-react';
import { MelodySource } from '../../types';

interface VocalStudioSettingsProps {
    melodySource: MelodySource;
    barsPerLine: number | null;
    vocalLevelDb: number;
    lyrics: string;
    isProcessing: boolean;
    // 漢字を読めるか。null はバックエンドに未確認 (起動していないなど)。
    kanjiReader: boolean | null;
    onMelodySourceChange: (source: MelodySource) => void;
    onBarsPerLineChange: (bars: number | null) => void;
    onVocalLevelChange: (db: number) => void;
    onLyricsChange: (lyrics: string) => void;
}

export const VocalStudioSettings: React.FC<VocalStudioSettingsProps> = ({
    melodySource,
    barsPerLine,
    vocalLevelDb,
    lyrics,
    isProcessing,
    kanjiReader,
    onMelodySourceChange,
    onBarsPerLineChange,
    onVocalLevelChange,
    onLyricsChange
}) => {
    const melodyOptions = [
        { id: 'auto', label: '自動', desc: 'おすすめ: 歌が入っていればその歌、無ければ楽器の主旋律', icon: <Sparkles className="w-4 h-4" /> },
        { id: 'instrumental', label: '楽器の主旋律', desc: 'リード楽器の旋律をなぞって歌う', icon: <Music className="w-4 h-4" /> },
        { id: 'vocal', label: '既存の歌', desc: '仮歌やガイドボーカルの旋律をなぞって歌う', icon: <Mic className="w-4 h-4" /> }
    ] as const;

    return (
        <div className="space-y-6">
            <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 rounded-2xl p-6 shadow-2xl">
                <h2 className="text-xl font-bold text-white mb-2 flex items-center gap-2">
                    <AudioLines className="w-5 h-5 text-purple-400" />
                    2. 歌メロの元にする旋律
                </h2>
                <div className="flex items-start gap-2 mb-6">
                    <Info className="w-4 h-4 text-purple-400 mt-0.5 shrink-0" />
                    <p className="text-sm text-slate-400">
                        インスト音源の旋律と拍を採譜し、その上に歌詞を割り当てます。歌は拍に合わせて置くので、元のインストに同期します。
                    </p>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    {melodyOptions.map((opt) => (
                        <button
                            key={opt.id}
                            onClick={() => onMelodySourceChange(opt.id)}
                            disabled={isProcessing}
                            aria-pressed={melodySource === opt.id}
                            className={`p-4 rounded-xl border flex flex-col items-start gap-2 transition-all duration-300 text-left ${
                                melodySource === opt.id
                                    ? 'bg-purple-500/20 border-purple-500 shadow-[0_0_15px_rgba(168,85,247,0.15)]'
                                    : 'bg-slate-950/50 border-white/5 hover:border-purple-500/30'
                            }`}
                        >
                            <div className={`p-2 rounded-lg ${melodySource === opt.id ? 'bg-purple-500/30 text-purple-300' : 'bg-slate-800 text-slate-400'}`}>
                                {opt.icon}
                            </div>
                            <div>
                                <div className={`font-semibold ${melodySource === opt.id ? 'text-white' : 'text-slate-300'}`}>{opt.label}</div>
                                <div className="text-xs text-slate-500 mt-1">{opt.desc}</div>
                            </div>
                        </button>
                    ))}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mt-6">
                    <label className="block">
                        <span className="text-sm font-medium text-slate-300">歌詞 1 行の長さ</span>
                        <select
                            value={barsPerLine ?? 'auto'}
                            onChange={e => onBarsPerLineChange(e.target.value === 'auto' ? null : Number(e.target.value))}
                            disabled={isProcessing}
                            className="mt-2 w-full bg-slate-950/50 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:ring-2 focus:ring-purple-500/50 focus:border-purple-500"
                        >
                            <option value="auto">自動（歌詞の長さとテンポから決める）</option>
                            <option value="1">1 小節</option>
                            <option value="2">2 小節</option>
                            <option value="4">4 小節</option>
                            <option value="8">8 小節</option>
                        </select>
                    </label>
                    <label className="block">
                        <span className="text-sm font-medium text-slate-300 flex justify-between">
                            歌声の音量
                            <span className="font-mono text-purple-300">{vocalLevelDb > 0 ? '+' : ''}{vocalLevelDb} dB</span>
                        </span>
                        <input
                            type="range"
                            min={-6}
                            max={12}
                            step={1}
                            value={vocalLevelDb}
                            onChange={e => onVocalLevelChange(Number(e.target.value))}
                            disabled={isProcessing}
                            className="mt-3 w-full accent-purple-500"
                        />
                        <span className="text-xs text-slate-500">伴奏に対する歌の大きさ（標準は +4 dB）</span>
                    </label>
                </div>
            </div>

            <div className="bg-slate-900/50 backdrop-blur-xl border border-white/10 rounded-2xl p-6 shadow-2xl">
                <h2 className="text-xl font-bold text-white mb-2 flex items-center gap-2">
                    <FileAudio className="w-5 h-5 text-purple-400" />
                    3. 歌詞の入力
                </h2>
                <div className="flex items-start gap-2 mb-4">
                    <Info className="w-4 h-4 text-purple-400 mt-0.5 shrink-0" />
                    <div className="text-sm text-slate-400 space-y-1">
                        <p>1 行が 1 フレーズになります。[Chorus] のようなタグだけの行は歌いません。</p>
                        {kanjiReader === false && (
                            <p className="text-amber-300/90">
                                漢字と英数字は読めません。ひらがな・カタカナで入力してください。
                            </p>
                        )}
                        {kanjiReader !== null && (
                            <p>
                                かなだけの行は書いたとおりに発音します。助詞の「は」「へ」は「わ」「え」と書いてください。
                            </p>
                        )}
                    </div>
                </div>
                <textarea
                    value={lyrics}
                    onChange={e => onLyricsChange(e.target.value)}
                    placeholder={'例）\nあさのひかりが まどをたたく\nあたらしいうたを はじめよう'}
                    className="w-full h-48 bg-slate-950/50 border border-slate-700 rounded-xl p-4 text-white focus:outline-none focus:ring-2 focus:ring-purple-500/50 focus:border-purple-500 transition-all resize-none font-mono text-sm leading-relaxed"
                    disabled={isProcessing}
                />
            </div>
        </div>
    );
};
