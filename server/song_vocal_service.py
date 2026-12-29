"""インストに歌を付ける (「ACE Music」タブ)。

作り方の本体は research/vocal_add_v4/make_song.py で、コマンドから使うのと同じもの。ここは、アプリの仕事の一覧 (進み具合・中止)・
GPU の順番待ち・できた曲の一覧につなぐだけ。どの版を標準にするかも make_song.DEFAULT_VERSION で決まる。

4 分の曲で 30〜40 分かかる。GPU の順番は工程ごとに取るので、あいだにほかの GPU の仕事が入れる。止まっても、済んだ工程の続きから始められる。
"""

from __future__ import annotations

import functools
import hashlib
import logging
import re
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core.config import settings
from core.jobs import WAITING, GpuBusy, finish, gpu_slot, is_cancelled, raise_if_cancelled
from core.state import TERMINAL_STATUSES, tasks
from lead_melody import MANY, notices, tick_runs, ticks
from lead_placement import CannotPlace, lead_in, map_of, melody, preview
from song_map import finely

PIPELINE = settings.project_dir / "research" / "vocal_add_v4"
for folder in (PIPELINE, PIPELINE.parent / "vocal_add_v3"):
    if str(folder) not in sys.path:
        sys.path.append(str(folder))
import gpu_turn  # noqa: E402
import hear  # noqa: E402
import lead_fix  # noqa: E402
import make_song  # noqa: E402
import song_key  # noqa: E402

logger = logging.getLogger("SunoArchitect.SongVocal")

TASK_TYPE = "song_vocal"
NAME = re.compile(r"sv_[0-9a-f]{12}")
RETRY = 10.0
DEFAULT_SINGER = "pro"                            # 画面で、はじめに選ばれている歌声 (2026-12-28 に標準から。「プロ・深み」が 2 度続けて選ばれた)
_starting, _hearing = threading.Lock(), threading.Lock()


def versions() -> List[Dict[str, Any]]:
    return [{"number": n, "title": v.title, "about": v.about, "default": n == make_song.DEFAULT_VERSION} for n, v in make_song.VERSIONS.items()]


def singers() -> List[Dict[str, Any]]:
    """選べる歌声。空の番号は、標準の歌声。minutes は、標準の歌ができてから、さらにかかる時間 (作った声は、標準の歌声と同じ工程なので 0)。
    声の見本や VOICEVOX が入っていない歌声は、選べない (ready)。default は、画面ではじめに選ばれているもの。それが選べないときは、標準の歌声。"""
    first = "" if make_song.no_voice(DEFAULT_SINGER) else DEFAULT_SINGER
    return [{"key": key, "name": c.name, "credit": c.credit, "terms": c.terms, "ready": not make_song.no_voice(key), "minutes": 4 if key in make_song.CHARACTERS else 0, "default": key == first}
            for key, c in (("", make_song.STANDARD), *make_song.SINGERS.items())]


def bands() -> List[Dict[str, Any]]:
    """選べる伴奏。空の番号は、元の伴奏のまま。"""
    return [{"key": "", "name": "元の伴奏のまま", "about": "渡した伴奏に、歌とコーラスを重ねる"}] + [{"key": key, "name": b.name, "about": b.about} for key, b in make_song.BANDS.items()]


NO_ROOM = f"{WAITING}。空いたら自動で続けます。ほかのプログラムが、GPU のメモリーを使っています"


def song_name(instrumental: Path, lyrics: str, caption: str, key: int = 0, method: int = 0, held: bool = False) -> str:
    """同じ伴奏と歌詞とキーなら、同じ名前。別の版を頼んだとき、共通の工程をやり直さずに済む。method = 前に作った曲を、新しい作り方で作り直すときの、作り方の版。"""
    digest = hashlib.sha1(instrumental.read_bytes())
    digest.update("\0".join((lyrics.strip(), caption.strip(), *([f"{key:+d}"] if key else []), *([f"method {method}"] if method else []), *(["held"] if held else []))).encode("utf-8"))
    return "sv_" + digest.hexdigest()[:12]


