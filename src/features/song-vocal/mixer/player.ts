import { Desk, Line, playLines, swapped, TAKE, valueAt, Moves, makeup } from './moves';

/** 音の取り寄せ口 */
export interface Sounds {
    chunk: (k: number) => Promise<ArrayBuffer>;                          // k 番目のコマの、全部のトラック
    take: (line: string, name: string) => Promise<ArrayBuffer>;          // その行の、別の候補
}

/** 開いたミキサー: 並びと、大きさの計算用の表 (moves.ts の loudness)、音の取り寄せ口 */
export interface Opened { desk: Desk; power: Float32Array; sounds: Sounds }

const AHEAD = 8;                        // 先に読んでおく長さ (秒)
const KEEP = 9;                         // 覚えておくコマの数 (2 秒のコマで、1 つ 10 MB ほど)
const SOFT = 0.02;                      // つまみの動きをならす時間 (秒)。急に変えると、プツッと鳴る
const FADE = 0.01;                      // 鳴り始めと止まるときに、音量を移す時間 (秒)
const GUARD = 0.95 * 0.6;               // 山を抑える部品が、自分で足してしまう大きさ (dB。Web Audio の決まり)

/** 届いた整数の音 → トラックごとの音 (左・右、次のトラックの左・右…の順) */
export function unpack(ctx: BaseAudioContext, desk: Desk, data: ArrayBuffer, tracks: number): AudioBuffer[] {
    const whole = new Int16Array(data), n = whole.length / tracks / 2, times = desk.scale / 32768;
    return Array.from({ length: tracks }, (_, k) => {
        const buffer = ctx.createBuffer(2, Math.max(1, n), desk.rate);
        for (const side of [0, 1]) {
            const to = buffer.getChannelData(side), from = (2 * k + side) * n;
            for (let i = 0; i < n; i++) to[i] = whole[from + i] * times;
        }
        return buffer;
    });
}

/** 音の通り道: トラックごとの倍率 → 全体の倍率 → −1 dB を超える山だけを抑える → 開け閉め → 出口。仕上げと比べる検査でも、同じものを使う */
export function wire(ctx: BaseAudioContext, keys: string[]) {
    const whole = ctx.createGain(), guard = ctx.createDynamicsCompressor(), even = ctx.createGain(), door = ctx.createGain();
    guard.threshold.value = -1;
    guard.knee.value = 0;
    guard.ratio.value = 20;
    guard.attack.value = 0.001;
    guard.release.value = 0.12;
    even.gain.value = 10 ** (-GUARD / 20);
    whole.connect(guard);
    guard.connect(even);
    even.connect(door);
    door.connect(ctx.destination);
    const gates: Record<string, GainNode> = {};
    for (const key of keys) {
        gates[key] = ctx.createGain();
        gates[key].connect(whole);
    }
    return { gates, whole, door };
}

/** 倍率の折れ線を予約する。zero = 曲の頭に当たる時刻、at = いまの位置 */
export function ride(param: AudioParam, line: Line, zero: number, at: number): void {
    line.t.forEach((t, k) => { if (t > at) param.linearRampToValueAtTime(line.y[k], zero + t); });
}

/** 差しかえた行が鳴る時間 (前後の、移るあいだを含む) */
export function spanOf(desk: Desk, line: string): [number, number] {
    const k = desk.blocks.findIndex(b => b.id === line);
    return [k ? desk.edges[k - 1][0] : 0, k < desk.edges.length ? desk.edges[k][1] : desk.seconds];
}

/** トラックごとの音を、つまみを動かしながら、続けて鳴らす。 */
export class DeskPlayer {
    playing = false;
    waiting = false;                                                       // 音が届くのを待っている
    loop: [number, number] | null = null;
    onChange: () => void = () => undefined;                                // 鳴り始めた・止まった
    onError: (e: unknown) => void = () => undefined;

