import React, { useState } from 'react';
import { ExternalLink, Loader2, Mic2, Music4, Undo2 } from 'lucide-react';
import { ScoreState } from '../types';

const Key: React.FC<{ children: string }> = ({ children }) => <kbd className="px-1 rounded bg-slate-800 text-slate-300">{children}</kbd>;

/** OpenUtau を開いたあとの手順。実際に窓で操作して、迷った所を書いてある (2026-12-29) */
const Guide: React.FC = () => (
    <div className="p-2 rounded bg-slate-950/40 text-slate-400 leading-relaxed space-y-2">
        <ol className="list-decimal pl-5 space-y-1">
            <li>OpenUtau の画面で、直したい区間（「Verse 1」などと書かれた青い帯）を<b className="text-slate-200">ダブルクリック</b>すると、音が並んだ画面（ピアノロール）が開きます。</li>
            <li>上に並ぶ道具から、左端の<b className="text-slate-200">矢印</b>（キーボードの <Key>1</Key>）を選びます。はじめに選ばれているペンでは、何もない所を押すと音が増えてしまいます。</li>
            <li>音を<b className="text-slate-200">上下に引っぱる</b>と高さが、<b className="text-slate-200">右の端を引っぱる</b>と長さが変わります。スペースキーで、下書きの声と伴奏が鳴ります。</li>
            <li>1 つの文字を 2 つの高さで歌わせるときは、<b className="text-slate-200">ナイフ</b>（<Key>5</Key>）で音を押すと、そこで分かれます。後ろの音の文字は「+」（のばす音）になります。</li>
            <li><Key>Ctrl</Key>+<Key>S</Key> で保存して、この画面に戻ってください。まちがえたら <Key>Ctrl</Key>+<Key>Z</Key> で戻せます。増えてしまった音は、右クリックの「音符を削除」で消せます。</li>
        </ol>
        <p>言葉は変えないでください（「歌詞を直して作る」で直します）。使うのは、音の高さ・長さ・分け方だけで、ビブラートや強弱の線は使いません。OpenUtau で鳴るのは下書きの声で、歌い直すと、この曲の歌声になります。</p>
    </div>
);

interface ScoreEditProps {
    score: ScoreState | null;                      // OpenUtau で開いたことがなければ null
    disabled: boolean;
    onOpen: () => Promise<void>;
    onReset: () => Promise<void>;                  // はじめの楽譜に戻すだけ
    onSing: (first: boolean) => void;              // いまの楽譜 (first なら、はじめの楽譜) で歌い直す
}

/** 楽譜を OpenUtau (VOCALOID にあたる OSS) のピアノロールで 1 音ずつ直し、直した楽譜で歌い直す (server/song_score_service.py)。 */
export const ScoreEdit: React.FC<ScoreEditProps> = ({ score, disabled, onOpen, onReset, onSing }) => {
    const [working, setWorking] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [opened, setOpened] = useState(false);
    const places = score?.edits?.length || score?.changed || 0;                                        // 1 つの音を 2 つに分けたものは、1 か所と数える
    const waiting = !!score && !score.problem && (score.changed > 0 ? !score.sung : !score.used);      // 直したのに、まだその楽譜で歌っていない

    const ask = async (job: () => Promise<void>, open: boolean) => {
        setWorking(true);
        setError(null);
        try {
            await job();
            setOpened(open);
        } catch (e) {
            setError(e instanceof Error ? e.message : String(e));
        } finally {
            setWorking(false);
        }
    };

    return (
        <section aria-label="楽譜を直す" className="p-3 rounded-lg border border-white/10 bg-slate-900/40 space-y-2 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="min-w-0 flex-1 basis-64 text-slate-400 leading-relaxed">
                    <span className="flex items-center gap-1.5 font-bold text-slate-200"><Music4 className="w-3.5 h-3.5 text-cyan-400" /> 楽譜を 1 音ずつ直す</span>
                    歌の高さ・長さ・のばし方を、OpenUtau のピアノロールで直せます。
                </p>
                <button type="button" disabled={working} onClick={() => void ask(onOpen, true)} className="flex flex-shrink-0 items-center gap-1.5 px-2 py-1 rounded border border-white/10 text-slate-200 hover:bg-slate-800 disabled:opacity-40">
                    {working ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ExternalLink className="w-3.5 h-3.5" />} OpenUtau で開く
                </button>
            </div>
            {error && <p role="alert" className="whitespace-pre-wrap break-all p-2 rounded bg-red-950/40 border border-red-500/40 text-red-200">{error}</p>}
            {(opened || !!score) && !waiting && !score?.problem && !(score && score.changed > 0) && <Guide />}
            {score?.problem && <p role="alert" className="whitespace-pre-wrap p-2 rounded bg-amber-950/40 border border-amber-500/40 text-amber-200">OpenUtau で直した楽譜は、このままでは歌えません。{'\n'}{score.problem}</p>}
            {waiting && (
                <div className="flex flex-wrap items-center justify-between gap-2 p-2 rounded bg-cyan-500/10 text-cyan-100">
                    <span>{score!.changed > 0 ? `OpenUtau で ${places} か所を直してあります。` : 'はじめの楽譜に戻してあります。'}いまの歌は、まだ前の楽譜のものです。</span>
                    <button type="button" disabled={disabled} onClick={() => onSing(false)} className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg font-bold bg-cyan-600 text-white disabled:opacity-40">
                        <Mic2 className="w-3.5 h-3.5" /> この楽譜で歌い直す（30〜40 分）
                    </button>
                </div>
            )}
            {!!score && score.changed > 0 && score.sung && <p className="text-emerald-300">OpenUtau で直した楽譜（{places} か所）で歌っています。</p>}
            {!!score && score.edits?.length > 0 && (
                <details open={waiting}>
                    <summary className="cursor-pointer text-slate-400 hover:text-slate-200">どこを直したか</summary>
                    <ul className="mt-1 max-h-48 overflow-y-auto space-y-0.5">
                        {score.edits.map(x => (
                            <li key={`${x.at}${x.kana}`} className="flex flex-wrap gap-x-2"><span className="tabular-nums text-slate-400">{x.clock}</span><span className="font-bold text-slate-200">「{x.kana}」</span><span className="text-slate-300">{x.did}</span></li>
                        ))}
                    </ul>
                    {waiting && <p className="mt-1 text-slate-500">覚えのない所があれば、OpenUtau に戻って直し、もう一度保存してください。</p>}
                </details>
            )}
            {(waiting || !!score?.problem) && (
                <details>
                    <summary className="cursor-pointer text-slate-400 hover:text-slate-200">OpenUtau の使い方</summary>
                    <div className="mt-1"><Guide /></div>
                </details>
            )}
            {!!score && score.changed > 0 && (
                <button type="button" disabled={disabled || working} title="直したファイルは、日付を付けて残ります" onClick={() => (score.sung ? onSing(true) : void ask(onReset, false))} className="flex items-center gap-1.5 px-2 py-1 rounded border border-white/10 text-slate-300 hover:bg-slate-800 disabled:opacity-40">
                    <Undo2 className="w-3.5 h-3.5" /> はじめの楽譜に戻{score.sung ? 'して歌い直す（30〜40 分）' : 'す'}
                </button>
            )}
        </section>
    );
};