def prepare(instrumental: Path, lyrics: str, caption: str = "", title: str = "", key: int = 0) -> str:
    """曲の元を作業フォルダに置く。伴奏も写しておくので、アップロードしたファイルが消えても続きから作れる。
    前に同じ曲を、古い作り方で作ってあれば、新しい曲として作る (前の曲は残る)。"""
    held = is_held(instrumental)                          # 主旋律の読み方を替えたら、別の曲
    name, of = song_name(instrumental, lyrics, caption, key, held=held), ""
    if make_song.source_file(name).exists() and make_song.method_of(name) < make_song.METHOD:
        name, of = song_name(instrumental, lyrics, caption, key, make_song.METHOD, held), name
    folder = make_song.source_file(name).parent
    kept = folder / f"instrumental{instrumental.suffix.lower()}"
    if not kept.exists():
        folder.mkdir(parents=True, exist_ok=True)
        part = kept.with_suffix(".part")
        shutil.copyfile(instrumental, part)
        part.replace(kept)
    known = make_song.read(make_song.source_file(name)).get("title", "") if make_song.source_file(name).exists() else ""
    make_song.set_source(name, kept, lyrics, caption, title.strip() or known or instrumental.stem, key)
    if of:
        make_song.write(make_song.source_file(name), {**make_song.read(make_song.source_file(name)), "of": of})
    return name


# ── 始める前の確かめ ─────────────────────────────────────────────────────

