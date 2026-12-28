"""曲の構成の読み取り (server/song_map.py) を、正解のわかる曲で測る。

    server/venv section_bench.py make [--only 0 3]    アプリの API (8100) に、構成の決まった曲を作らせる             GPU (1 曲 3〜6 分)
    server/venv section_bench.py split                歌を抜いて伴奏だけにする (歌付与で受け取るのは伴奏なので)      GPU
    server/venv section_bench.py words                抜いた歌を書き起こす (どの歌詞がどこで歌われたか)               GPU
    server/venv section_bench.py check [--only 12 13]  セクションの頭の小節が合っているか (12 以上が、規則を決めるのに使っていない曲)   CPU
      --lead       歌詞を、主旋律も見て置く (make_song.py と同じ。主旋律には、楽譜の旋律を使う)。区間の頭のほかに、行の頭も、実際に歌われた行と比べる
      --told       区間の頭は正解を教えて、行の分け方だけを見る
      --shake 8    主旋律の重みを無作為に ±40 % 揺らして 8 回置き直す。紙一重で決まっていないかを見る
      --speeds 0.6 0.75 1.25 1.4   同じ曲をこの倍率の速さで弾いても、同じ小節に置くか

ACE Music v1 Flash は、先に楽譜を書いてからその通りに演奏する。楽譜には「% chorus」のようにセクションの始まりが書いてあるので、
曲ごとに「何小節目から何が始まるか」の正解が手に入る。演奏の速さは楽譜から数 % ずれるため、小節の番号は和音で合わせる。
その曲自身の歌詞を歌付与と同じやり方で置いて、正しい小節から始まるかも見る (歌付与の出来を決めるのはこちら)。
楽譜のセクション名は歌詞の構成と違うことがあるので、どの歌詞がどこで歌われたかは書き起こしで決め、近くの区切りに合わせる。
出力: work/section_bench/<番号>/{score.abc, song.wav, instrumental.wav, words.json}
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
import urllib.request
import warnings
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "server"))

import numpy as np  # noqa: E402

WORK = HERE / "work" / "section_bench"
API = "http://localhost:8100"
# (曲の説明, 歌詞)。0〜11 は規則を決めるのに使った曲、12〜17 は決めた規則を確かめるためだけの曲
SONGS = [
    ("Bright J-pop, female vocal, acoustic guitar, electric bass, live drums with fills before each chorus, 128 BPM", "plain"),
    ("Energetic Japanese rock, male vocal, distorted electric guitars, punchy live drums, 160 BPM", "plain"),
    ("Emotional J-pop ballad, female vocal, piano, strings, soft drums that enter in the chorus, 76 BPM", "plain"),
    ("Japanese city pop, female vocal, funky slap bass, electric piano, brass, 108 BPM", "plain"),
    ("Anime opening theme, powerful female vocal, fast drums, synth, electric guitar, 172 BPM", "plain"),
    ("Chill R&B, soft male vocal, lo-fi drums, warm electric piano, 88 BPM", "plain"),
    ("Refreshing summer J-pop, female vocal, electric guitar, synth, dance drums, 124 BPM", "pre-chorus"),
    ("Acoustic folk pop, gentle male vocal, fingerpicked guitar, light percussion, harmonica, 96 BPM", "pre-chorus"),
    ("Fast Japanese electro rock, female vocal, synth lead, driving bass, tight drums, 180 BPM", "chorus first"),
    ("Melancholic J-pop with trap drums, male vocal, piano, deep bass, 140 BPM", "chorus first"),
    ("Warm graduation ballad, female vocal, piano, strings, full band in the chorus, 72 BPM", "long verse"),
    ("Retro Showa kayokyoku, female vocal, horns, strings, clean guitar, drums, 116 BPM", "long verse"),
    ("Dreamy J-pop with washed electric guitars, female vocal, synth pads, steady drums, 104 BPM", "pre-chorus"),
    ("Piano rock, male vocal, driving drums, electric bass, distorted guitar in the chorus, 150 BPM", "plain"),
    ("Future bass J-pop, bright female vocal, supersaw chords, punchy electronic drums, 145 BPM", "chorus first"),
    ("Jazz pop, smooth female vocal, upright bass, brushed drums, piano, muted trumpet, 92 BPM", "long verse"),
    ("Cheerful idol pop, female vocal, hand claps, synth brass, four-on-the-floor drums, 134 BPM", "pre-chorus"),
    ("Dramatic anime ballad, female vocal, piano, orchestra, full drums from the first chorus, 84 BPM", "plain"),
]
LYRICS = {"plain": """[Intro]

