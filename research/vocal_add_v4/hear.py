"""新しい伴奏を読む。主旋律をなぞる楽譜 (follow_lead.py) が使う材料を、曲ごとに作る。

    server/venv hear.py <曲> split     6 つの楽器に分ける (GPU、1 分)              → work/<曲>/_stems/{piano,guitar,other,vocals,bass,drums}.wav
    server/venv hear.py <曲> read      主旋律を採譜する (SheetSage2、GPU、1 分)     → work/<曲>/_lead/sheetsage/
    server/venv hear.py <曲> choose    主旋律を弾いている楽器・打鍵のずれ・歌う高さを決める (CPU、1 分) → work/<曲>/_lead/song.json
    server/venv hear.py <曲> map       フレーズごとの小節・音の数。歌詞を書くとき、字数を直すときの目安
    server/venv hear.py <曲> where --lyrics 歌詞.txt     その歌詞を、どこで歌うか。文字の数が合わない行 (CPU、20 秒)。アプリの「歌う位置を確かめる」と同じもの
    server/venv hear.py <曲> split read map --instrumental input/曲.mp3     歌詞がまだ無い、新しい曲を見る。あとは make_song.py に同じ伴奏と歌詞を渡す

曲のファイルは v3 の work/cs_<曲>/source.json の instrumental。分けた音と採譜は、伴奏の中身ごとに work/_heard/ にも残す。
歌詞だけを直した曲 (アプリでは別の名前になる) や、始める前の位置の確かめでも、同じ伴奏なら使い回す。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = HERE.parent / "vocal_add_v3"
if __name__ == "__main__":                        # アプリ (song_vocal_service.py) が読み込むときは、アプリの設定を変えない
    warnings.filterwarnings("ignore")
    sys.path[:0] = [str(HERE), str(V3), str(ROOT / "server")]
STEMS = ("piano", "guitar", "other", "vocals", "bass", "drums")
LEAD = "melody_full.lab"                          # 採譜のうち、主旋律 (読むのは server/lead_melody.py)
FROM = "from.txt"                                 # どの伴奏から作ったものか (中身の指紋)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def instrumental_of(task: str) -> Path:
    folder = V3 / "work" / f"cs_{task}"
    return Path(read(next(p for p in (folder / "source.json", folder / "plan.json") if p.exists()))["instrumental"])


def lead_folder(task: str) -> Path:
    path = HERE / "work" / task / "_lead"
    path.mkdir(parents=True, exist_ok=True)
    return path


def shelf(audio: Path) -> Path:
    """同じ伴奏から作ったものの置き場所。名前でなく、中身で決まる。"""
    return HERE / "work" / "_heard" / hashlib.sha1(audio.read_bytes()).hexdigest()[:16]


def replaced(into: Path, audio: Path) -> bool:
    """into に借りてあるのは、別の伴奏のもの。同じ名前のまま、伴奏のファイルを差し替えたとき。"""
    mark = into / FROM
    return mark.exists() and mark.read_text(encoding="utf-8") != shelf(audio).name


def lend(kept: Path, into: Path) -> None:
    """kept (shelf の中) のファイルを into にも置く。同じドライブならハードリンクなので、場所を取らない。前に別の伴奏から借りたものは、片付ける。"""
    owner, mark = kept.parent.name, into / FROM
    if mark.exists() and mark.read_text(encoding="utf-8") != owner:
        shutil.rmtree(into)
    into.mkdir(parents=True, exist_ok=True)
    mark.write_text(owner, encoding="utf-8")
    for path in kept.iterdir():
        if path.is_file() and not (into / path.name).exists():
            try:
                os.link(path, into / path.name)
            except OSError:
                shutil.copyfile(path, into / path.name)


def split(task: str) -> None:
    into, audio = HERE / "work" / task / "_stems", instrumental_of(task)
    if all((into / f"{s}.wav").exists() for s in STEMS) and not replaced(into, audio):
        print("分けた音は、もうあります")
        return
    out = shelf(audio) / "stems"
    if not all((out / f"{s}.wav").exists() for s in STEMS):
        separate(audio, out)
    lend(out, into)


def heard(task: str, what: str) -> bool:
    """前に分けた音 (split)・採譜 (read) が残っていて、GPU を使わずに済むか。"""
    audio = instrumental_of(task)
    return lead_heard(audio).exists() if what == "read" else all((shelf(audio) / "stems" / f"{s}.wav").exists() for s in STEMS)


def separate(audio: Path, out: Path) -> None:
    from audio_separator.separator import Separator
    from core.config import settings
    from gpu_turn import Lease
    part = out / "part"
    part.mkdir(parents=True, exist_ok=True)
    began = time.time()
    with Lease():
        where = {"model_file_dir": str(settings.separator_model_dir)} if settings.separator_model_dir else {}
        tool = Separator(output_dir=str(part), output_format="wav", use_autocast=True, log_level=30, **where)
        tool.load_model(model_filename="htdemucs_6s.yaml")
        tool.separate(str(audio))
    for path in part.glob("*.wav"):
        path.replace(out / (path.name.rsplit("_(", 1)[1].split(")")[0].lower() + ".wav"))
    shutil.rmtree(part, ignore_errors=True)
    missing = [s for s in STEMS if not (out / f"{s}.wav").exists()]
    if missing:
        raise SystemExit(f"分けられなかった音があります: {missing}")
    print(f"6 つの楽器に分けました ({time.time() - began:.0f} 秒)")


def transcribe(task: str) -> None:
    from lead_melody import notices
    into, audio = lead_folder(task) / "sheetsage", instrumental_of(task)
    if (into / LEAD).exists() and not replaced(into, audio):
        print("採譜は、もうあります")
    else:
        lend(lead_of_audio(audio).parent, into)
    if notices(into):
        print("★ " + notices(into), flush=True)


def lead_heard(audio: Path) -> Path:
    """その伴奏の採譜の置き場所 (まだ無いこともある)。"""
    return shelf(audio) / "sheetsage" / LEAD


def lead_of_audio(audio: Path, turn=None) -> Path:
    """伴奏の主旋律を採譜する。前にしてあれば、それを返す。turn = GPU を使うあいだ入る with の中身 (省くと、ここで順番を待つ)"""
    made = lead_heard(audio)
    if made.exists():
        return made
    if turn is None:
        from gpu_turn import Lease
        turn = Lease()
    kit, began, into = ROOT / "yue2", time.time(), made.parent.with_name(f"part_{os.getpid()}_{time.time_ns()}")
    into.parent.mkdir(parents=True, exist_ok=True)
    command = [str(kit / ".venv-sheetsage2" / "Scripts" / "python.exe"), str(ROOT / "scripts" / "yue2_transcribe.py"), str(audio),
               "--model", str(kit / "models" / "SheetSage2"), "--base-model", str(kit / "models" / "MERT-v2-FullSong"), "--output", str(into), "--melody-only",
               "--max-seconds", "600"]
    with turn:
        done = subprocess.run(command, cwd=str(kit / "models" / "SheetSage2"), capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "HF_HOME": str(kit / ".hf-cache"), "HF_HUB_OFFLINE": "1"})
    if not (into / LEAD).exists():
        shutil.rmtree(into, ignore_errors=True)
        raise SystemExit("採譜できませんでした:\n" + (done.stdout + done.stderr)[-1500:])
    if made.exists():                                                         # 待っているあいだに、ほかの作業が作っていた
        shutil.rmtree(into, ignore_errors=True)
    else:
        shutil.rmtree(made.parent, ignore_errors=True)
        into.rename(made.parent)
    rows = [r for r in made.read_text(encoding="utf-8").splitlines() if r.strip()]
    print(f"主旋律を採譜しました: {len(rows)} 音 ({time.time() - began:.0f} 秒)")
    return made


def torn(audio: Path, runs: list):
    """同じ高さの短い音の続きで、音と音のあいだがどれだけ途切れているか (dB、まん中の値)。runs = lead_melody.tick_runs。測れる所が 30 に足りなければ None。

    打ち直した音は、次の音の手前で一度弱くなる。のばした 1 つの音を採譜が細切れに読んだだけなら、そこに切れ目は無い。
    キックのたびに全体が引っ込む曲でも、拍の頭で下がって戻るだけなので、両側より低い谷にはならない。分けた楽器の音でなく、伴奏そのもので測る (歌を作る前は、まだ分けていない)。"""
    import librosa
    import numpy as np
    sr, hop, size = 22050, 128, 1024
    power = np.abs(librosa.stft(librosa.load(str(audio), sr=sr, mono=True)[0], n_fft=size, hop_length=hop)) ** 2
    level, found = {}, []
    for pitch, notes in runs:
        if pitch not in level:
            tones = [round(float(librosa.midi_to_hz(pitch)) * h * size / sr) for h in (1, 2, 3, 4)]
            level[pitch] = 10 * np.log10(sum(power[k - 1:k + 2].sum(0) for k in tones if 0 < k < 420) + 1e-9)
        for (_, end), (start, _) in zip(notes, notes[1:]):
            near = lambda a, b: level[pitch][round((start + a) * sr / hop):round((start + b) * sr / hop)]  # noqa: E731, B023
            if start > 0.1 and start - end < 0.05 and len(near(0.07, 0.11)) > 4:       # 採譜で、あいだを空けずに続く音だけ (長い音にまとめる所と同じ)
                found.append(min(near(-0.09, -0.05).mean(), near(0.07, 0.11).mean()) - near(-0.04, 0.06).min())
    return float(np.median(found)) if len(found) >= 30 else None


def carriers(task: str, lead: list) -> dict:
    """主旋律を弾いている楽器を探す。返すのは {名前: (波形, 主旋律の音のうち、その楽器が本当に弾き始めた割合)}。3 つの楽器を足した音も候補に入れる。

    弾き始めた = その高さが 6 dB 以上立ち上がり、主旋律の音域でいちばん強い音との差が 6 dB 以内。ほとんど鳴っていない楽器 (−45 dB 未満) は、残り響きを数えてしまうので外す。"""
    import librosa
    import numpy as np
    import piano_level
    pitch, length, at = np.array([p for *_, p in lead]), np.array([b - a for a, b, _ in lead]), np.array([a for a, *_ in lead])
    low, high = int(pitch.min()), int(pitch.max())
    load = lambda s: librosa.load(str(HERE / "work" / task / "_stems" / f"{s}.wav"), sr=piano_level.SR, mono=True)[0]  # noqa: E731
    waves = {s: load(s) for s in ("piano", "guitar", "other")}
    waves["piano+guitar+other"] = sum(waves.values())
    waves["vocals"] = load("vocals")                                                       # コーラスや、声に似た楽器が主旋律の曲
    out = {}
    for name, y in waves.items():
        if 20 * np.log10(np.sqrt((y ** 2).mean()) + 1e-9) < -45:
            continue
        level, rise = piano_level.measure(y, at, low - 2, high + 5)
        k, q = np.arange(len(lead)), pitch - (low - 2)
        good = (rise[k, q] >= 6) & (level[k, q] >= level[:, 2:].max(1) - 6)
        out[name] = (y, float(np.average(good, weights=length)))
    return out


def strike_gap(y, sr: int, lead: list, grid) -> list:
    """主旋律の音が実際に鳴り始めた時刻 − 拍の時刻 (秒)。はっきり立ち上がった音だけ。"""
    import librosa
    import numpy as np
    from follow_lead import EARLY
    hop, size = 64, 1024
    power = np.abs(librosa.stft(y, n_fft=size, hop_length=hop))
    freq, out = librosa.fft_frequencies(sr=sr, n_fft=size), []
    for a, _, p in lead:
        u = grid.index(a + EARLY)
        if u not in grid.known:
            continue
        k, i = np.abs(freq - librosa.midi_to_hz(p)).argsort()[:3], int((grid.known[u] - 0.09) * sr / hop)
        if i < 0 or i + int(0.18 * sr / hop) > power.shape[1]:
            continue
        e = np.log(power[k, i:i + int(0.18 * sr / hop)].sum(0) + 1e-3)
        d = e[6:] - e[:-6]
        if d.max() > 1.2:
            out.append((i + int(d.argmax()) + 3) * hop / sr - grid.known[u])
    return out


def choose(task: str, dry: bool = False) -> None:
    import numpy as np
    import soundfile as sf
    import piano_level
    from follow_lead import Grid, lead_of
    from lead_notes import notes_of
    began, plan = time.time(), read(V3 / "work" / f"cs_{task}" / "plan.json")
    lead = [n for n in lead_of(task, checked=False) if any(s["start"] - 2.0 <= n[0] < s["end"] for s in plan["sections"])]
    if len(lead) < 10:
        raise SystemExit("歌う所に、主旋律がほとんど見つかりません。歌う位置を変えるか、旋律のある曲を選んでください")
    found = carriers(task, lead)
    name = max(found, key=lambda s: found[s][1] - (0.04 if "+" in s else 0.0))                  # 同じくらいなら、1 つの楽器のほうが濁りが少ない
    y, share = found[name]
    stem = HERE / "work" / task / "_stems" / ("lead.wav" if "+" in name else f"{name}.wav")
    if "+" in name:
        sf.write(str(stem), y, piano_level.SR, subtype="PCM_24")
    gaps = strike_gap(y, piano_level.SR, lead, Grid(plan))
    late = float(np.clip(np.median(gaps), -0.05, 0.03)) if len(gaps) >= 20 else 0.0
    pitch, length = np.array([p for *_, p in lead]), np.array([b - a for a, b, _ in lead])
    order = np.argsort(pitch)
    at = np.cumsum(length[order]) / length.sum()
    low, high = (int(pitch[order][np.searchsorted(at, q)]) for q in (0.01, 0.99))
    song = {"stem": str(stem), "instrument": name, "share": round(share, 2), "others": {k: round(v[1], 2) for k, v in found.items()},
            "late": round(late, 3), "late_from": len(gaps), "band": [low, high + 3]}
    struck = [] if dry else notes_of(stem)
    if not dry:
        (lead_folder(task) / "piano_notes.json").write_text(json.dumps(struck), encoding="utf-8")
        (lead_folder(task) / "song.json").write_text(json.dumps(song, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"主旋律の楽器 {name} (採譜の音の {share:.0%} を実際に弾いている。{song['others']})、打鍵のずれ {1000 * late:+.0f} ms ({len(gaps)} 音)、高さ {low}〜{high}、打鍵の読み取り {len(struck)} 音 ({time.time() - began:.0f} 秒)")


def show_map(task: str) -> None:
    """2 小節ごとの主旋律: 音の数 (16 分の飾りはまとめる)、高さ、長い音。1 音に 1 文字がいちばん歌いやすい。長い音は割って、あと何文字かを乗せることもできる。"""
    import numpy as np
    import song_map as sm
    from follow_lead import NAMES, clock
    from lead_placement import CannotPlace, lead_in, melody
    from map_check import cached_map
    lead = lead_in(lead_folder(task) / "sheetsage" / LEAD)
    song = cached_map(str(instrumental_of(task)), V3 / "work" / f"map_{task}.pkl", lead=lead)
    fine = sm.finely(song, lead)
    unit = 60 / song.tempo / 4 / fine
    starts = np.array([b.start for b in song.bars])
    print(f"{song.duration:.0f} 秒、{song.tempo:.1f} BPM、{len(song.bars)} 小節、拍の確かさ {song.confidence:.2f}、調 {[(round(k.start), k.name) for k in song.keys]}")
    if song.told:
        pace = 60 * 32 / (song.beats[32:] - song.beats[:-32])
        print({"テンポ": f"途中でテンポが変わる曲 ({pace.min():.0f}〜{pace.max():.0f} BPM)", "裏拍": "裏拍の強い、速い曲"}[song.told] + " なので、伴奏から読んだ拍ではなく、採譜の拍と小節の頭を使います")
    if fine == 2:
        print(f"主旋律がほとんど 16 分なので、倍の速さ ({2 * song.tempo:.0f} BPM) の曲として歌います。下は 1 小節ごとで、長さも倍の速さの 16 分で数えます")
    for part in sm.sections(song):
        print(f"\n-- {part.part}: 小節 {part.bar + 1}〜{part.bar + part.bars}  {song.bars[part.bar].start:.1f} 秒から  音量 {part.level:+.1f} dB  和音 " + " ".join("/".join(dict.fromkeys(b.chords)) for b in song.bars[part.bar:part.bar + part.bars]))
        for bar in range(part.bar, part.bar + part.bars, 2 // fine):
            stop = song.bars[min(bar + 2 // fine, len(song.bars)) - 1].end
            row = []
            for a, b, p in lead:
                if starts[bar] - unit / 2 <= a < stop - unit / 2:
                    n = max(1, round((b - a) / unit))
                    if n == 1 and row and round((a - starts[bar]) / unit) % 2:
                        row[-1][1] += 1
                    else:
                        row.append([round((a - starts[bar]) / unit), n, p])
            split = sum(min(sm.HOLD, n // 4) for _, n, _ in row)
            print(f"  小節 {bar + 1:3d} {starts[bar]:6.1f} 秒  音 {len(row):2d} (〜{len(row) + split} 文字)  " + " ".join(f"{at}:{NAMES[p % 12]}{p // 12 - 1}{'' if n == 2 else f'×{n}'}" for at, n, p in row))
    try:
        parts = melody(song, lead)["parts"]
    except CannotPlace:
        return
    print("\nフレーズごとの音の数 (行の途中で旋律が切れる曲や、小節の前から入る曲では、この数に合わせて書く。1 行に 2 つ入れるなら、あいだに空白)")
    for part in parts:
        if part["phrases"]:
            print(f"  {clock(part['start'])}〜{clock(part['end'])}  " + "・".join(str(x["notes"]) for x in part["phrases"]) + "   始まり " + " ".join(f"{x['start']:.1f}" for x in part["phrases"]))


def show_where(task: str, lyrics: Path) -> None:
    from follow_lead import clock
    from lead_placement import CannotPlace, lead_in, preview
    from map_check import cached_map
    from routers.svs import svs_service
    heard = lead_folder(task) / "sheetsage" / LEAD
    if not heard.exists():
        raise SystemExit(f"主旋律をまだ読んでいません。先に hear.py {task} read を実行してください")
    svs_service.voice._load_dictionary()
    lead = lead_in(heard)
    song = cached_map(str(instrumental_of(task)), V3 / "work" / f"map_{task}.pkl", lead=lead)
    try:
        found = preview(lyrics.read_text(encoding="utf-8-sig"), song, svs_service.voice.phonemes_for, lead)
    except CannotPlace as problem:
        raise SystemExit(str(problem)) from None
    for s in found["sections"]:
        print(f"{clock(s['start'])}〜{clock(s['end'])}  {s['label']}{f' ({s_times} 回)' if (s_times := s['times']) > 1 else ''}  {s['first_line']}")
        for row in s["lines"]:
            print(f"    {'・'.join(map(str, row['morae'])):9s} 文字 ／ 旋律 {'・'.join(map(str, row['phrases'])) or '–':12s} {row['line']}")
        for u in s["unfit"]:
            print(f"    ★ 「{u['line']}」は {u['morae']} 文字。ここの主旋律に合うのは {u['least']}〜{u['most']} 文字")
    print("\n文字の数は歌詞の空白で分けたもの、旋律はフレーズごとの音の数。旋律が分かれる所で、言葉も分かれているかを見る (分かれる数がそろわなくてもよいが、言葉の途中で旋律が切れる行は直す)")
    print("\n漢字のある行の読み (このとおりに歌う。「は・へ・を」は「わ・え・お」と出る。違う読みになった言葉は、歌詞にかなで書く)")
    for line, kana in dict.fromkeys((r["line"], r["kana"]) for s in found["sections"] for r in s["readings"]):
        print(f"  {line} → {kana}")
    for line, better in dict.fromkeys((r["line"], r["better"]) for s in found["sections"] for r in s["literal"]):
        print(f"★ 「{line}」は、かなだけなので、書いたとおりに歌います。助詞なら「{better}」と書くか、漢字を混ぜてください")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("what", nargs="+", choices=["split", "read", "choose", "map", "where"])
    ap.add_argument("--dry", action="store_true", help="choose の結果を書かずに見るだけ")
    ap.add_argument("--instrumental", type=Path, help="歌詞がまだ無い、新しい曲の伴奏")
    ap.add_argument("--lyrics", type=Path, help="where で試す歌詞")
    a = ap.parse_args()
    if "where" in a.what and not a.lyrics:
        ap.error("where には --lyrics 歌詞.txt が要ります")
    if a.instrumental:
        from make_song import Failed, set_source
        try:
            set_source(a.task, a.instrumental, None)
        except Failed as problem:
            raise SystemExit(str(problem)) from None
    for what in a.what:
        {"split": split, "read": transcribe, "map": show_map, "choose": lambda task: choose(task, a.dry), "where": lambda task: show_where(task, a.lyrics)}[what](a.task)


if __name__ == "__main__":
    main()