    private ctx: AudioContext | null = null;
    private path: ReturnType<typeof wire> | null = null;
    private lines: Record<string, Line> = {};
    private other: Record<string, string> = {};                            // 差しかえた行
    private level = 1;
    private zero = 0;                                                      // 曲の頭に当たる、ctx の時刻
    private at = 0;                                                        // 止まっているときの位置
    private turn = 0;                                                      // 鳴らし直すたびに増やす。前の回に頼んだ音が、あとから届いても使わない
    private placed = new Set<string>();
    private sources: AudioBufferSourceNode[] = [];
    private chunks = new Map<number, Promise<AudioBuffer[]>>();
    private takes = new Map<string, Promise<AudioBuffer[]>>();
    private timer = 0;

    constructor(private desk: Desk, private power: Float32Array, private sounds: Sounds) {}

    get position(): number {
        if (!this.playing || !this.ctx) return this.at;
        return Math.min(this.desk.seconds, Math.max(this.at, this.ctx.currentTime - this.zero));
    }

    /** 動かした内容を、鳴らしたまま反映する */
    set(moves: Moves, solo: ReadonlySet<string>): void {
        const other = swapped(this.desk, moves), changed = JSON.stringify(other) !== JSON.stringify(this.other);
        this.lines = playLines(this.desk, moves, solo);
        this.level = makeup(this.desk, this.power, moves);
        this.other = other;
        if (!this.ctx || !this.path) return;
        if (this.playing && changed) void this.play(this.loop ? this.loop[0] : this.position);       // 候補を替えたら、鳴らし直す。繰り返しているときは、その行の頭から
        else this.automate();
    }

    async play(from = this.at): Promise<void> {
        const turn = ++this.turn, { desk } = this;
        this.silence();
        this.at = from >= desk.seconds - 0.05 ? 0 : Math.max(0, from);
        this.waiting = true;
        this.onChange();
        try {
            if (!this.ctx) {
                this.ctx = new AudioContext({ sampleRate: desk.rate });
                this.path = wire(this.ctx, [...desk.tracks.map(t => t.key), TAKE]);
            }
            const first = Math.floor(this.at / desk.chunk), last = Math.floor((desk.frames - 1) / desk.rate / desk.chunk);
            await Promise.all([this.ctx.resume(), this.chunk(first), this.chunk(Math.min(last, first + 1)),
                ...Object.keys(this.other).filter(line => { const [a, b] = spanOf(desk, line); return a < this.at + desk.chunk && b > this.at; }).map(line => this.take(line))]);
            if (turn !== this.turn) return;
            this.at = Math.round(this.at * desk.rate) / desk.rate;
            this.zero = (Math.ceil(this.ctx.currentTime * desk.rate) + Math.round(0.06 * desk.rate)) / desk.rate - this.at;       // 1 サンプルの途中から始めると、高い音が鈍る
            this.path!.door.gain.setValueAtTime(0, this.zero + this.at);
            this.path!.door.gain.linearRampToValueAtTime(1, this.zero + this.at + FADE);
            this.playing = true;
            this.automate();
            this.tick();
            this.timer = window.setInterval(() => this.tick(), 200);
        } catch (e) {
            if (turn === this.turn) this.onError(e);
        } finally {
            if (turn === this.turn) {
                this.waiting = false;
                this.onChange();
            }
        }
    }

    stop(): void {
        this.at = this.position;
        this.turn++;
        this.waiting = false;
        this.silence();
        this.onChange();
    }

    seek(to: number): void {
        const at = Math.min(this.desk.seconds, Math.max(0, to));
        if (this.playing || this.waiting) void this.play(at);
        else {
            this.at = at;
            this.onChange();
        }
    }

    close(): void {
        this.turn++;
        this.silence();
        this.chunks.clear();
        this.takes.clear();
        void this.ctx?.close();
        this.ctx = null;
    }

    /** 止める。いきなり切るとプツッと鳴るので、短く絞ってから */
    private silence(): void {
        window.clearInterval(this.timer);
        this.playing = false;
        this.placed.clear();
        if (!this.ctx || !this.path || !this.sources.length) return;
        const now = this.ctx.currentTime, { gain } = this.path.door, was = gain.value;
        gain.cancelScheduledValues(now);
        gain.setValueAtTime(was, now);
        gain.linearRampToValueAtTime(0, now + FADE);
        this.sources.forEach(source => source.stop(now + FADE + 0.01));
        this.sources = [];
    }

