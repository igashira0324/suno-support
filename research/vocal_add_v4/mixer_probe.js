/**
 * ミキサーの音の確かめ。画面で鳴らすときと同じ部品 (src/features/song-vocal/mixer/player.ts) で、鳴らさずに音を作り、できあがりの WAV と比べる。
 * 計算の式は test_mix_desk.py が見張っているので、これを使うのは、音の通り道や、並べ方を直したとき。アプリを開いたブラウザの、開発者ツールで:
 *
 *   const probe = await import('/research/vocal_add_v4/mixer_probe.js');
 *   await probe.check('sv_…', { version: 6, chorus: true, singer: 'pro', band: '' }, 60, 8);        // 1:00 から 8 秒ぶん
 *
 * diff = 差の大きさ (dB。動かしていない曲なら −50 より小さい)、size = 大きさの差 (dB)、like = 波形の似かた (1 なら同じ)
 */
import { API_BASE_URL } from '/src/api/client.ts';
import { songVocalApi } from '/src/features/song-vocal/api.ts';
import { makeup, playLines, swapped, TAKE, valueAt } from '/src/features/song-vocal/mixer/moves.ts';
import { ride, spanOf, unpack, wire } from '/src/features/song-vocal/mixer/player.ts';

/** 画面と同じ部品で、from 秒から seconds 秒ぶんを作る。山を抑える部品は通さない (仕上げには無く、0.006 秒遅れるので) */
export async function preview({ desk, power, sounds }, moves, from, seconds) {
    const ctx = new OfflineAudioContext(2, Math.round(seconds * desk.rate), desk.rate), path = wire(ctx, [...desk.tracks.map(t => t.key), TAKE]);
    path.whole.disconnect();
    path.whole.connect(ctx.destination);
    path.whole.gain.value = makeup(desk, power, moves);
    const lines = playLines(desk, moves, new Set()), other = swapped(desk, moves);
    for (const [key, gate] of Object.entries(path.gates)) {
        gate.gain.setValueAtTime(valueAt(lines[key], from), 0);
        ride(gate.gain, lines[key], -from, from);
    }
    const place = (buffers, keys, start) => buffers.forEach((buffer, k) => {
        const skip = Math.max(0, from - start), source = ctx.createBufferSource();
        if (skip >= buffer.duration) return;
        source.buffer = buffer;
        source.connect(path.gates[keys[k]]);
        source.start(start + skip - from, skip);
    });
    for (let k = Math.floor(from / desk.chunk); k * desk.chunk < from + seconds; k++) {
        place(unpack(ctx, desk, await sounds.chunk(k), desk.tracks.length), desk.tracks.map(t => t.key), k * desk.chunk);
    }
    for (const line of Object.keys(other)) {
        const [a, b] = spanOf(desk, line);
        if (a < from + seconds && b > from) place(unpack(ctx, desk, await sounds.take(line, other[line]), 1), [TAKE], Math.floor(a * desk.rate + 0.5) / desk.rate);
    }
    return ctx.startRendering();
}

/** b は a と、どれだけ違うか */
export function compare(a, b) {
    let d = 0, s = 0, x = 0, y = 0;
    for (let i = 0; i < Math.min(a.length, b.length); i++) { d += (a[i] - b[i]) ** 2; s += a[i] ** 2; x += a[i] * b[i]; y += b[i] ** 2; }
    return { diff: +(10 * Math.log10(d / s)).toFixed(1), size: +(10 * Math.log10(y / s)).toFixed(2), like: +(x / Math.sqrt(s * y)).toFixed(5) };
}

/** 仕上げてある内容のまま鳴らした音と、できあがりの WAV を比べる (左・右) */
export async function check(song, kind, from, seconds) {
    const opened = await songVocalApi.desk(song, kind), { desk } = opened;
    const songs = await songVocalApi.songs(), made = songs.find(s => s.song === song).versions.find(v => v.version === kind.version && v.chorus === kind.chorus && v.singer === kind.singer && !v.band);
    const wav = await (await fetch(`${API_BASE_URL}${made.mix.wav_url}`, { cache: 'reload' })).arrayBuffer();
    const done = await new OfflineAudioContext(2, desk.rate, desk.rate).decodeAudioData(wav), heard = await preview(opened, desk.moves, from, seconds), at = Math.round(from * desk.rate);
    return [0, 1].map(side => compare(done.getChannelData(side).subarray(at, at + heard.length), heard.getChannelData(side)));
}
