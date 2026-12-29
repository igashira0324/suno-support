/**
 * ミキサーの計算。動かした内容 (Moves) から、トラックごとの時刻ごとの倍率と、曲全体の大きさを決める。
 * 仕上げの側 (research/vocal_add_v4/mix_desk.py) と同じ式なので、片方だけを変えない。聴いたとおりに仕上がらなくなる。
 */

export interface TrackMove {
    gain?: number;                                       // dB
    off?: boolean;                                       // 消す
}

/** 動かした内容。どれも、自動で決めた仕上げからの差。空なら、自動のまま */
export interface Moves {
    tracks: Record<string, TrackMove>;
    blocks: Record<string, Record<string, number>>;      // トラック → 行 → dB
    takes: Record<string, string>;                       // 行 → 歌い直しの名前
}

export interface DeskTrack {
    key: string;
    name: string;
    group: 'voice' | 'band';
    follow: string | null;                               // いっしょに動くトラック (響きは、もとの歌に付いていく)
    peaks: string;                                       // 波形 (base64。0〜255 = 大きさの平方根)
}

/** 歌詞の 1 行ぶん。歌の休む所 (前奏・間奏・後奏) は kind が rest */
export interface DeskBlock {
    id: string;
    start: number;
    end: number;
    text: string;
    label: string;
    kind: string;
}

/** 歌い直しの候補 */
export interface Take {
    number: number;
    name: string;
    wrong: number;                                       // 聞き違えられた文字の数
    heard: string;                                       // そのときに聞こえた言葉
    off: number;                                         // 楽譜の高さから外れている時間の割合
    used: boolean;                                       // AI が点数で選んだもの
}

/** サーバーから届く、ミキサーのもと (server/song_desk_service.py) */
export interface Desk {
    stamp: string;
    seconds: number;
    frames: number;
    rate: number;
    chunk: number;                                       // 音の 1 コマの長さ (秒)
    scale: number;                                       // 届いた音に掛ける倍率
    peak_rate: number;                                   // 波形の、1 秒の点の数
    lufs: number;                                        // 仕上げの大きさ
    least: number;                                       // 動かせる幅 (dB)
    most: number;
    tracks: DeskTrack[];
    blocks: DeskBlock[];
    edges: [number, number][];                           // となりのブロックへ移る時間
    takes: Record<string, Take[]>;
    baked: Record<string, string>;                       // 歌にもう入っている、差しかえた行
    moves: Moves;                                        // いまの仕上げの、動かした内容
}

/** 倍率の折れ線 */
export interface Line { t: number[]; y: number[] }

export const NOTHING: Moves = { tracks: {}, blocks: {}, takes: {} };
export const TAKE = 'take';                              // 差しかえた行の歌を鳴らす、画面の中だけのトラック

/** その所の上げ下げ (dB)。消してあれば null */
export function decibels(desk: Desk, moves: Moves, key: string, block: string): number | null {
    let total = 0;
    for (const k of [key, desk.tracks.find(t => t.key === key)?.follow]) {
        if (!k) continue;
        const own = moves.tracks[k];
        if (own?.off) return null;
        total += (own?.gain ?? 0) + (moves.blocks[k]?.[block] ?? 0);
    }
    return total;
}

/** ブロックごとの倍率 */
export function blockGains(desk: Desk, moves: Moves, key: string): number[] {
    return desk.blocks.map(b => {
        const db = decibels(desk, moves, key, b.id);
        return db === null ? 0 : 10 ** (db / 20);
    });
}

export function lineOf(desk: Desk, gains: number[]): Line {
    const t = [0], y = [gains[0]];
    desk.edges.forEach(([a, b], k) => { t.push(a, b); y.push(gains[k], gains[k + 1]); });
    return { t, y };
}

export function valueAt(line: Line, at: number): number {
    const { t, y } = line;
    let k = t.length - 1;
    while (k > 0 && t[k] > at) k--;
    if (k === t.length - 1 || at <= t[k]) return y[k];
    return y[k] + (y[k + 1] - y[k]) * (at - t[k]) / (t[k + 1] - t[k]);
}

const chosenBy = (desk: Desk, line: string) => desk.takes[line]?.find(x => x.used)?.name;

/** その行で、いま選ばれている歌 */
export const takeOf = (desk: Desk, moves: Moves, line: string): string | undefined => moves.takes[line] ?? chosenBy(desk, line);

/** 届いている歌 (lead) とは別の候補が選ばれている行 {行: 候補の名前} */
export function swapped(desk: Desk, moves: Moves): Record<string, string> {
    const out: Record<string, string> = {};
    for (const line of Object.keys(desk.takes)) {
        const want = takeOf(desk, moves, line);
        if (want && want !== (desk.baked[line] ?? chosenBy(desk, line))) out[line] = want;
    }
    return out;
}