    /** いまの位置から先の倍率を予約し直す。いまの値からは、短くならして移る */
    private automate(): void {
        const { ctx, path } = this;
        if (!ctx || !path) return;
        const now = ctx.currentTime, at = this.playing ? now - this.zero : this.at;
        const move = (param: AudioParam, line: Line) => {
            const was = param.value;
            param.cancelScheduledValues(now);
            param.setValueAtTime(was, now);
            param.linearRampToValueAtTime(valueAt(line, at + SOFT), now + SOFT);
            if (this.playing) ride(param, line, this.zero, at + SOFT);
        };
        for (const [key, gate] of Object.entries(path.gates)) move(gate.gain, this.lines[key] ?? { t: [0], y: [0] });
        move(path.whole.gain, { t: [0], y: [this.level] });
    }

    /** 0.2 秒ごとに: 先の音を取り寄せて並べる・繰り返す・終わりで止める */
    private tick(): void {
        const { desk } = this, at = this.position, turn = this.turn;
        if (this.loop && at >= this.loop[1]) { void this.play(this.loop[0]); return; }
        if (at >= desk.seconds - 0.02) { this.stop(); this.at = 0; this.onChange(); return; }
        const until = Math.min(desk.seconds, at + AHEAD, this.loop ? this.loop[1] + 0.5 : Infinity);
        for (let k = Math.floor(at / desk.chunk); k * desk.chunk < until; k++) {
            this.once(`c${k}`, turn, () => this.chunk(k), k * desk.chunk, desk.tracks.map(t => t.key));
        }
        for (const line of Object.keys(this.other)) {
            const [a, b] = spanOf(desk, line);
            if (a < until && b > at) this.once(`t${line}`, turn, () => this.take(line), Math.floor(a * desk.rate + 0.5) / desk.rate, [TAKE]);
        }
        const here = Math.floor(at / desk.chunk);
        for (const k of this.chunks.keys()) if (this.chunks.size > KEEP && (k < here - 1 || k > here + AHEAD / desk.chunk + 1)) this.chunks.delete(k);
    }

    /** 音が届いたら、start (曲の中の秒) の所に並べる。もう過ぎていれば、いまの所から */
    private once(name: string, turn: number, load: () => Promise<AudioBuffer[]>, start: number, keys: string[]): void {
        if (this.placed.has(name)) return;
        this.placed.add(name);
        load().then(buffers => {
            const { ctx, path, desk } = this;
            if (turn !== this.turn || !ctx || !path) return;
            const late = Math.max(this.at - start, ctx.currentTime + 0.005 - this.zero - start, 0), skip = Math.ceil(late * desk.rate) / desk.rate;
            buffers.forEach((buffer, k) => {
                if (skip >= buffer.duration) return;
                const source = ctx.createBufferSource();
                source.buffer = buffer;
                source.connect(path.gates[keys[k]]);
                source.start(this.zero + start + skip, skip);
                source.onended = () => { source.disconnect(); this.sources = this.sources.filter(x => x !== source); };
                this.sources.push(source);
            });
        }).catch(e => {
            if (turn !== this.turn) return;
            this.stop();
            this.onError(e);
        });
    }

    private kept<K>(map: Map<K, Promise<AudioBuffer[]>>, key: K, ask: () => Promise<ArrayBuffer>, tracks: number): Promise<AudioBuffer[]> {
        let going = map.get(key);
        if (!going) {
            going = ask().then(data => unpack(this.ctx!, this.desk, data, tracks));
            map.set(key, going);
            going.catch(() => map.delete(key));                              // 届かなかったものは、次に頼み直す
        }
        return going;
    }

    private chunk(k: number): Promise<AudioBuffer[]> {
        return this.kept(this.chunks, k, () => this.sounds.chunk(k), this.desk.tracks.length);
    }

    private take(line: string): Promise<AudioBuffer[]> {
        const name = this.other[line];
        return this.kept(this.takes, `${line}/${name}`, () => this.sounds.take(line, name), 1);
    }
}