def make_room() -> None:
    """採譜に要る GPU のメモリーが空くまで、1 分だけ待つ。空かなければ GpuBusy。"""
    if reason := gpu_turn.in_the_way(6000):
        raise GpuBusy(reason)
    done = subprocess.run([str(make_song.SERVER), "-X", "utf8", str(make_song.OLD / "gpu_turn.py"), "6000", "60"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise GpuBusy(done.stderr.strip()[-200:] or "GPU のメモリーが空きません")


@contextmanager
def short_turn():
    """採譜だけのための、短い GPU の順番。画面で待っている人がいるので、ふさがっていれば長くは待たずに GpuBusy。"""
    with gpu_slot(purpose="主旋律の採譜", wait=False):
        make_room()
        yield


def lead_of(instrumental: Path) -> Optional[list]:
    """伴奏の主旋律。初めての伴奏は GPU で 1 分ほどかけて読む (結果は、作るときにも使う)。GPU がふさがっているときや、読めないときは None。"""
    with _hearing:
        try:
            return lead_in(hear.lead_of_audio(instrumental, short_turn()))
        except GpuBusy:
            return None
        except SystemExit as problem:
            logger.warning("主旋律を読めませんでした: %s", problem)
            return None


def is_held(instrumental: Path) -> bool:
    """同じ高さの短い音の続きを、1 つの長い音にまとめて読むことにしてあるか。"""
    return hear.lead_heard(instrumental).with_name(lead_fix.APART).exists()


def hold(instrumental: Path, on: bool) -> bool:
    """主旋律の読み方を替える。同じ伴奏から、このあと作る歌に効く (前に作った歌は変わらない)。まだ採譜していなければ False。"""
    lab = hear.lead_heard(instrumental)
    if lab.exists():
        lead_fix.hold(lab, on)
    return lab.exists()


WHOLE, TORN = 1.0, 4.0                               # 音と音のあいだの途切れ (dB)。これより小さければのばした音、大きければ打ち直した音の見込み


@functools.lru_cache(maxsize=32)
def _torn(audio: Path, lab: Path, stamp: int) -> Optional[float]:
    return hear.torn(audio, tick_runs(lab))


def held_notes(instrumental: Path) -> Optional[Dict[str, Any]]:
    """画面で選んでもらうこと: 長い音にまとめて読んでいるか (on)、聴いて確かめる所 (at、秒)、測った見込み (seems)。まとめてもいず、疑わしい所も無ければ None。"""
    lab = hear.lead_heard(instrumental)
    share, at = ticks(lab) if lab.exists() else (0.0, [])
    if is_held(instrumental):
        return {"on": True, "at": [], "seems": ""}
    if share < MANY:
        return None
    try:
        gap = _torn(instrumental, lab, lab.stat().st_mtime_ns)
    except Exception as error:                            # 見込みは参考。測れなくても、聴いて決められる
        logger.warning("音の途切れを測れませんでした: %s", error)
        gap = None
    return {"on": False, "at": at, "seems": "" if gap is None or WHOLE <= gap <= TORN else "one" if gap < WHOLE else "many"}


def look(instrumental: Path, ask: Callable[..., Dict[str, Any]]) -> Dict[str, Any]:
    """伴奏と主旋律を読んで、ask(曲の地図, 主旋律) の答えに、曲の長さ・速さ・知らせを添える。"""
    lead = lead_of(instrumental) if map_of(instrumental) else None
    song, notice = map_of(instrumental, lead), notices(hear.lead_heard(instrumental).parent)
    try:
        found = ask(song, lead)
    except CannotPlace as problem:                    # 歌の入った音源で断るときは、そのことも知らせる
        raise CannotPlace(" ".join(filter(None, (f"{problem}。", notice)))) from None
    return {**found, "duration": round(song.duration, 2), "bpm": round(song.tempo * finely(song, lead)), "notice": notice, "hold": held_notes(instrumental)}


def where(instrumental: Path, lyrics: str) -> Dict[str, Any]:
    """歌詞の各セクションを、曲のどこで歌うか。作るときと同じ決め方 (lead_placement)。key = 旋律の音域が広すぎるときに勧めるキー。"""
    from routers.svs import svs_service

    def ask(song, lead) -> Dict[str, Any]:
        found = preview(lyrics, song, svs_service.voice.phonemes_for, lead)
        return {**found, "key": song_key.suggest(lead, [(s["start"], s["end"]) for s in found["sections"]]) if lead else None}
    return look(instrumental, ask)


def counts(instrumental: Path) -> Dict[str, Any]:
    """歌詞を書く前の目安: 1 行に何文字入るか。"""
    return look(instrumental, melody)


def blocked(name: str, version: int, chorus: bool, singer: str = "", band: str = "") -> str:
    """始めても GPU が空かずに止まってしまうなら、その理由。"""
    return make_song.blocked(name, make_song.steps_of(name, version, chorus, singer, band))


def running(name: Optional[str] = None) -> Optional[str]:
    """動いている (または GPU を待っている) 仕事の番号。"""
    return next((i for i, t in list(tasks.items()) if t.get("type") == TASK_TYPE and t.get("status") not in TERMINAL_STATUSES and name in (None, t.get("song"))), None)


def new_task(task_id: str, name: str, version: int, chorus: bool, singer: str = "", band: str = "", mixing: bool = False) -> None:
    """仕事の一覧に載せる。同じ仕組みを 2 つ同時に動かすと互いに遅くなるので、1 つずつ。mixing = できた歌の混ぜ直し (song_mix_service.py)"""
    with _starting:
        if running():
            raise RuntimeError("いま、別の歌付与を作っています。終わってから始めてください")
        tasks[task_id] = {"status": "processing", "type": TASK_TYPE, "progress": 0, "stage": "準備中", "song": name, "title": title_of(name), "version": version, "chorus": chorus, "singer": singer, "band": band, "mixing": mixing}


@contextmanager
def turn(task_id: str):
    """GPU の順番を取る。ほかのアプリが使っているときは、あきらめずに待つ (長い仕事の途中なので)。"""
    until = time.monotonic() + make_song.PATIENCE
    while True:
        slot = gpu_slot(task_id, purpose="歌付与")
        try:
            slot.__enter__()
            break
        except GpuBusy as busy:
            if time.monotonic() > until:
                raise
            tasks[task_id]["stage"] = f"{WAITING}。空いたら自動で続けます。{str(busy).split('。')[0]}"      # 後ろの「もう一度お試しください」は、待っているので要らない
            time.sleep(RETRY)
            raise_if_cancelled(task_id)
    if str(tasks[task_id].get("stage", "")).startswith(WAITING):          # 順番が来た。次の知らせ (2 秒ごと) で、工程の名前に変わる
        tasks[task_id]["stage"] = ""
    try:
        yield
    finally:
        slot.__exit__(None, None, None)


def show(entry: Dict[str, Any], steps: list, event: Dict[str, Any]) -> None:
    """make_song の知らせを、画面の進み具合に直す。"""
    busy = {key: seconds for key, _, seconds in event["running"]}
    entry["steps"] = [{"key": s.key, "title": s.title, "lane": s.lane, "state": "done" if s.key in event["ok"] else "running" if s.key in busy else "todo"} for s in steps]
    entry["progress"] = max(int(entry.get("progress", 0)), min(99, int(event["progress"])))
    entry["minutes_left"] = round(event["left"])
    known = [key for key in ("read", f"score_{make_song.VERSIONS[entry['version']].rule}") if key in event["ok"]]      # 採譜が済むと伴奏のこと、楽譜が済むと歌詞のことが分かる
    if known and entry.get("known") != known:
        entry["known"] = known
        entry["notice"] = " ".join(filter(None, (notices(hear.HERE / "work" / entry["song"] / "_lead" / "sheetsage"), make_song.outlook(entry["song"], entry["version"]) if len(known) == 2 else "")))
    if event["what"] == "failed":
        entry["stage"] = f"「{event['title']}」で止まりました。動いているほかの工程が終わるのを待っています"
    elif len(busy) == 1 and event.get("waiting"):
        entry["stage"] = NO_ROOM
    elif busy and not (len(busy) == 1 and str(entry.get("stage", "")).startswith(WAITING) and entry["stage"] != NO_ROOM):      # 1 つだけで、それが順番待ちなら、その知らせを残す
        entry["stage"] = "、".join(title for _, title, _ in event["running"])


def run(task_id: str, name: str, version: int, chorus: bool, singer: str = "", band: str = "") -> None:
    """最後まで作る (背景で動かす)。"""
    entry = tasks[task_id]
    try:
        runner = make_song.Runner(name, version, chorus, gpu=lambda step: turn(task_id), who=singer, band=band)
        runner.say = lambda event: show(entry, runner.steps, event)
        over = threading.Event()

        def watch() -> None:
            while not over.wait(1.0):
                if is_cancelled(task_id):
                    runner.cancel()
                    return
        threading.Thread(target=watch, name="song-vocal-cancel", daemon=True).start()
        try:
            runner.run()
        finally:
            over.set()
        entry["stage"] = "音源を書き出しています"
        if runner.missed:                                 # AI ミックスだけができなかった
            entry["missed"] = f"{runner.missed}\nもとの仕上げの曲はできています。曲のカードの「AI ミックスで仕上げる」で、もう一度試せます"
        make_song.export(name, version, chorus, singer, band)
        finish(task_id, "completed", progress=100, stage="完了", minutes_left=0, result=result_of(name, version, chorus, singer, band))
    except (make_song.Stopped, InterruptedError):
        entry.update(status="cancelled", stage="止めました。続きから始められます")
    except make_song.Failed as problem:
        finish(task_id, "failed", error=str(problem))
    except Exception as problem:  # noqa: BLE001 - 仕事を「処理中」のまま残さない
        logger.exception("[%s] 歌付与が止まりました", task_id)
        finish(task_id, "failed", error=str(problem) or type(problem).__name__)


# ── できた曲 ─────────────────────────────────────────────────────────────

def title_of(name: str) -> str:
    try:
        return make_song.read(make_song.source_file(name)).get("title") or name
    except (OSError, ValueError):
        return name


def web(path: Path) -> str:
    return "/outputs/" + path.relative_to(settings.output_dir).as_posix()


def result_of(name: str, version: int, chorus: bool, singer: str = "", band: str = "") -> Optional[Dict[str, Any]]:
    """できあがった 1 つの版。まだなら None。"""
    folder = make_song.HERE / "work" / name / make_song.out_name(version, chorus, singer, band)
    try:
        found, files = make_song.read(folder / "check.json"), make_song.files_of(name, version, chorus, singer, band)
        made_at = files["mix"].stat().st_mtime
    except (OSError, ValueError):
        return None
    return {"song": name, "title": title_of(name), "version": version, "chorus": chorus, "singer": singer, "band": band, "band_name": make_song.title_of(band) if band else "", "credit": make_song.singer_of(singer).credit, "ok": found["ok"], "checks": found["checks"], "made_at": made_at,
            "audio_url": web(files["mix"]), "vocals_url": web(files["vocals"]), "wav_url": web(files["wav"]) if files["wav"].exists() else None}


def why_anew(name: str) -> str:
    """作り直すと良くなると分かっている、前の作り方の曲なら、そのわけ。検査が残した記録 (time_ear.beat_check) を読むだけで、ここでは測らない。"""
    try:
        found = make_song.read(make_song.source_file(name).with_name("beat.json"))
    except (OSError, ValueError):
        return ""
    if make_song.method_of(name) >= make_song.METHOD or not found.get("wrong"):
        return ""
    return f"歌を置いた拍の {len(found['misread']) / found['beats']:.0%} が、伴奏の拍とずれています。拍の読み取りは、そのあとで直しました"


def songs(limit: int = 30) -> List[Dict[str, Any]]:
    """これまでに作った曲 (新しい順) と、途中で止まっている曲。anew = 作り直しをすすめるわけ (要らない曲と、もう作り直した曲は空)。"""
    out, remade = [], set()
    for folder in (make_song.HERE / "work").glob("sv_*"):
        if not NAME.fullmatch(folder.name) or not make_song.source_file(folder.name).exists():
            continue
        made = [r for f in folder.glob("song_v*") if (kind := make_song.named(f.name)) and (r := result_of(folder.name, *kind))]
        try:
            wanted = make_song.read(folder / "_steps" / make_song.WANTED)
        except (OSError, ValueError):
            wanted = None
        if wanted:                                        # 歌声や編成を選べるようになる前の記録には、書いてない
            wanted = {"version": wanted["version"], "chorus": wanted["chorus"], "singer": wanted.get("who", ""), "band": wanted.get("band", "")}
        known = wanted and make_song.named(make_song.out_name(*wanted.values()))
        open_ = wanted if known and not any(all(r[k] == wanted[k] for k in wanted) for r in made) else None
        if not made and not open_:
            continue
        given = make_song.read(make_song.source_file(folder.name))
        remade.add(given.get("of", ""))
        out.append({"song": folder.name, "anew": why_anew(folder.name), "title": given.get("title") or folder.name, "lyrics": given["lyrics"], "caption": given.get("caption", ""), "instrumental": given.get("original") or given["instrumental"], "key": given.get("key", 0),
                    "versions": sorted(made, key=lambda r: r["made_at"], reverse=True), "unfinished": open_, "task_id": running(folder.name),
                    "touched": max([r["made_at"] for r in made] + ([(folder / "_steps" / make_song.WANTED).stat().st_mtime] if wanted else []))})
    return [{**s, "anew": "" if s["song"] in remade else s["anew"]} for s in sorted(out, key=lambda s: s["touched"], reverse=True)[:limit]]