/** 鳴らすときの、トラックごとの折れ線。差しかえた行は、歌 (lead) を止めて TAKE のほうで鳴らす。solo があれば、それだけを鳴らす */
export function playLines(desk: Desk, moves: Moves, solo: ReadonlySet<string>): Record<string, Line> {
    const other = swapped(desk, moves), out: Record<string, Line> = {};
    for (const { key } of desk.tracks) {
        const gains = blockGains(desk, moves, key).map(g => (solo.size && !solo.has(key) ? 0 : g));
        if (key !== 'lead') { out[key] = lineOf(desk, gains); continue; }
        out.lead = lineOf(desk, gains.map((g, k) => (desk.blocks[k].id in other ? 0 : g)));
        out[TAKE] = lineOf(desk, gains.map((g, k) => (desk.blocks[k].id in other ? g : 0)));
    }
    return out;
}

/**
 * 動かしたあとの、曲全体の大きさ (LUFS、ITU-R BS.1770)。power = 0.1 秒ごとの、トラックどうしの掛け合わせ (i ≤ j の組の順)。
 * これで、動かす前と同じ大きさにそろえて鳴らす。大きいほうが良く聞こえてしまうので、そろえないと聴き比べにならない。
 */
export function loudness(desk: Desk, power: Float32Array, moves: Moves): number {
    const n = desk.tracks.length, pairs = n * (n + 1) / 2, count = power.length / pairs;
    const lines = desk.tracks.map(t => lineOf(desk, blockGains(desk, moves, t.key))), each = new Float64Array(count), g = new Float64Array(n), at = new Int32Array(n);
    for (let s = 0; s < count; s++) {
        const time = (s + 0.5) / 10;
        for (let i = 0; i < n; i++) {
            const { t, y } = lines[i];
            while (at[i] + 1 < t.length && t[at[i] + 1] <= time) at[i]++;
            const k = at[i];
            g[i] = k + 1 < t.length ? y[k] + (y[k + 1] - y[k]) * (time - t[k]) / (t[k + 1] - t[k]) : y[k];
        }
        let sum = 0, p = s * pairs;
        for (let i = 0; i < n; i++) for (let j = i; j < n; j++) sum += g[i] * g[j] * power[p++];
        each[s] = sum;
    }
    const level = (x: number) => -0.691 + 10 * Math.log10(Math.max(x, 1e-12));
    const mean = (x: number[]) => x.reduce((a, b) => a + b, 0) / x.length;
    const four: number[] = [];
    for (let s = 0; s + 4 <= count; s++) four.push((each[s] + each[s + 1] + each[s + 2] + each[s + 3]) / 4);
    const on = four.filter(x => level(x) >= -70);
    if (!on.length) return -70;
    const line = level(mean(on)) - 10;
    return level(mean(on.filter(x => level(x) > line)));
}

/** 曲全体を、仕上げの大きさに戻す倍率 */
export function makeup(desk: Desk, power: Float32Array, moves: Moves): number {
    const got = loudness(desk, power, moves);
    return got > -60 ? 10 ** ((desk.lufs - got) / 20) : 1;
}

// ── 動かす ───────────────────────────────────────────────────────────

/** 動かせる幅に収め、0.5 dB 刻みにする */
export const snap = (desk: Desk, db: number) => Math.min(desk.most, Math.max(desk.least, Math.round(db * 2) / 2));

export function setTrack(moves: Moves, key: string, change: TrackMove): Moves {
    const own = { ...moves.tracks[key], ...change };
    if (!own.gain) delete own.gain;
    if (!own.off) delete own.off;
    const { [key]: _was, ...tracks } = moves.tracks;
    return { ...moves, tracks: Object.keys(own).length ? { ...tracks, [key]: own } : tracks };
}

export function setBlock(moves: Moves, key: string, block: string, db: number): Moves {
    const { [block]: _was, ...own } = moves.blocks[key] ?? {};
    if (db) own[block] = db;
    const { [key]: _own, ...blocks } = moves.blocks;
    return { ...moves, blocks: Object.keys(own).length ? { ...blocks, [key]: own } : blocks };
}

/** name = 候補の名前。AI が選んだものに戻すときは、記録を消す */
export function setTake(desk: Desk, moves: Moves, line: string, name: string): Moves {
    const { [line]: _was, ...takes } = moves.takes;
    return { ...moves, takes: name === chosenBy(desk, line) ? takes : { ...takes, [line]: name } };
}

/** 動かした所の数 */
export const countOf = (moves: Moves) => Object.keys(moves.tracks).length + Object.values(moves.blocks).reduce((n, own) => n + Object.keys(own).length, 0) + Object.keys(moves.takes).length;

const sorted = (x: unknown): unknown => (x && typeof x === 'object' ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, v]) => [k, sorted(v)])) : x);
export const same = (a: Moves, b: Moves) => JSON.stringify(sorted(a)) === JSON.stringify(sorted(b));
