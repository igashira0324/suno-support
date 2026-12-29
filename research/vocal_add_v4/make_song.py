"""伴奏と歌詞から、「インストの主旋律をなぞって歌い、後半へ向けてコーラスが厚くなる」歌付与を最後まで作る。アプリの「ACE Music」タブも、このプログラムを使う。

    server/venv make_song.py <曲> --instrumental 伴奏.mp3 --lyrics 歌詞.txt [--version 6] [--no-chorus] [--caption "…"] [--until score]
    server/venv make_song.py <曲>                         作りかけの続き (番号を書かなければ、前に頼んだ番号)
    server/venv make_song.py <曲> --version 3             同じ曲の別の版 (済んだ工程はやり直さない)
    server/venv make_song.py <曲> --instrumental 伴奏.mp3 --lyrics 歌詞.txt --key -6    伴奏ごとキーを変えて作る (名前は、キーごとに別にする)
    server/venv make_song.py <曲> --who zundamon          歌声を替えた版。VOICEVOX のキャラクターか、作った声 (husky・clear)。標準の歌声の版ができていれば、3〜10 分
    server/venv make_song.py <曲> --band rock             伴奏も新しく作り直した版 (rock・drive・band・orch・mystic)。後ろに 2〜9 を付けると、同じ編成の別の演奏 (rock2)、_own を付けると、元の演奏も小さく重ねる (rock_own)。元の伴奏の版ができていれば、10 分ほど
    server/venv make_song.py <曲> --list                  工程の一覧と、済んだかどうか、かかった時間 (めやすよりずっと長ければ「遅い」と出る)
    server/venv make_song.py <曲> --again takes_words_e   その工程と、それを使う後の工程をやり直す
    server/venv make_song.py <曲> --stop                  別の窓や裏で動いているものを止める (続きから始められる)

<曲> は英数字の名前。歌詞は [Verse 1] [Chorus] のような見出しで区切り、歌い出しの時刻を [Verse 1 @0:15] のように書いておける。
4 分の曲で 30〜40 分、コーラスなしなら 22 分ほど (RTX 3060)。GPU の工程と CPU の工程を 1 つずつ同時に進める。工程の決まり・合格線・直し方は HARNESS.md。

  版 (VERSIONS) は、歌い回しと言葉の置き方だけが違う。どれを標準にするかは DEFAULT_VERSION の 1 か所で決まる
  工程ごとに work/<曲>/_steps/<工程>.json (使ったコマンド・元にした工程・時間) と <工程>.log を残す。止まっても、続きから始められる
  できあがり work/<曲>/song_v<版>/{render,vocals,instrumental}.wav と check.json、聞く用の MP3 は outputs/song_vocal/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.append(str(HERE))
from band_song import BANDS, KEEP, OWN, home, split_band, title_of  # noqa: E402
from sing_koshirazu import DESIGNS, Design  # noqa: E402
from sing_voicevox import CHARACTERS, ENGINE  # noqa: E402
from utau_link import seal_of  # noqa: E402

OLD = HERE.parent / "vocal_add_v3"
ROOT = HERE.parents[1]
SERVER = ROOT / "server" / "venv" / "Scripts" / "python.exe"
FLASH = ROOT / "acemusic" / ".venv" / "Scripts" / "python.exe"
ACESTEP = ROOT / "ace-step" / ".venv" / "Scripts" / "python.exe"
VOICES = ROOT / "diffsinger" / "voices"           # 声の見本 (lead・alto・soprano)。作り方は HARNESS.md
OUTPUTS = ROOT / "outputs" / "song_vocal"
STANDARD = Design("標準の歌声")                    # これも、コシラズに歌わせた歌をもとにしている
SINGERS = {**DESIGNS, **CHARACTERS}                # 標準のほかに選べる歌声。作った声と、VOICEVOX のキャラクター
CORES = 8                                         # 使う論理コアの数。残りは、ほかの作業のために空けておく
GPU_CORES = 12                                    # GPU の工程は、あと 4 つ使える。並んで動く歌声合成などとコアを取り合うと、モデルの読み込みが 25 秒から 47 秒に延び、GPU が待つことになる
BELOW_NORMAL, NO_WINDOW = 0x4000, 0x08000000
WANTED = "wanted.json"                            # 最後に頼まれた版。途中で止まった曲を、続きから始めるとき用
STOP = "stop"                                     # このファイルができたら止まる (--stop)
KEYS = range(-6, 7)                               # 伴奏ごと変えられるキー (半音)。歌は何オクターブ移してもよいので、これで全部の高さに届く
OFF = 10                                          # 伴奏の高さの基準が、これより歌とずれていれば、そろえてから作る (セント)。手元の曲は 0〜7、生のピアノの録音で 17


class Version(NamedTuple):
    rule: str                                     # 歌詞の置き方 (follow_lead.py --rule)
    style: Tuple[str, ...]                        # 歌い回し (sing_guide.py に足す引数)
    phrase: float                                 # フレーズの中の強弱 (mixdown.py --phrase)
    title: str
    about: str


LITTLE = ("--style", "0.4", "--often", "0.6", "--use", "vibrato", "scoop", "over", "dip")
VERSIONS: Dict[int, Version] = {
    3: Version("loose", (), 0.0, "まっすぐ", "歌い回しを足さず、旋律をまっすぐ歌う"),
    4: Version("loose", LITTLE, 0.3, "歌い回しを少し", "ビブラートやしゃくりを、歌う段階でほんの少しだけ加える"),
    5: Version("words", LITTLE, 0.3, "歌い回しを少し・言葉の頭をそろえる", "4 に加えて、言葉の始まりを主旋律の音の始まりにそろえる"),
    6: Version("flow", LITTLE, 0.3, "歌い回しを少し・歌をつなげる", "5 に加えて、行の終わりを旋律に合わせてのばし、次の行へつなげる"),
}
METHOD = 2                                        # 作り方の版。できる歌が変わる直しを工程に足したら増やして、HARNESS.md の 2 に書く。曲は、作り始めたときの版のまま作る (認められた曲の続きが、別の音にならないように)
DEFAULT_VERSION = 6                               # 好みの番号が決まったら、ここだけを変える (2026-12-26 に 5 から。「とても素晴らしい」)
PATIENCE = 3 * 3600.0                             # ほかの作業が GPU を使い終わるのを待つ上限 (秒)
GLIDE = 0.040                                     # 声の高さが、音から音へ移るのにかかる時間 (秒)。楽譜では主旋律と同じでも、1 音ごとにこのぶんは外れる (これまでの 9 つの歌で 0.029〜0.044)
USUAL_NOTE = 0.30                                 # 1 音の長さが分からないときに使う、ふつうの長さ (秒)
SLOW = 1.5                                        # めやすのこの倍より長くかかった工程を、--list が「遅い」と知らせる (ふだんは 1.1 倍まで)


class Step(NamedTuple):
    key: str
    title: str
    lane: str                                     # gpu か cpu。それぞれ 1 つずつ動かす
    minutes: float                                # 4 分の曲でのめやす
    chains: Tuple[Tuple[Tuple[str, ...], ...], ...]      # 同時に動かす列。列の中のコマンドは順番に動かす
    needs: Tuple[str, ...] = ()
    makes: Tuple[Path, ...] = ()                  # できあがり。無くなっていたら作り直す
    room: int = 0                                 # GPU の空き (MiB)
    seal: str = ""                                # コマンドに現れない元 (伴奏・歌詞) の指紋
    spare: Optional[Callable[[], bool]] = None    # 真なら、前に作ったものを借りるだけで GPU は使わない
    extra: bool = False                           # 曲ができたあとの仕上げ。ここだけがうまくいかなくても、できた曲は渡す


class Failed(Exception):
    """工程の失敗。文章は、そのまま画面に出す。"""


class Stopped(Exception):
    """止めるように言われた。"""


def patiently(job: Callable):
    """job() の答え。Windows では、ほかのプログラムが同じファイルを読み書きしている一瞬だけ、開けない・置き替えられない・途中までしか読めない。長くて 2 秒、やり直す。"""
    for wait in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0):
        try:
            return job()
        except (PermissionError, json.JSONDecodeError):
            time.sleep(wait)
    return job()


def read(path: Path):
    return patiently(lambda: json.loads(path.read_text(encoding="utf-8")))


def write(path: Path, what) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.stem}_{os.getpid()}_{threading.get_ident()}.new")
    new.write_text(json.dumps(what, ensure_ascii=False, indent=1), encoding="utf-8")
    patiently(lambda: new.replace(path))


def source_file(task: str) -> Path:
    return OLD / "work" / f"cs_{task}" / "source.json"


def missing_parts() -> List[str]:
    """動かすのに足りないもの (このフォルダからの場所)。そろっていれば空。"""
    parts = [SERVER, FLASH, ACESTEP, ROOT / "yue2" / ".venv-sheetsage2", ROOT / "yue2" / "models" / "SheetSage2", ROOT / "seed-vc" / "inference.py",
             ROOT / "acemusic" / "models" / "lm-int8" / "config.json", ROOT / "ace-step" / "checkpoints" / "acestep-v15-base",
             ROOT / "diffsinger" / "DiffSinger_koshirazu_v1.0" / "koshirazu_v1.0", *(VOICES / f"{v}.wav" for v in ("lead", "alto", "soprano"))]
    return [str(p.relative_to(ROOT)).replace("\\", "/") for p in parts if not p.exists()]


def steps_folder(task: str) -> Path:
    return HERE / "work" / task / "_steps"


def off_by(audio: Path) -> int:
    """伴奏の高さの基準が、歌の基準 (ラ = 440 Hz) から何セントずれているか。歌と並べて気にならない大きさなら 0。"""
    from song_key import load, tuning
    try:
        off = round(100 * tuning(*load(audio)))
    except Exception:                                                                   # 読めないファイルは、あとの工程が、わけを言って止まる
        return 0
    return off if abs(off) >= OFF else 0


def set_source(task: str, instrumental: Path, lyrics: Optional[str], caption: str = "", title: str = "", key: int = 0) -> None:
    """曲の元を決める。1 つの名前に、伴奏とキーは 1 つ。歌詞は変えてよい (割り付けから後だけをやり直す)。
    lyrics = None は、歌詞をまだ書いていない曲 (hear.py で音の数を見るとき)。前に書いた歌詞があれば、そのまま残す。
    key = 伴奏ごと高さを変える半音の数。写しは、はじめの工程 (song_key.py) が作る。あとの工程は、その写しを、もとからの伴奏として扱う。
    キーを変えない新しい曲でも、基準の高さがずれていれば、同じ工程でそろえる (曲 10 のピアノは 17 セント高い。そのままだと、歌がいつも低めに聞こえる)。
    method = 作り方の版 (METHOD)。前からある曲は、はじめの版のまま。"""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", task):
        raise Failed("曲の名前は、英数字と - _ だけで付けてください")
    if not instrumental.is_file():
        raise Failed(f"伴奏が見つかりません: {instrumental}")
    if lyrics is not None and not lyrics.strip():
        raise Failed("歌詞が空です")
    if key not in KEYS:
        raise Failed(f"キーは {KEYS[0]}〜+{KEYS[-1]} 半音で選んでください")
    known, audio = source_file(task), instrumental.resolve()
    was = read(known) if known.exists() else None
    if was and Path(was.get("original") or was["instrumental"]) != audio:
        raise Failed(f"{task} は、別の伴奏で使っています。ほかの名前にしてください")
    if lyrics is None and was:
        return
    if was and was["lyrics"].strip() == lyrics.strip():                                 # 前後の空白や改行だけの違いで、全部の工程をやり直さない (曲の名前も、それを除いて決めている)
        lyrics = was["lyrics"]
    if was and was.get("key", 0) != key:
        raise Failed(f"{task} は、別のキー ({was.get('key', 0):+d} 半音) で使っています。ほかの名前にしてください")
    off = was.get("off", 0) if was and was["lyrics"] else 0 if key or lyrics is None else off_by(audio)
    moved = {"key": key} if key else {"off": off} if off else {}
    method = was.get("method", 1) if was and was["lyrics"] else METHOD
    song = {"instrumental": str(known.resolve().with_name(f"instrumental_key{key:+d}.wav" if key else "instrumental_440.wav")), "original": str(audio), **moved} if moved else {"instrumental": str(audio)}
    write(known, {**song, "method": method, "lyrics": lyrics or "", "caption": caption, "title": title or instrumental.stem, **({"of": was["of"]} if was and "of" in was else {})})


def method_of(task: str) -> int:
    """その曲の、作り方の版。"""
    return read(source_file(task)).get("method", 1)


def seals(task: str) -> Tuple[str, str]:
    """伴奏の指紋と、伴奏 + 歌詞の指紋。"""
    known = source_file(task)
    if not known.exists():
        raise Failed(f"{task} の伴奏と歌詞がありません。--instrumental と --lyrics を渡してください")
    given = read(known)
    if not given["lyrics"].strip():
        raise Failed(f"{task} の歌詞が、まだありません。--instrumental と --lyrics を渡してください")
    path = Path(given.get("original") or given["instrumental"])
    if not path.is_file():
        raise Failed(f"伴奏が見つかりません: {path}")
    song = f"{path}|{path.stat().st_size}|{int(path.stat().st_mtime)}" + (f"|{given['key']:+d}" if given.get("key") else "")
    short = lambda text: hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]  # noqa: E731
    return short(song), short(song + "|" + given["lyrics"])


def no_place_for_chorus(lyrics: str) -> str:
    """コーラスを重ねる所 (サビ) が歌詞に無いときに見せる文章。あれば空。何分も動かしてから止まらないように、始める前に確かめる。"""
    from overlay_sections import _blocks
    from song_map import kind_of
    if any(b["lines"] and kind_of(b["label"]) == "chorus" for b in _blocks(lyrics)):
        return ""
    return "歌詞に、サビの見出し [Chorus] がありません。コーラスはサビで重ねるので、サビの行の上に [Chorus] と書くか、コーラスなしで作ってください"


def blocked(task: str, steps: Sequence[Step]) -> str:
    """GPU を使う工程が残っているのに、待っても GPU が空かないときに見せる文章。ふつうは空。これも、始める前に確かめる。"""
    from gpu_turn import in_the_way
    ok = finished(task, steps)
    need = max((s.room for s in steps if s.key not in ok), default=0)
    return in_the_way(need) if need else ""


# ── 工程の一覧 ───────────────────────────────────────────────────────────

def no_voice(who: str) -> str:
    """その歌声を出せないわけ。出せるなら空。"""
    if who in DESIGNS and not (VOICES / f"{who}.wav").is_file():
        return f"{SINGERS[who].name}の声の見本がありません: {VOICES / f'{who}.wav'}。作り方は HARNESS.md の「歌声」"
    return f"{SINGERS[who].name}の声を出す VOICEVOX ENGINE が見つかりません: {ENGINE}" if who in CHARACTERS and not ENGINE.is_file() else ""


def out_name(version: int, chorus: bool, who: str = "", band: str = "") -> str:
    return f"song_v{version}" + (f"_{who}" if who else "") + ("" if chorus else "_solo") + (f"_{band}" if band else "")


def named(name: str) -> Optional[Tuple[int, bool, str, str]]:
    """out_name の逆。(版, コーラス, 歌声, 編成)。できあがりのフォルダの名前でなければ None。"""
    head, *rest = name.split("_")[1:] if name.startswith("song_v") else [""]
    who = rest.pop(0) if rest and rest[0] in SINGERS else ""
    chorus = not (rest and rest[0] == "solo")
    band = "_".join(rest if chorus else rest[1:])
    if not head[1:].isdigit() or int(head[1:]) not in VERSIONS or (band and not split_band(band)):
        return None
    return int(head[1:]), chorus, who, band


def singer_of(who: str) -> NamedTuple:
    """歌声の名前と、できた曲を公開するときに書く表記 (credit)、その規約 (terms)。
    コーラスと新しい伴奏を作る ACE Music v1 Flash は、できた曲には表記を求めていない (規約の 3。要るのは、アプリを人に渡すとき)。"""
    return SINGERS[who] if who else STANDARD


def sample_seal(who: str) -> str:
    """作った声の見本の中身。見本を作り直したら、声の工程からやり直すため。標準の歌声は見本を替えないので空。"""
    path = VOICES / f"{who}.wav"
    return hashlib.md5(path.read_bytes()).hexdigest()[:12] if who in DESIGNS and path.exists() else ""


def steps_of(task: str, version: int = DEFAULT_VERSION, chorus: bool = True, who: str = "", band: str = "") -> List[Step]:
    """who = 歌声 (SINGERS)。空なら標準の歌声。band = 新しく作る伴奏の編成 (band_song.BANDS)。空なら元の伴奏のまま。"""
    if band and not split_band(band):
        raise Failed(f"そういう編成はありません: {band}")
    v = VERSIONS[version]
    song, whole = seals(task)
    given = read(source_file(task))
    caption, key, off = given.get("caption", ""), given.get("key", 0), given.get("off", 0)
    work, sung_in = HERE / "work" / task, OLD / "work" / f"fs_{task}"
    rule, lead, tail = v.rule, f"lead_{v.rule}", v.rule + ("_e" if v.style else "")
    py = lambda script, *rest: (str(SERVER), "-X", "utf8", "-W", "ignore", str(HERE / script), *map(str, rest))  # noqa: E731
    old = lambda script, *rest: (str(SERVER), "-X", "utf8", "-W", "ignore", str(OLD / script), *map(str, rest))  # noqa: E731
    one = lambda *commands: (tuple(commands),)  # noqa: E731
    stems, notes = work / "_stems", work / "_lead"
    by_hand = seal_of(task, rule, whole)                                                             # OpenUtau で直した楽譜を使うと決めてあれば、その指紋

    def known(what: str) -> bool:
        from hear import heard
        return heard(task, what)
    first = ("key",) if key or off else ()
    moving = f"キーを {abs(key)} 半音{'下げる' if key < 0 else '上げる'}" if key else f"伴奏の高さを {abs(off)} セント{'下げて' if off > 0 else '上げて'}、歌とそろえる"
    steps = [Step("key", moving, "cpu", 0.4, one(py("song_key.py", given["original"], "--steps", key, "--out", given["instrumental"])),
                  (), (Path(given["instrumental"]),), seal=song)] if first else []
    steps += [
        Step("split", "伴奏を楽器ごとに分ける", "gpu", 0.5, one(py("hear.py", task, "split")), first, (stems / "piano.wav", stems / "other.wav"), 6000, song, lambda: known("split")),
        Step("read", "主旋律を採譜する", "gpu", 1.0, one(py("hear.py", task, "read")), first, (notes / "sheetsage" / "melody_full.lab",), 6000, song, lambda: known("read")),
        Step("plan", "歌詞を曲に割り付ける", "cpu", 0.4, one(old("compose_song.py", "plan", task)), ("read",), (OLD / "work" / f"cs_{task}" / "plan.json",), seal=whole),
        Step("choose", "主旋律を弾いている楽器を選ぶ", "cpu", 0.3, one(py("hear.py", task, "choose")), ("split", "plan"), (notes / "song.json",)),
        Step(f"score_{rule}", "主旋律をなぞる楽譜を書く", "cpu", 0.3, one(py("follow_lead.py", task, "--rule", rule, "--name", lead), *((py("utau_link.py", task, "apply", "--rule", rule),) if by_hand else ())),
             ("choose",), (sung_in / lead / "score.json",), seal=by_hand),
    ]
    choir = [f"{rule}_{part}_{s}" for part in ("alto", "soprano") for s in (1, 2, 3)]
    if chorus:
        steps += [
            Step(f"parts_{rule}", "コーラスの譜面を書く", "cpu", 0.1, one(py("balance.py", task, "parts", "--score", lead, "--choir", rule)), (f"score_{rule}",),
                 (sung_in / f"low_{rule}" / "score.json", sung_in / f"high_{rule}" / "score.json")),
        ]
    steps += [
        Step(f"sing_{tail}", "歌声合成で歌う", "cpu", 4.7, one(py("sing_guide.py", task, "--score", lead, "--name", f"ds_{tail}", "--pitch-steps", 20, "--variance-steps", 20, *v.style)),
             (f"score_{rule}",), (sung_in / f"ds_{tail}" / "voice.wav",)),
    ]
    if chorus:                                                                                       # 主役より先に書く。途中に CPU の工程がはさまるので、先に進めておくと GPU が空かない
        note = lambda part, x: steps_folder(task) / f"{rule}_{part}.{x}.json"  # noqa: E731

        fills = [f"{rule}_{part}_fill{k}" for part in ("alto", "soprano") for k in (1, 2)]
        cleaned = [f"{rule}_{part}{x}v" for part in ("alto", "soprano") for x in "AB"]
        tuned = "l" if given.get("method", 1) >= 2 else "t"                                                  # 雑音を取る前の声の、フォルダの名前の終わり (t = 外れた音を直したもの、l = さらに、拍に合わせたもの)

        def choose_takes(part: str) -> Tuple[Tuple[str, ...], ...]:
            """3 本のテイク (と、言葉の違う行だけを歌い直したもの) から、行ごとに違うテイクを使った 2 本 (A・B) を作り、外れた音だけを直す。"""
            n, takes, weigh = f"{rule}_{part}", [t for t in (*choir, *fills) if t.startswith(f"{rule}_{part}_")], ("--flat", 0, "--off", 1, "--noise", 0.05)
            pick = lambda x: old("flash_pick.py", task, *takes, "--by", "large-v3-turbo", "--extra", note(part, x), "--out", n + x)  # noqa: E731
            return (py("take_cost.py", task, *takes, "--out", note(part, "A"), *weigh), pick("A"),
                    py("take_cost.py", task, *takes, "--out", note(part, "B"), *weigh, "--avoid", n + "A"), pick("B"),
                    *(py("tune.py", task, n + x, "--out", n + x + "t", "--least", 0.4) for x in "AB"),
                    *([py("line_up.py", task, "--score", f"{'low' if part == 'alto' else 'high'}_{rule}", n + "At", n + "Bt", "--tail", tuned)] if tuned == "l" else []))

        steps += [
            Step(f"choir_{rule}", "コーラスを歌う (アルト・ソプラノを 3 回ずつ)", "gpu", 5.0,
                 one((str(FLASH), "-X", "utf8", str(HERE / "flash_lead.py"), "sing", task, "--score", f"low_{rule}", f"high_{rule}", "--name", rule, rule,
                      "--styles", "alto", "soprano", "--seeds", "1", "2", "3")), (f"parts_{rule}",), tuple(sung_in / n / "music.wav" for n in choir), 9500),
            Step(f"unmix_{rule}", "コーラスの声だけを取り出す", "gpu", 1.9, one(py("flash_lead.py", "split", task, *choir)), (f"choir_{rule}",), tuple(sung_in / n / "vocals.wav" for n in choir), 6000),
            Step(f"fit_{rule}", "コーラスを曲の拍に合わせる", "cpu", 1.8, tuple((py("flash_lead.py", "fit", task, *choir[k::2]),) for k in (0, 1)), (f"unmix_{rule}",),
                 tuple(sung_in / n / "vocal.wav" for n in choir)),
            Step(f"hear_{rule}", "コーラスの言葉を確かめる", "gpu", 1.2, one(old("flash_words.py", task, *choir)), (f"fit_{rule}",), tuple(sung_in / n / "words.json" for n in choir), 5000),
            Step(f"fill_{rule}", "違う言葉になったコーラスの行を歌い直す", "gpu", 0.6, one(py("choir_fill.py", task, "--rule", rule), old("flash_words.py", task, *fills)), (f"hear_{rule}",),
                 tuple(sung_in / n / "score.json" for n in fills), 5000),
            Step(f"pick_{rule}", "コーラスを選んで、外れた音を直し、1 文字ずつ拍に合わせる" if tuned == "l" else "コーラスを選んで、外れた音を直す", "cpu", 6.0 if tuned == "l" else 4.2,
                 tuple(choose_takes(part) for part in ("alto", "soprano")), (f"fill_{rule}",), tuple(sung_in / f"{rule}_{part}{x}{tuned}" / "vocal.wav" for part in ("alto", "soprano") for x in "AB")),
            Step(f"clean_{rule}", "コーラスの雑音を取る", "gpu", 4.9,                                 # 終わりに、できた 4 本の言葉を聞き取っておく (check_song.py が見る)
                 one(*(old("voice_swap.py", task, "--of", f"{rule}_{part}{x}{tuned}", "--like", VOICES / f"{part}.wav", "--out", f"{rule}_{part}{x}v", "--steps", 50) for part in ("alto", "soprano") for x in "AB"),
                     old("flash_words.py", task, *cleaned)),
                 (f"pick_{rule}",), tuple(sung_in / n / f for n in cleaned for f in ("vocal.wav", "words.json")), 6000),
            Step(f"mend_{rule}", "はっきりしないコーラスの行を作り直す", "gpu", 0.5, one(py("choir_mend.py", task, "--rule", rule)), (f"clean_{rule}",), (sung_in / f"{rule}_mend.json",), 6000),
        ]
    own = f"{who}_{tail}" if who in DESIGNS else tail                                                # 作った声は、声の見本だけを替えて、標準の歌声と同じ工程を通す
    takes = [f"voice_base_vc_{own}_t{t}_g5_s{s}" for t in ("0.65", "0.72") for s in (1, 2, 3, 4)]
    steps += [
        Step(f"voice_{own}", "主役の声に変える", "gpu", 2.3,
             one(old("voice_swap.py", task, "--of", f"ds_{tail}", "--like", VOICES / f"{who if who in DESIGNS else 'lead'}.wav", "--out", f"vc_{own}", "--steps", 50)),
             (f"sing_{tail}",), (sung_in / f"vc_{own}" / "vocal.wav",), 6000, sample_seal(who)),
        Step(f"takes_{own}", "伴奏を聞きながら歌い直す (8 回)", "gpu", 5.5,
             one((str(ACESTEP), "-X", "utf8", str(HERE / "rerender.py"), task, "--kana", "--mode", "voice", "--model", "base", "--voice", f"vc_{own}", "--start", "0.65", "0.72",
                  "--steps", "24", "--seeds", "1", "2", "3", "4", *(("--caption", caption) if caption else ()))),
             (f"voice_{own}",), tuple(work / t / "render.wav" for t in takes), 9500),
        Step(f"comp_{own}", "行ごとに、いちばん良い歌を選んでつなぐ", "gpu", 1.6, one(py("comp.py", task, *takes, "--out", f"comp_{own}")), (f"takes_{own}",),
             (work / f"comp_{own}" / "render.wav", work / f"comp_{own}" / "judge.json"), 5000),
        Step(f"more_{own}", "残った誤りを確かめ、あれば歌い直しを足す", "gpu", 4.0,                     # GPU の空きは、歌い直すときだけ中で待つ
             one(py("more_takes.py", task, "--of", f"comp_{own}", "--out", f"best_{own}", *(("--caption", caption) if caption else ()))), (f"comp_{own}",),
             (work / f"best_{own}" / "render.wav", work / f"best_{own}" / "judge.json")),
    ]
    name, voice, ready = out_name(version, chorus, who), f"best_{own}", f"more_{own}"
    if who in CHARACTERS:                                                                            # 標準の歌声の歌ができてから、その旋律・区切り・高さの動きのまま、声だけを替える
        sung, own = voice, f"{who}_{tail}" + ("" if chorus else "_solo")
        steps += [
            Step(f"char_{own}", f"{SINGERS[who].name}の声で歌う", "cpu", 2.5,
                 one(py("sing_voicevox.py", task, "--who", who, "--score", lead, "--of", sung, "--out", own, *(("--doubles",) if chorus else ()))), (ready,),
                 (work / own / "render.wav", work / own / "job.json")),
            Step(f"words_{own}", "言葉を確かめる", "gpu", 0.5, one(py("judge.py", task, own, "--words", "--models", "large-v3-turbo", "small", "--no-like", "--voice", lead)), (f"char_{own}",),
                 (work / own / "judge.json",), 5000),
        ]
        voice, ready = own, f"words_{own}"
    steps += [
        Step(f"mix_{name}", "音量を整えて混ぜる", "gpu", 1.0,                                               # 混ぜるのは CPU だが、声の高さを読むのは GPU のほうがずっと早い
             one(py("balance.py", task, "mix", "--score", lead, "--voice", voice, *(("--choir", rule) if chorus else ()), "--out", name, "--phrase", v.phrase)),
             (ready,) + ((f"mend_{rule}",) if chorus else ()), (work / name / "render.wav", work / name / "balance.json"), 5000),
    ]
    if not band:
        return [
            *steps,
            Step(f"check_{name}", "できを確かめる", "cpu", 0.4, one(py("check_song.py", task, name, "--score", lead)), (f"mix_{name}",), (work / name / "check.json",)),
            Step(f"ai_{name}", "歌と伴奏を、行ごとに測りながら混ぜ直す（AI ミックス）", "cpu", 1.3, one(py("mix_engineer.py", task, "--of", name, "--keep")), (f"mix_{name}",),
                 tuple(work / f"{name}_ai" / x for x in ("render.wav", "vocals.wav", "check.json")), extra=True),      # 標準の仕上げ (2026-12-29 から。「AIミックスがよいです」)
        ]
    # 伴奏も新しく作る。元の伴奏の版 (name) の歌とコーラスを、そのまま借りる。楽譜さえあれば始められるので、GPU の工程は、ほかの工程が CPU を待つあいだに進む
    made, new, play = sung_in / home(lead, band), out_name(version, chorus, who, band), band.removesuffix(OWN)      # 元の演奏を重ねる版も、同じ演奏を使う
    return [
        *steps,
        Step(f"band_{rule}_{play}", f"新しい伴奏を演奏する（{BANDS[split_band(band)[0]].name}、3 通り）", "gpu", 6.5,
             one(py("band_song.py", task, "--score", lead, "--band", play, "--write"), (str(FLASH), "-X", "utf8", str(HERE / "band_song.py"), task, "--score", lead, "--band", play)),
             (f"score_{rule}",), (made / "sheet.json", made / "takes.json"), 9500),
        Step(f"bandpick_{rule}_{play}", "いちばん良い演奏を選んで、伴奏だけにする", "gpu", 3.0, one(py("band_pick.py", task, "--score", lead, "--band", play)), (f"band_{rule}_{play}",),
             tuple(made / x for x in ("chosen.json", "layout.json", "real.json", "vocals.wav", "backing.wav")), 6000),
        Step(f"join_{new}", "新しい伴奏に、歌とコーラスを載せる" if play == band else "新しい伴奏に、元の演奏と、歌とコーラスを載せる", "cpu", 1.2,
             one(py("band_join.py", task, "--of", name, "--score", lead, "--band", play, "--out", new, *(() if play == band else ("--keep", KEEP)))), (f"mix_{name}", f"bandpick_{rule}_{play}"), tuple(work / new / x for x in ("render.wav", "vocals.wav", "instrumental.wav", "lead.wav", "score.json", "mix.json"))),
        Step(f"check_{new}", "できを確かめる", "gpu", 0.7, one(py("band_check.py", task, new, "--score", lead)), (f"join_{new}",), (work / new / "check.json",), 5000),
    ]


# ── どこまで済んだか ─────────────────────────────────────────────────────

def commands_of(step: Step) -> List[List[List[str]]]:
    """記録に残す形。フォルダを移しても同じと分かるように、このアプリの場所は「.」と書く。"""
    return [[[part.replace(str(ROOT), ".") for part in command] for command in chain] for chain in step.chains]


def mark_of(task: str, key: str) -> Optional[dict]:
    path = steps_folder(task) / f"{key}.json"
    try:
        return read(path) if path.exists() else None
    except ValueError:
        return None


def finished(task: str, steps: Sequence[Step]) -> Set[str]:
    """やり直さなくてよい工程。元にした工程が後から作り直されていたら、済んだことにしない。"""
    runs: Dict[str, str] = {}
    for step in steps:
        m = mark_of(task, step.key)
        if (m and m["commands"] == commands_of(step) and m["seal"] == step.seal and all(p.exists() for p in step.makes)
                and all(n in runs and m["needs"].get(n) == runs[n] for n in step.needs)):
            runs[step.key] = m["run"]
    return set(runs)


def sign(task: str, step: Step, seconds: float) -> None:
    needs = {n: (mark_of(task, n) or {}).get("run", "") for n in step.needs}
    write(steps_folder(task) / f"{step.key}.json", {"title": step.title, "run": f"{time.time():.3f}", "seconds": round(seconds, 1), "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                                   "needs": needs, "seal": step.seal, "commands": commands_of(step)})


def adopt(task: str, steps: Sequence[Step]) -> List[str]:
    """手で動かして作った途中のものを、済んだ工程として扱う。"""
    taken, ok = [], finished(task, steps)
    for step in steps:
        if step.key not in ok and step.makes and all(p.exists() for p in step.makes) and all(n in ok for n in step.needs):
            sign(task, step, 0)
            ok.add(step.key)
            taken.append(step.key)
    return taken


def wanted(task: str) -> Tuple[int, bool, str, str]:
    """前に頼まれた版と、コーラスを付けるか、歌声、編成。初めての曲なら、標準の版と歌声で、元の伴奏のまま。"""
    try:
        found = read(steps_folder(task) / WANTED)
    except (OSError, ValueError):
        return DEFAULT_VERSION, True, "", ""
    who, band = found.get("who", ""), found.get("band", "")      # 歌声や編成を選べるようになる前の記録には、書いてない
    return (found["version"] if found["version"] in VERSIONS else DEFAULT_VERSION), found["chorus"], (who if who in SINGERS else ""), (band if split_band(band) else "")


def only(steps: Sequence[Step], name: str) -> List[Step]:
    """name の工程までに要るものだけ。name は「score」のように、_ の前だけでもよい。"""
    last = next((s.key for s in steps if name in (s.key, s.key.split("_")[0])), None)
    if last is None:
        raise Failed(f"そういう工程はありません: {name}。--list で確かめてください")
    need = {last}
    for s in reversed(steps):
        if s.key in need:
            need.update(s.needs)
    return [s for s in steps if s.key in need]


def places(task: str) -> str:
    """歌う位置。"""
    from follow_lead import clock, rounds
    return "、".join(f"{clock(start)} {label}" for label, start, _ in rounds(read(OLD / "work" / f"cs_{task}" / "plan.json")))


class Forecast(NamedTuple):
    whole: float                                  # 歌が主旋律と同じ高さになる時間の割合 (check_song.py の「インストの旋律をなぞる」の見込み)
    parts: List[Tuple[str, float]]                # [(「0:17 Verse 1」, 割合), …]
    score: float                                  # 音から音へ移る時間を引く前の、楽譜の上での割合。歌になったあとの「音の数」での割合に近い
    by_hand: bool                                 # OpenUtau で直した楽譜 (utau_link.py)


def forecast(task: str, version: int) -> Optional[Forecast]:
    """楽譜から見込む、旋律の一致。短い音が多いほど、音から音へ移る時間に取られて下がる。楽譜がまだなら None。"""
    from follow_lead import clock
    path = OLD / "work" / f"fs_{task}" / f"lead_{VERSIONS[version].rule}" / "score.json"
    score = read(path) if path.exists() else {}
    match = score.get("match")
    if not match:
        return None
    notes = [(n["start"], n["end"] - n["start"]) for s in score.get("sections", []) for n in s["notes"] if n["kana"] != "っ"]

    def sung(share: float, begin: float = 0.0, end: float = float("inf")) -> float:
        lengths = [length for start, length in notes if begin <= start < end]
        return share * (1 - GLIDE / (sum(lengths) / len(lengths) if lengths else USUAL_NOTE))

    begins = [start - 0.1 for _, start, _ in match["parts"]] + [float("inf")]
    return Forecast(sung(match["all"]), [(f"{clock(start)} {label}", sung(share, a, b)) for (label, start, share), a, b in zip(match["parts"], begins, begins[1:])], match["all"], bool(score.get("edited")))


def outlook(task: str, version: int) -> str:
    """GPU の長い工程に入る前の見通し。旋律の項目 (check_song.py の melody) に届きそうにないときだけ、知らせる文章を返す。"""
    from check_song import MELODY, NOTES, SHORT
    found = forecast(task, version)
    if not found or found.whole >= MELODY or (found.score >= NOTES and found.whole >= MELODY - SHORT):
        return ""
    weak = "、".join(f"{place}（{share:.0%}）" for place, share in found.parts if share < MELODY)
    said = f"、主旋律と同じ高さで歌える時間が {found.whole:.0%} ほどになりそうです（目標は {MELODY:.0%} 以上）。低いのは {weak} "
    if found.by_hand:
        return f"直した楽譜では{said}です。旋律からわざと離したのなら、このままで構いません。"
    return f"この歌詞では{said}で、文字の数が主旋律の音の数に合っていません。止めて歌詞を直すか、このまま作って、聴いて決めてください。"


def scale_of(task: str) -> float:
    """めやすの時間は 4 分の曲のもの。曲の長さが分かったら合わせる (準備の時間もあるので、短い曲でも半分までしか縮めない)。"""
    plan = OLD / "work" / f"cs_{task}" / "plan.json"
    return max(0.5, read(plan)["duration"] / 240) if plan.exists() else 1.0


def pace(step: Step, seconds: float, scale: float) -> Tuple[str, bool]:
    """(かかった時間の書き方, 遅いか)。めやすが 30 秒に満たない工程は、ばらつきのほうが大きいので比べない。"""
    took, usual = seconds / 60, step.minutes * scale
    if usual < 0.5:
        return f"{took:.1f} 分", False
    slow = took >= SLOW * usual
    return f"{took:.1f} 分 (めやす {usual:.1f} 分" + (f"の {took / usual:.1f} 倍。遅い)" if slow else ")"), slow


def minutes_left(steps: Sequence[Step], ok: Set[str], running: Dict[str, float], scale: float = 1.0) -> float:
    """あと何分か。running = {動いている工程: 経った分}。GPU と CPU を 1 つずつ同時に進めたときの見積もり。"""
    ends = {k: 0.0 for k in ok}
    free = {"gpu": 0.0, "cpu": 0.0}
    for step in steps:
        if step.key in running:
            ends[step.key] = free[step.lane] = max(0.1 * step.minutes * scale, step.minutes * scale - running[step.key])
    rest = [s for s in steps if s.key not in ends]
    while rest:
        ready = [(max([free[s.lane]] + [ends[n] for n in s.needs]), k, s) for k, s in enumerate(rest) if all(n in ends for n in s.needs)]
        begin, _, step = min(ready, key=lambda x: x[:2])
        ends[step.key] = free[step.lane] = begin + step.minutes * scale
        rest.remove(step)
    return max(ends.values(), default=0.0)


# ── 動かす ───────────────────────────────────────────────────────────────

class Runner:
    """工程を順に動かす。say(出来事) で様子を知らせ、cancel() で止まる。

    gpu = GPU の工程のあいだだけ入る with の中身を返す関数 (アプリの GPU の順番待ち)。渡すと、子のプログラムは自分では予約しない。"""

    def __init__(self, task: str, version: int = DEFAULT_VERSION, chorus: bool = True, say: Callable[[dict], None] = lambda event: None, gpu: Optional[Callable] = None, who: str = "",
                 band: str = ""):
        self.task, self.version, self.chorus, self.say, self.gpu, self.who, self.band = task, version, chorus, say, gpu, who, band
        self.steps = steps_of(task, version, chorus, who, band)
        self.stopped, self.children, self.lock = threading.Event(), {}, threading.Lock()
        self.scale, self.waiting = 1.0, False
        self.missed = ""                                      # できなかった仕上げ (extra) を知らせる文章

    def cancel(self) -> None:
        self.stopped.set()
        with self.lock:
            alive = list(self.children.values())
        for child in alive:
            kill_tree(child)

    def run(self) -> Path:
        """最後まで動かす。返すのは、できあがりのフォルダ。"""
        write(steps_folder(self.task) / WANTED, {"version": self.version, "chorus": self.chorus, "who": self.who, "band": self.band})
        stop = steps_folder(self.task) / STOP
        stop.unlink(missing_ok=True)
        ok = finished(self.task, self.steps)
        todo = [s for s in self.steps if s.key not in ok]
        busy: Dict[str, Tuple[Step, float]] = {}
        answers: "queue.Queue" = queue.Queue()
        failure = None
        self._tell("start", None, ok, busy)
        while todo or busy:
            if stop.exists():
                self.cancel()
                patiently(lambda: stop.unlink(missing_ok=True))      # 合図を書いている途中だと、まだ消せない
            if not failure and not self.stopped.is_set():
                for lane in ("gpu", "cpu"):
                    step = None if lane in busy else next((s for s in todo if s.lane == lane and all(n in ok for n in s.needs)), None)
                    if step:
                        todo.remove(step)
                        busy[lane] = (step, time.time())
                        threading.Thread(target=self._do, args=(step, answers), daemon=True).start()
                        self._tell("begin", step, ok, busy)
            if not busy:
                break
            try:
                step, error, seconds = answers.get(timeout=2)
            except queue.Empty:
                self._tell("tick", None, ok, busy)
                continue
            del busy[step.lane]
            if error is None:
                ok.add(step.key)
                self.scale = scale_of(self.task)
                self._tell("done", step, ok, busy, seconds=seconds)
            elif step.extra and not self.stopped.is_set():
                self.missed = f"「{step.title}」だけができませんでした。{error}"
                self._tell("missed", step, ok, busy, error=str(error))
            elif not self.stopped.is_set():
                failure = failure or (step, error)              # 動いているもう片方は終わらせておく。続きから始めるときの待ち時間が減る
                self._tell("failed", step, ok, busy, error=str(error))
        if self.stopped.is_set():
            raise Stopped("止めました。続きから始められます")
        if failure:
            raise Failed(f"「{failure[0].title}」で止まりました。{failure[1]}")
        return HERE / "work" / self.task / out_name(self.version, self.chorus, self.who, self.band)

    def _tell(self, what: str, step: Optional[Step], ok: Set[str], busy: Dict[str, Tuple[Step, float]], **more) -> None:
        now = time.time()
        running = {s.key: (now - began) / 60 for s, began in busy.values()}
        total = sum(s.minutes for s in self.steps)
        part = sum(s.minutes if s.key in ok else min(0.95 * s.minutes, running.get(s.key, 0.0) / self.scale) for s in self.steps)
        self.say({"what": what, "step": step.key if step else None, "title": step.title if step else None, "progress": 100 * part / total,
                  "left": minutes_left(self.steps, ok, running, self.scale), "ok": set(ok), "running": [(s.key, s.title, now - began) for s, began in busy.values()],
                  "waiting": self.waiting, **more})

    def _do(self, step: Step, answers: "queue.Queue") -> None:
        began, error = time.time(), None
        log = steps_folder(self.task) / f"{step.key}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("", encoding="utf-8")
        try:
            spare = bool(step.spare and step.spare())
            with self.gpu(step) if self.gpu and step.lane == "gpu" and not spare else nullcontext():
                if step.room and not spare:
                    self._wait_for_room(step, log)
                began = time.time()                             # 順番待ちは、かかった時間に数えない
                with ThreadPoolExecutor(len(step.chains)) as pool:
                    for one in [pool.submit(self._chain, step, chain, log if k == 0 else log.with_suffix(f".{k}.log")) for k, chain in enumerate(step.chains)]:
                        one.result()
            missing = [p.name for p in step.makes if not p.exists()]
            if missing:
                raise Failed(f"できているはずのファイルがありません: {', '.join(missing[:3])} (記録: {log})")
            sign(self.task, step, time.time() - began)
        except BaseException as problem:  # noqa: BLE001    別のスレッドなので、ここで受けて渡さないと、待っている側が止まる
            error = problem
        answers.put((step, error, time.time() - began))

    def _wait_for_room(self, step: Step, log: Path) -> None:
        """GPU のメモリーが空くまで待つ。順番 (Lease) を取らずに GPU を使うプログラムもあるので、順番と同じだけ長く待つ。"""
        from gpu_turn import free_mib
        self.waiting = free_mib() < step.room
        try:
            self._chain(step, ((str(SERVER), "-X", "utf8", str(OLD / "gpu_turn.py"), str(step.room), str(PATIENCE)),), log)
        finally:
            self.waiting = False

    def _chain(self, step: Step, chain: Sequence[Sequence[str]], log: Path) -> None:
        import psutil
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONWARNINGS": "ignore", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
               "OMP_NUM_THREADS": "4" if step.key.startswith("sing") else "2"}
        env.pop("VOCAL_ADD_GPU_HELD", None)
        if step.lane == "cpu":
            env["CUDA_VISIBLE_DEVICES"] = "-1"                  # 空の値では、Windows では GPU が見えたままになる
        elif self.gpu:
            env["VOCAL_ADD_GPU_HELD"] = "1"
        for k, command in enumerate(chain):
            if self.stopped.is_set():
                raise Stopped()
            env["VOCAL_ADD_NEXT"] = json.dumps(chain[k + 1:])   # このあと続けて動かすもの。voice_swap.py は、同じ仕事をまとめて済ませる
            with open(log, "a", encoding="utf-8") as f:
                f.write("$ " + shown(command) + "\n")
                f.flush()
                child = subprocess.Popen(list(command), cwd=str(ROOT), env=env, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         creationflags=(BELOW_NORMAL | NO_WINDOW) if os.name == "nt" else 0)
                with self.lock:
                    self.children[child.pid] = child
                if self.stopped.is_set():                       # 起動しているあいだに止められた
                    kill_tree(child)
                try:
                    cores = GPU_CORES if step.lane == "gpu" else CORES
                    if (os.cpu_count() or 1) > cores:
                        psutil.Process(child.pid).cpu_affinity(list(range(cores)))
                except psutil.Error:
                    pass
                code = child.wait()
                with self.lock:
                    self.children.pop(child.pid, None)
            if self.stopped.is_set():
                raise Stopped()
            if code:
                raise Failed(last_words(log) + f" (記録: {log})")


def shown(command: Sequence[str]) -> str:
    """記録に書く形。Python の場所や決まった引数は省いて、スクリプトの名前から。"""
    first = next((k for k, c in enumerate(command) if c.endswith(".py")), 0)
    return " ".join([Path(command[first]).name, *command[first + 1:]]).replace(str(ROOT), ".")[:400]


def last_words(log: Path) -> str:
    """失敗したプログラムが最後に書いた文章。"""
    lines = [x.strip() for x in log.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
    text = lines[-1][:400] if lines else "理由は記録にありません"
    if "out of memory" in "\n".join(lines[-40:]).lower():
        text = "GPU のメモリーが足りません。ほかの GPU の作業を終えてから、続きを始めてください"
    return text


def kill_tree(child: subprocess.Popen) -> None:
    if child.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(child.pid)], capture_output=True)
    else:
        child.kill()


def files_of(task: str, version: int, chorus: bool, who: str = "", band: str = "") -> Dict[str, Path]:
    """聞く用・保存用のファイルの置き場所。mix = 歌入りの MP3、vocals = 歌だけの MP3、wav = 歌入りの WAV (48 kHz・24 bit)"""
    given = read(source_file(task))
    title = re.sub(r'[\\/:*?"<>|#%&\s]+', "_", given.get("title") or task).strip("_")[:60] or task
    short = task[3:11] if task.startswith("sv_") else task      # 同じ題名の曲どうしが重ならないように付ける
    stem = (title if title == task else f"{title}_{short}") + (f"_key{given['key']:+d}" if given.get("key") else "") + out_name(version, chorus, who, band).removeprefix("song")
    return {"mix": OUTPUTS / f"{stem}.mp3", "vocals": OUTPUTS / f"{stem}_vocals.mp3", "wav": OUTPUTS / f"{stem}.wav"}


def keep_older(path: Path) -> None:
    """前のできあがりを、消さずに、作った日時を付けて残す (どちらにするかは、聴き比べて決める)。"""
    older = path.with_name(f"{path.stem}_{time.strftime('%m%d-%H%M', time.localtime(path.stat().st_mtime))}{path.suffix}")
    try:
        patiently(lambda: path.replace(older))
    except PermissionError:
        raise Failed(f"歌はできましたが、前の {path.name} をほかのプログラムが開いているので、置き替えられません。再生を止めてから、続きを始めてください") from None


def export(task: str, version: int = DEFAULT_VERSION, chorus: bool = True, who: str = "", band: str = "") -> Dict[str, Path]:
    """もとの仕上げを outputs/song_vocal/ に置く (AI ミックスは、mix_engineer.py が隣に置く)。作り直した曲の前のできあがりは残す。"""
    made, out = HERE / "work" / task / out_name(version, chorus, who, band), files_of(task, version, chorus, who, band)
    credit = ("-metadata", f"comment={singer_of(who).credit}")                                    # 公開するときに要る表記を、ファイルにも残しておく
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    for key, source in (("mix", made / "render.wav"), ("vocals", made / "vocals.wav"), ("wav", made / "render.wav")):
        path = out[key]
        if path.exists():
            if path.stat().st_mtime > source.stat().st_mtime:   # もう書き出してある
                continue
            keep_older(path)
        if path.suffix == ".wav":
            shutil.copyfile(source, path)
        else:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(source), "-c:a", "libmp3lame", "-b:a", "320k", *credit, str(path)], check=True,
                           creationflags=NO_WINDOW if os.name == "nt" else 0)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--instrumental", type=Path)
    ap.add_argument("--lyrics", type=Path)
    ap.add_argument("--caption", default="", help="曲の雰囲気 (英語)。省くと、J-pop の女性ボーカル")
    ap.add_argument("--title", default="")
    ap.add_argument("--key", type=int, default=0, choices=KEYS, metavar="半音", help="伴奏ごとキーを変える (-6〜6)。旋律の音域が広く、歌の途中でオクターブが変わってしまう曲に")
    ap.add_argument("--version", type=int, choices=sorted(VERSIONS), help=f"歌い方の番号。省くと、前に頼んだ番号 (初めての曲は {DEFAULT_VERSION})")
    ap.add_argument("--no-chorus", action="store_true")
    ap.add_argument("--who", choices=["standard", *SINGERS], help="歌声。" + "、".join(f"{k} = {c.name}" for k, c in SINGERS.items()) + "。省くと、前に頼んだ歌声 (初めての曲と、--version を書いたときは standard)")
    ap.add_argument("--band", metavar="編成", help="伴奏も新しく作り直す。" + "、".join(f"{k} = {b.name}" for k, b in BANDS.items()) + "。後ろに 2〜9 で、同じ編成の別の演奏 (rock2)。none = 元の伴奏のまま。"
                    "省くと、前に頼んだもの (初めての曲と、--version を書いたときは none)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--until", metavar="工程", help="その工程まで (score なら 3 分ほど)。長い工程に入る前に、歌う位置と、旋律が合いそうかを見る")
    ap.add_argument("--again", nargs="*", default=[], metavar="工程")
    ap.add_argument("--stop", action="store_true", help="動いているものを止める")
    ap.add_argument("--adopt", action="store_true", help="手で動かして作った途中のものを、済んだ工程として扱う")
    a = ap.parse_args()
    try:
        if bool(a.instrumental) != bool(a.lyrics):
            raise Failed("--instrumental と --lyrics は、両方そろえて渡してください")
        if a.stop:
            if not steps_folder(a.task).exists():
                raise Failed(f"{a.task} という曲はありません")
            (steps_folder(a.task) / STOP).write_text("", encoding="utf-8")
            print("止めるように伝えました。動いていれば、数秒で止まります")
            return
        if a.instrumental:
            set_source(a.task, a.instrumental, a.lyrics.read_text(encoding="utf-8-sig"), a.caption, a.title, a.key)
        version, chorus, who, band = wanted(a.task)
        version, chorus, who = a.version or version, not a.no_chorus and (chorus or a.version is not None), (a.who or ("standard" if a.version else who)).replace("standard", "")
        band = (a.band or ("none" if a.version else band)).replace("none", "")
        steps = steps_of(a.task, version, chorus, who, band)
        if who and (reason := no_voice(who)):
            raise Failed(reason)
        unknown = [k for k in a.again if k not in {s.key for s in steps}]
        if unknown:
            raise Failed(f"そういう工程はありません: {unknown}。--list で確かめてください")
        for key in a.again:
            (steps_folder(a.task) / f"{key}.json").unlink(missing_ok=True)
        if a.adopt:
            print("済んだことにした工程:", " ".join(adopt(a.task, steps)) or "なし")
        if a.list:
            ok, scale, late = finished(a.task, steps), scale_of(a.task), []
            for s in steps:
                said, slow = pace(s, mark_of(a.task, s.key)["seconds"], scale) if s.key in ok else (f"めやす {s.minutes * scale:.1f} 分", False)
                late += [s.title] if slow else []
                print(f"{'済' if s.key in ok else '－'} {s.lane} {s.key:22s} {s.title}  {said}")
            print(f"残り 約 {minutes_left(steps, ok, {}, scale):.0f} 分" + (" (4 分の曲として)" if scale == 1 else ""))
            if late:
                print(f"★ めやすよりずっと長くかかった工程: {'、'.join(late)}。GPU のメモリーがあふれていないか、ほかの作業と重なっていないかを見てください (HARNESS.md の 6「遅いと思ったとき」)")
            return

        sys.path += [str(OLD), str(ROOT / "server")]
        if chorus and not a.until and no_place_for_chorus(read(source_file(a.task))["lyrics"]):
            raise Failed(no_place_for_chorus(read(source_file(a.task))["lyrics"]))
        if reason := blocked(a.task, only(steps, a.until) if a.until else steps):
            raise Failed(reason)

        def tell(key: str) -> None:
            """歌う位置と、旋律の見込み。"""
            if key == "plan":
                print("  歌う位置: " + places(a.task), flush=True)
            elif key.startswith("score_") and forecast(a.task, version):
                found = forecast(a.task, version)
                print(f"  主旋律と同じ高さで歌える見込み {found.whole:.0%} (" + "、".join(f"{place} {share:.0%}" for place, share in found.parts) + f")、音の数では {found.score:.0%}", flush=True)
                if outlook(a.task, version):
                    print("★ " + outlook(a.task, version), flush=True)

        told: List[bool] = []

        def say(e: dict) -> None:
            if e["what"] == "begin":
                print(f"{time.strftime('%H:%M:%S')} → {e['title']}", flush=True)
            elif e["what"] in ("done", "failed", "missed"):
                print(f"{time.strftime('%H:%M:%S')} {'✓' if e['what'] == 'done' else '✗'} {e['title']} " + (f"{e['seconds']:.0f} 秒  残り 約 {e['left']:.0f} 分" if e["what"] == "done" else e["error"]), flush=True)
                if e["what"] == "done" and not a.until:
                    tell(e["step"])
            elif e["waiting"] and not told:
                print(f"{time.strftime('%H:%M:%S')}   GPU のメモリーを、ほかのプログラムが使っています。空いたら自動で続けます", flush=True)
                told.append(True)

        print(f"{version} 番{'' if chorus else ' (コーラスなし) '}{'、歌声は' + SINGERS[who].name if who else ''}{'、伴奏は' + title_of(band) if band else ''}で作ります", flush=True)
        from gpu_turn import Lease
        runner = Runner(a.task, version, chorus, say, who=who, band=band)
        runner.gpu = lambda step: Lease(PATIENCE, "歌付与", runner.stopped.is_set)
        if a.until:
            runner.steps = only(runner.steps, a.until)
        try:
            made = runner.run()
        except KeyboardInterrupt:
            runner.cancel()
            raise Stopped("止めました。続きから始められます") from None
        if a.until:
            for step in runner.steps:
                tell(step.key)
            return
        print(made / "render.wav")
        out = export(a.task, version, chorus, who, band)
        if not band and not runner.missed:                      # 標準の仕上げは、AI ミックス
            import mix_engineer
            print(f"もとの仕上げ: {out['mix']}")
            out, made = mix_engineer.files_of(a.task, made.name), made.with_name(mix_engineer.name_of(made.name))
        for key in ("mix", "vocals", "wav"):
            print(out[key])
        for row in read(made / "check.json")["checks"]:
            print(f"  {'合格' if row['ok'] else '要確認'}  {row['title']}: {row['said']}")
        print(f"公開するときの表記: {singer_of(who).credit} (規約: {singer_of(who).terms})")
    except (Failed, Stopped) as problem:
        raise SystemExit(str(problem))


if __name__ == "__main__":
    main()