[Verse 1]
朝焼けの駅に 風が吹いて
小さな鞄を 抱きしめてる
伝えたいことは いくつもある
言葉にできずに 笑っていた

[Chorus]
遠くまで届け この歌声
雨上がりの空 虹を越えて
何度つまずいても 歩いていく
君がくれた夢を 離さないで

[Interlude]

[Verse 2]
夜更けの窓辺に 星が落ちて
手紙のインクが 少し滲む
思い出の中で 君が笑う
もう一度だけ 名前を呼ぶ

[Chorus]
遠くまで届け この歌声
雨上がりの空 虹を越えて
何度つまずいても 歩いていく
君がくれた夢を 離さないで

[Bridge]
止まった時計が 動き出して
新しい季節を 連れてくるよ

[Chorus]
遠くまで届け この歌声
雨上がりの空 虹を越えて
何度つまずいても 歩いていく
君がくれた夢を 離さないで

[Outro]
""", "pre-chorus": """[Intro]

[Verse 1]
放課後のチャイムが 鳴り終わる
誰もいない廊下を 走っていく
窓の向こうには 青い海
潮の匂いがした 気がしたんだ

[Pre-Chorus]
あと少しだけ 近づけたら
この距離さえも 飛び越えるのに

[Chorus]
夏のせいにして 手を伸ばして
ほどけた靴ひもも そのままで
まぶしい光の 真ん中で
君だけをずっと 見つめていた

[Interlude]

[Verse 2]
帰り道の空に 雲が浮かぶ
ぬるいサイダーを 分け合ってる
言いかけた言葉は 泡になって
のどの奥でそっと はじけたんだ

[Pre-Chorus]
あと少しだけ 勇気があれば
この沈黙も 歌になるのに

[Chorus]
夏のせいにして 手を伸ばして
ほどけた靴ひもも そのままで
まぶしい光の 真ん中で
君だけをずっと 見つめていた

[Guitar Solo]

[Chorus]
夏のせいにして 手を伸ばして
ほどけた靴ひもも そのままで
まぶしい光の 真ん中で
君だけをずっと 見つめていた

[Outro]
""", "chorus first": """[Chorus]
走れ夜明け前の 街を抜けて
赤い信号さえ 振り切って
壊れた羅針盤を 投げ捨てたら
僕らの地図は ここから始まる

[Interlude]

[Verse 1]
机の引き出しに 隠していた
書きかけの未来が 騒ぎ出す
大人になるほど 遠ざかった
あの日の約束を 覚えてるか

[Verse 2]
正しい答えなど どこにもない
間違いだらけでも 進むだけさ
錆びついた鍵を 握りしめて
閉ざされた扉を 蹴り飛ばした

[Chorus]
走れ夜明け前の 街を抜けて
赤い信号さえ 振り切って
壊れた羅針盤を 投げ捨てたら
僕らの地図は ここから始まる

[Bridge]
静まり返った 高架の下で
自分の鼓動が 聞こえてきた
怖くないよと 言い聞かせた
震える声でも かまわないさ

[Chorus]
走れ夜明け前の 街を抜けて
赤い信号さえ 振り切って
壊れた羅針盤を 投げ捨てたら
僕らの地図は ここから始まる

[Outro]
""", "long verse": """[Intro]

[Verse 1]
桜の並木を 歩きながら
初めて会った日を 思い出す
うつむいてばかり いた私に
おはようと声を かけてくれた
何気ない朝が 宝物で
くだらない話が 楽しくて
気づけばいつでも 隣にいた
それが当たり前だと 思ってた

[Chorus]
ありがとうを 何度言っても
この気持ちには 足りないけど
離れていても 忘れないよ
また会う日まで 笑っていて

[Interlude]

[Verse 2]
黒板に残る 落書きも
傷だらけの机も そのままで
静かな教室に 日が差して
みんなの声だけが 聞こえそう

[Chorus]
ありがとうを 何度言っても
この気持ちには 足りないけど
離れていても 忘れないよ
また会う日まで 笑っていて

[Chorus]
ありがとうを 何度言っても
この気持ちには 足りないけど
離れていても 忘れないよ
また会う日まで 笑っていて

[Outro]
"""}


def call(path: str, data: dict = None) -> dict:
    request = urllib.request.Request(API + path, data=json.dumps(data).encode() if data else None, headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request, timeout=60))


def make(numbers: List[int]) -> None:
    for k in numbers:
        home = WORK / str(k)
        if (home / "song.wav").exists():
            continue
        home.mkdir(parents=True, exist_ok=True)
        started = time.time()
        style, form = SONGS[k]
        task = call("/api/acemusic/generate", {"caption": style, "lyrics": LYRICS[form], "seed": 100 + k, "abc": True})["task_id"]
        while (state := call(f"/task/{task}")).get("status") not in ("completed", "failed", "cancelled", "error"):
            time.sleep(5)
        if state["status"] != "completed":
            print(k, state["status"], state.get("error"), flush=True)
            continue
        result = state["result"]
        made = ROOT / "outputs/acemusic" / Path(result["audio_url"]).parent.name
        score = [json.loads(line) for line in (made / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        (home / "score.abc").write_text([e["text"] for e in score if e.get("event") == "abc"][-1], encoding="utf-8")   # 書きかけから順に届く
        shutil.move(str(made / "music.wav"), home / "song.wav")
        shutil.rmtree(made)                                             # 画面の「前に作った曲」に残さない
        print(k, f"{time.time() - started:.0f}s", style[:50], flush=True)


def split() -> None:
    from gpu_lease_holder import BackendGpuLease, lease_paths
    from separation import split_song
    lease = BackendGpuLease(*lease_paths())
    if not lease.acquire("構成の読み取りの評価 (section_bench)"):
        raise SystemExit(f"GPU はほかの作業が使用中です: {lease.other_holder()}")
    try:
        for home in sorted(WORK.iterdir()):
            if (home / "song.wav").exists() and not (home / "instrumental.wav").exists():
                split_song(home / "song.wav", home / "stems")
                shutil.move(str(home / "stems/instrumental.wav"), home / "instrumental.wav")
                shutil.rmtree(home / "stems")
                print(home.name, "分離済み", flush=True)
    finally:
        lease.release()


def words() -> None:
    import librosa
    import soundfile as sf
    from gpu_lease_holder import BackendGpuLease, lease_paths
    from vocal_align import whisper_words
    lease = BackendGpuLease(*lease_paths())
    if not lease.acquire("構成の読み取りの評価 (section_bench)"):
        raise SystemExit(f"GPU はほかの作業が使用中です: {lease.other_holder()}")
    try:
        for home in sorted(WORK.iterdir()):
            if (home / "words.json").exists() or not (home / "instrumental.wav").exists():
                continue
            song, band = (librosa.load(home / f"{name}.wav", sr=44100)[0] for name in ("song", "instrumental"))
            n = min(len(song), len(band))
            sf.write(home / "voice.wav", song[:n] - band[:n], 44100)
            heard = whisper_words(home / "voice.wav")
            (home / "voice.wav").unlink()
            (home / "words.json").write_text(json.dumps([w.__dict__ for w in heard], ensure_ascii=False), encoding="utf-8")
            print(home.name, "".join(w.text for w in heard)[:60], flush=True)
    finally:
        lease.release()


def bars_in(line: str) -> List[str]:
    """1 行ぶんの楽譜 → 小節ごとの文字。まとめた休み (Z4) は 4 小節に開く。"""
    out: List[str] = []
    for piece in line.strip().strip("|").split("|"):
        rest = re.fullmatch(r'\s*((?:"[^"]*")*)\s*Z(\d*)\s*', piece)
        if rest:
            out += [rest.group(1)] + [""] * (int(rest.group(2) or 1) - 1)
        elif piece.strip():
            out.append(piece)
    return out


def read_score(text: str) -> Tuple[float, List[Tuple[str, int]], List[int], float]:
    """(テンポ, [(セクション, 始まりの小節)], 小節ごとの最初の和音の根音 (無ければ直前のもの), 1 小節の拍数)。"""
    names = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    voice, bars, sections = None, {}, []
    for line in map(str.strip, text.splitlines()):
        if line.startswith("%"):
            sections.append((line[1:].strip(), max(map(len, bars.values()), default=0)))
        elif re.match(r"V:\s*\w+\s*$", line):
            voice = line.split(":")[1].strip()
        elif voice and line and not re.match(r"[A-Za-z]:", line):
            bars.setdefault(voice, []).extend(bars_in(line))
    n = max(map(len, bars.values()))
    roots, last = [], -1
    for k in range(n):
        for content in bars.values():
            m = re.search(r'"([A-G])([#b]?)', content[k]) if k < len(content) else None
            if m:
                last = (names[m.group(1)] + {"#": 1, "b": -1, "": 0}[m.group(2)]) % 12
                break
        roots.append(last)
    top, bottom = map(int, re.search(r"^M:\s*(\d+)/(\d+)", text, re.M).groups())
    return float(re.search(r"Q:\s*1/4\s*=\s*([\d.]+)", text).group(1)), sections, roots, 4 * top / bottom


def align(song, roots: List[int], tempo: float, beats: float = 4.0) -> Tuple[Callable[[int], float], float, str]:
    """(楽譜の小節 → 読み取った小節, 和音の根音の一致率, 説明)。和音の根音がいちばん合うずれを、拍の単位で選ぶ。
    同じ曲でも、楽譜は 1 小節を 2 拍で書くことがあり、読み取りは半分の速さになることがあるので、換算して比べる。"""
    from music_key import FLAT, SHARP
    number = {name: i for table in (SHARP, FLAT) for i, name in enumerate(table)}
    heard = np.full(len(song.beats), -1)                                # 拍ごとの和音の根音
    for bar, a, b in zip(song.bars, song.heads, song.heads[1:]):
        heard[a:a + 2], heard[a + 2:b] = (number[name.rstrip("m")] for name in bar.chords)
    pace = min((0.5, 1.0, 2.0), key=lambda r: abs(np.log2(tempo / song.tempo / r)))
    size = beats / pace                                                 # 楽譜の 1 小節は、読み取った拍でいくつ分か
    best = (0, -1.0, -1.0)
    for start in range(-64, 65):
        spots = [(root, round(start + k * size)) for k, root in enumerate(roots) if root >= 0]
        pairs = [(root, at) for root, at in spots if 0 <= at < len(heard) and heard[at] >= 0]
        if len(pairs) > len(roots) // 2:
            rate = float(np.mean([root == heard[at] for root, at in pairs]))
            on_heads = float(np.isin([at for _, at in pairs], song.heads).mean())    # 同じ和音の中なら、小節の頭に合う方
            best = max(best, (start, rate, on_heads), key=lambda x: x[1] + 0.1 * x[2])

    def where(bar: float) -> float:
        got = song.bar_at(float(np.interp(best[0] + bar * size, np.arange(len(song.beats)), song.beats)))
        return round(got) if abs(got - round(got)) < 0.3 else got       # 拍の読み取りが 1 拍すべった曲もある

    return where, best[1], f"ずれ {best[0]:+d} 拍" + ("" if size == 4 else f"、楽譜の 1 小節 = {size:g} 拍")


def sung_lines(song, lyrics: str, heard: List[dict]) -> Dict[int, float]:
    """歌詞の行 (通し番号) ごとの、実際に歌い出した小節。聞き取れなかった行は入らない。"""
    from vocal_align import Word, lyric_lines, match_lines_global
    return {m.line: song.bar_at(m.start) for m in match_lines_global(lyric_lines(lyrics), [Word(**w) for w in heard])}


def lines_right(song, blocks, placed, sung: Dict[int, float], lead) -> Tuple[int, int]:
    """(頭の合った行, 比べた行)。歌われたのより 0.6 小節早い所から 1.1 小節遅い所までを合ったとみる (弱起の行は、小節の頭より早く歌い出す)。
    主旋律が鳴っていない所で歌われた行は、なぞる歌では置けないので比べない。"""
    notes, at, late = np.array([song.bar_at(a) for a, _, _ in lead]), 0, []
    for block, p in zip(blocks, placed):
        for k in range(len(block.lines)):
            began = sung.get(at + k, -9.0)
            if began >= -0.5 and np.sum((notes > began - 0.5) & (notes < began + 2)) >= 2:
                late.append(p.bar + p.line(k, len(block.lines))[0] - began)
        at += len(block.lines)
    return sum(1 for x in late if -0.6 <= x <= 1.1), len(late)


def sung_at(song, sections: List[Tuple[str, float]], lyrics: str, heard: List[dict]) -> List[Optional[float]]:
    """歌詞のセクションごとの、実際に始まった小節。楽譜の区切りのうち、歌い出しにいちばん近いもの。区切りが近くに無いか、
    音源の始まりより前 (小節の途中から録音が始まる曲) なら None。
    歌い出しは、小節の頭より 1 小節近く早いこと (弱起) が多い。"""
    from map_check import blocks_of
    lines, blocks, at, starts = sung_lines(song, lyrics, heard), blocks_of(lyrics), 0, []
    for b in blocks:
        found = [(k, lines[at + k]) for k in range(len(b.lines)) if at + k in lines]
        steps = [(q - p) / (j - i) for (i, p), (j, q) in zip(found, found[1:])]
        first = None
        if found and (found[0][0] == 0 or steps):                       # 1 行目が聞き取れなければ、行の間隔からさかのぼる
            first = found[0][1] - found[0][0] * (float(np.median(steps)) if steps else 0.0)
        near = [bar for _, bar in sections if first is not None and bar >= 0 and -0.8 <= bar - first <= 1.6]
        starts.append(min(near, key=lambda bar: abs(bar - first - 0.4)) if near else None)
        at += len(b.lines)
    return starts


def tune_of(song, text: str, place_of: Callable[[int], float], beats: float) -> List[Tuple[float, float, int]]:
    """楽譜の旋律 → [(始まり秒, 終わり秒, 高さ)]。歌付与で受け取る、主旋律を弾いている伴奏の代わり。歌の休みには、伴奏の旋律。"""
    from flash_lm import read_voice
    unit, key = round(4 * beats), re.search(r"^K:\s*(\S+)", text, re.M).group(1)
    sung, played = (read_voice(text, voice, key, unit) for voice in ("Vocal", "Ins"))
    busy = {u for at, length, _ in sung for u in range(at, at + length)}
    out = []
    for at, length, pitch in sorted(sung + [n for n in played if busy.isdisjoint(range(n[0], n[0] + n[1]))]):
        a, b = (place_of(u // unit) + u % unit / unit * (place_of(u // unit + 1) - place_of(u // unit)) for u in (at, at + length))
        if a >= 0 and b <= len(song.bars):
            out.append((song.time(a), song.time(b), pitch))
    return out


def lyrics_put(song, sections: List[Tuple[str, float]], lyrics: str, heard: List[dict], lead=None, told: bool = False) -> Tuple[List[Tuple[str, int, Optional[float]]], Tuple[int, int]]:
    """歌付与と同じやり方で歌詞を置く。返すのは ([(セクション, 置いた小節, 正解の小節)], (頭の合った行, 比べた行))。1 つも置けなければ、置いた小節は -99。"""
    import song_map as sm
    from map_check import blocks_of
    blocks, answers = blocks_of(lyrics), sung_at(song, sections, lyrics, heard)
    if told:
        for block, right in zip(blocks, answers):
            block.at = int(right) if right is not None and right >= 0 else None
    found = sm.place(song, blocks, lead=lead)
    return ([(b.label, found[0][i].bar if found else -99, right) for i, (b, right) in enumerate(zip(blocks, answers))],
            lines_right(song, blocks, found[0], sung_lines(song, lyrics, heard), lead) if found and lead else (0, 0))


def shaken(song, blocks, lead, rng) -> List[int]:
    """主旋律の重みを、それぞれ無作為に 0.7〜1.4 倍して置いた小節。"""
    import song_map as sm
    kept = {name: getattr(sm, name) for name in ("TUNE", "HOLD", "FEW", "JOIN")}
    try:
        for name, value in kept.items():
            setattr(sm, name, value * float(np.exp(rng.uniform(-0.35, 0.35))))
        found = sm.place(song, blocks, lead=lead)
        return [p.bar for p in found[0]] if found else [-99] * len(blocks)
    finally:
        for name, value in kept.items():
            setattr(sm, name, value)


def played_at(song, blocks, lead, rate: float) -> List[int]:
    """同じ曲を rate 倍の速さで弾いたときに置く小節。音は作り直さず、地図と主旋律の時刻を縮める。"""
    from dataclasses import replace
    import song_map as sm
    bars = [replace(b, start=b.start / rate, end=b.end / rate) for b in song.bars]
    quick = replace(song, duration=song.duration / rate, tempo=song.tempo * rate, beats=song.beats / rate, bars=bars)
    found = sm.place(quick, blocks, lead=lead and [(a / rate, b / rate, p) for a, b, p in lead])
    return [p.bar for p in found[0]] if found else [-99] * len(blocks)


def check(full: bool, file: str, only: Optional[List[int]] = None, use_lead: bool = False, shake: int = 0, speeds: Sequence[float] = (), told: bool = False) -> Dict[str, float]:
    import song_map as sm
    from map_check import blocks_of
    total = {"合": 0, "1 小節ずれ": 0, "見えない": 0, "歌詞の場所が合った": 0, "歌詞の場所が違う": 0}
    rng = np.random.default_rng(7)
    for home in sorted(WORK.iterdir()):
        if not (home / "score.abc").exists() or not (home / file).exists() or (only and int(home.name) not in only):
            continue
        text, lyrics = (home / "score.abc").read_text(encoding="utf-8"), LYRICS[SONGS[int(home.name)][1]]
        tempo, sections, roots, beats = read_score(text)
        song = sm.analyze_file(home / file)
        if song is None:
            print(home.name, "読み取れない")
            continue
        place_of, rate, how = align(song, roots, tempo, beats)
        sections = [(name, place_of(bar)) for name, bar in sections]
        novelty = np.array([b.novelty for b in song.bars])
        found = {s.bar for s in sm.sections(song)}
        print(f"\n{home.name}: 楽譜 {tempo:.0f} BPM {len(roots)} 小節 / 読み取り {song.tempo:.1f} BPM {len(song.bars)} 小節, 確かさ {song.confidence:.2f}, {how} (和音の一致 {rate:.0%})")
        for name, bar in sections:
            k = int(bar)
            if not 2 <= k < len(novelty) - 1 or k != bar:
                continue
            near = novelty[k - 1:k + 2]
            result = "見えない" if near.max() < 0.25 else "合" if near[1] == near.max() else "1 小節ずれ"
            total[result] += 1
            if full or result == "1 小節ずれ":
                print(f"   {name:10s} {k:3d} 小節目 {song.time(k):6.1f}s  前後の値 {near.round(2)} {result}{'' if k in found else '  (区切りには選ばれず)'}")
        lead = tune_of(song, text, place_of, beats) if use_lead else None
        put, (hit, lines) = lyrics_put(song, sections, lyrics, json.loads((home / "words.json").read_text(encoding="utf-8")), lead, told)
        if lines:
            total["行の頭が合った"], total["比べた行"] = total.get("行の頭が合った", 0) + hit, total.get("比べた行", 0) + lines
        for _ in range(shake):
            again = shaken(song, blocks_of(lyrics), lead, rng)
            total["揺らしても合った (平均)"] = total.get("揺らしても合った (平均)", 0) + sum(bar == right for bar, (_, _, right) in zip(again, put)) / shake
        for rate in speeds:
            name = f"{rate:g} 倍の速さでも合った"
            total[name] = total.get(name, 0) + sum(bar == right for bar, (_, _, right) in zip(played_at(song, blocks_of(lyrics), lead, rate), put))
        for label, bar, right in put:
            if right is not None:
                total["歌詞の場所が合った" if bar == right else "歌詞の場所が違う"] += 1
        print("   歌詞の場所 (置いた小節/正解):", " ".join(
            f"{label} {bar}/{'?' if right is None else f'{right:g}'}{'' if right is None or bar == right else '×'}" for label, bar, right in put), f" 行の頭 {hit}/{lines}" if lines else "")
    print("\n合計", {name: round(count, 1) for name, count in total.items()})
    return total


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["make", "split", "words", "check"])
    ap.add_argument("--only", nargs="+", type=int)
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--file", default="instrumental.wav")
    ap.add_argument("--lead", action="store_true")
    ap.add_argument("--told", action="store_true")
    ap.add_argument("--shake", type=int, default=0)
    ap.add_argument("--speeds", type=float, nargs="*", default=[], help="同じ曲をこの倍率の速さで弾いても、同じ小節に置くか (例: 0.6 0.75 1.25 1.4)")
    a = ap.parse_args()
    if a.step == "make":
        make(a.only if a.only is not None else list(range(len(SONGS))))
    elif a.step in ("split", "words"):
        globals()[a.step]()
    else:
        check(a.full, a.file, a.only, a.lead or a.told or a.shake > 0, a.shake, a.speeds, a.told)


if __name__ == "__main__":
    main()
