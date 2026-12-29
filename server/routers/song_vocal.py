"""インストに歌を付ける (「ACE Music」タブ)。

  GET  /api/song-vocal/health   使えるか、足りないもの、GPU が空かない理由、選べる版と標準の版、選べる歌声、選べる伴奏の編成
  GET  /api/song-vocal/songs    これまでに作った曲と、途中で止まっている曲
  POST /api/song-vocal/where    始める前に、歌詞の各セクションを歌う位置を見る (初めての伴奏は 1〜2 分)
  POST /api/song-vocal/melody   歌詞を書く前に、1 行に何文字入るか (主旋律の音の数) を見る
  POST /api/song-vocal/hold     同じ高さの短い音の続きを、1 つの長い音にまとめて読む・もとの採譜に戻す
  GET  /api/song-vocal/instrumental/{song}   作った曲の伴奏 (位置を確かめるときの試聴用)
  POST /api/song-vocal/start    始める。新しい曲は instrumental_url と lyrics、作った曲の別の版や続きは song を渡す
                                様子は GET /task/{id}、止めるのは POST /task/{id}/cancel
  POST /api/song-vocal/mix      できた歌を、歌い直さずに混ぜ直す (AI ミックス。CPU だけで 1 分ほど)。ミキサーで動かした内容も、ここから仕上げる
  GET  /api/song-vocal/desk     ミキサーを開く (トラック・行・波形・歌い直しの候補)。/desk/sound・/desk/take が音、/desk/power が大きさの計算用の表
  POST /api/song-vocal/score    楽譜を OpenUtau で開く・直した楽譜を使うと決める・はじめの楽譜に戻す。歌い直しは、そのあとの /start
"""

import os
import uuid
from pathlib import Path
from typing import Any, Dict, Literal, NamedTuple, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import song_desk_service as desks
import song_mix_service as mixing
import song_score_service as scores
import song_vocal_service as service
from core.config import settings
from core.utils import resolve_web_path
from lead_placement import CannotPlace
from make_song import DEFAULT_VERSION, KEYS, VERSIONS, Failed, missing_parts, no_place_for_chorus, read, source_file, split_band

router = APIRouter(prefix="/api/song-vocal", tags=["Song vocal"])
AUDIO = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aif", ".aiff", ".webm", ".mp4"}


class StartRequest(BaseModel):
    song: Optional[str] = None
    instrumental_url: str = ""
    lyrics: str = Field("", max_length=8000)
    title: str = Field("", max_length=120)
    caption: str = Field("", max_length=1000, description="曲の雰囲気 (英語)。空なら J-pop の女性ボーカル")
    version: int = DEFAULT_VERSION
    chorus: bool = True
    singer: str = Field("", max_length=40, description="歌声 (health の singers の key)。空なら標準の歌声")
    key: int = Field(0, ge=KEYS[0], le=KEYS[-1], description="新しい曲で、伴奏ごとキーを変える半音の数")
    band: str = Field("", max_length=20, description="新しく作る伴奏の編成 (health の bands の key)。後ろに 2〜9 を付けると、同じ編成の別の演奏。空なら元の伴奏のまま")


@router.get("/health")
def health():
    missing = missing_parts()
    return {"ready": not missing, "missing": missing, "busy": service.gpu_turn.in_the_way(), "versions": service.versions(), "singers": service.singers(), "bands": service.bands(), "openutau": scores.ready(), "task_id": service.running()}


@router.get("/songs")
def songs():
    found = service.songs()
    for song in found:
        for made in song["versions"]:
            kind = [made[k] for k in ("song", "version", "chorus", "singer", "band")]
            made["mix"], made["score"] = mixing.result_of(*kind), scores.state_of(*kind)
    return {"songs": found}


def _instrumental(raw: str) -> Path:
    try:
        path = Path(raw) if raw and os.path.isabs(raw) else resolve_web_path(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="伴奏の場所が正しくありません") from None
    if not raw or not path.is_file():
        raise HTTPException(status_code=404, detail="伴奏の音源が見つかりません。もう一度選んでください")
    if path.suffix.lower() not in AUDIO:                                    # 写しを残して、あとで聞けるようにするので、音源だけを受け付ける
        raise HTTPException(status_code=400, detail="伴奏には、音源のファイル (MP3・WAV など) を選んでください")
    return path


def _source_of(name: str) -> Path:
    """作った曲の伴奏 (キーを変えた曲でも、もとのほう)。"""
    if not service.NAME.fullmatch(name) or not source_file(name).exists():
        raise HTTPException(status_code=404, detail="この曲の記録が見つかりません。もう一度、伴奏と歌詞から始めてください")
    given = read(source_file(name))
    return Path(given.get("original") or given["instrumental"])


def _listen_url(path: Path) -> str:
    """試聴用のアドレス。アップロードしたファイルか、作った曲の伴奏。"""
    if path.is_relative_to(settings.upload_dir):
        return "/uploads/" + path.relative_to(settings.upload_dir).as_posix()
    if path.is_relative_to(settings.output_dir):
        return "/outputs/" + path.relative_to(settings.output_dir).as_posix()
    return "/api/song-vocal/instrumental/" + path.parent.name.removeprefix("cs_")


@router.get("/instrumental/{name}")
def instrumental(name: str):
    path = _source_of(name)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="伴奏の音源が見つかりません")
    return FileResponse(path)


class MelodyRequest(BaseModel):
    instrumental_url: str


class WhereRequest(MelodyRequest):
    lyrics: str = Field(max_length=8000)


def _looked(raw: str, ask) -> dict:
    path = _instrumental(raw)
    try:
        return {**ask(path), "audio_url": _listen_url(path)}
    except CannotPlace as problem:
        raise HTTPException(status_code=400, detail=str(problem)) from problem
    except Exception as problem:  # noqa: BLE001 - 音源でないファイルなど
        service.logger.exception("伴奏を調べられませんでした")
        raise HTTPException(status_code=400, detail=f"伴奏を読めませんでした: {problem}") from problem


@router.post("/where")
def where(request: WhereRequest):
    return _looked(request.instrumental_url, lambda path: service.where(path, request.lyrics))


@router.post("/melody")
def melody(request: MelodyRequest):
    return _looked(request.instrumental_url, service.counts)


class HoldRequest(MelodyRequest):
    on: bool


@router.post("/hold")
def hold(request: HoldRequest):
    if not service.hold(_instrumental(request.instrumental_url), request.on):
        raise HTTPException(status_code=409, detail="まだ主旋律を読んでいません。先に、歌う位置を確かめてください")
    return {"on": request.on}


@router.post("/start")
def start(request: StartRequest, background: BackgroundTasks):
    if request.version not in VERSIONS:
        raise HTTPException(status_code=400, detail=f"版は {'・'.join(map(str, VERSIONS))} から選んでください")
    singer = next((s for s in service.singers() if s["key"] == request.singer), None)
    if not singer:
        raise HTTPException(status_code=400, detail="その歌声は選べません")
    if not singer["ready"]:
        raise HTTPException(status_code=503, detail=f"{singer['name']}の声を出す VOICEVOX ENGINE が見つかりません")
    if request.band and not split_band(request.band):
        raise HTTPException(status_code=400, detail="その伴奏は選べません")
    missing = missing_parts()
    if missing:
        raise HTTPException(status_code=503, detail="足りないものがあります: " + "、".join(missing))
    name, lyrics = request.song, request.lyrics
    if name:
        _source_of(name)
        lyrics = read(source_file(name))["lyrics"]
    elif not lyrics.strip():
        raise HTTPException(status_code=400, detail="歌詞を入れてください")
    if request.chorus and no_place_for_chorus(lyrics):
        raise HTTPException(status_code=400, detail=no_place_for_chorus(lyrics))
    if not name:
        try:
            name = service.prepare(_instrumental(request.instrumental_url), lyrics, request.caption, request.title, request.key)
        except Failed as problem:
            raise HTTPException(status_code=400, detail=str(problem)) from problem
    if reason := service.blocked(name, request.version, request.chorus, request.singer, request.band):
        raise HTTPException(status_code=409, detail=reason)
    task_id = str(uuid.uuid4())
    try:
        service.new_task(task_id, name, request.version, request.chorus, request.singer, request.band)
    except RuntimeError as problem:
        raise HTTPException(status_code=409, detail=str(problem)) from problem
    background.add_task(service.run, task_id, name, request.version, request.chorus, request.singer, request.band)
    return {"task_id": task_id, "song": name}


class Which(NamedTuple):
    """作った曲の、どの版か"""
    song: str
    version: int
    chorus: bool
    singer: str


def _which(song: str, version: int = DEFAULT_VERSION, chorus: bool = True, singer: str = "") -> Which:
    _source_of(song)
    if version not in VERSIONS or singer not in {s["key"] for s in service.singers()}:
        raise HTTPException(status_code=400, detail="その版は選べません")
    return Which(song, version, chorus, singer)


class MixRequest(BaseModel):
    song: str
    version: int = DEFAULT_VERSION
    chorus: bool = True
    singer: str = Field("", max_length=40)
    moves: Dict[str, Any] = Field(default_factory=dict, description="ミキサーで動かした内容 (形は research/vocal_add_v4/mix_desk.py)。空なら自動のまま")
    tracks: bool = Field(False, description="DAW に並べるための、トラックごとの WAV も書き出す")


@router.post("/mix")
def mix(request: MixRequest, background: BackgroundTasks):
    which = _which(request.song, request.version, request.chorus, request.singer)
    try:
        moves = desks.mix_desk.clean(request.moves)
    except desks.mix_desk.Bad as problem:
        raise HTTPException(status_code=400, detail=str(problem)) from problem
    if reason := mixing.blocked(*which):
        raise HTTPException(status_code=409, detail=reason)
    task_id = str(uuid.uuid4())
    try:
        service.new_task(task_id, *which, mixing=True)
    except RuntimeError as problem:
        raise HTTPException(status_code=409, detail=str(problem)) from problem
    background.add_task(mixing.run, task_id, *which, moves, request.tracks)
    return {"task_id": task_id, "song": request.song}


def _desk(ask, *what):
    try:
        got = ask(*what)
    except desks.NotReady as problem:
        raise HTTPException(status_code=409, detail=str(problem)) from problem
    return Response(got, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}) if isinstance(got, bytes) else got      # 音は大きいので、ブラウザに残さない


@router.get("/desk")
def desk(which: Which = Depends(_which)):
    return _desk(desks.opened, *which)


@router.get("/desk/sound")
def desk_sound(stamp: str, at: int = Query(ge=0), which: Which = Depends(_which)):
    return _desk(desks.sound, *which, stamp, at)


@router.get("/desk/power")
def desk_power(stamp: str, which: Which = Depends(_which)):
    return _desk(desks.power, *which, stamp)


@router.get("/desk/take")
def desk_take(stamp: str, line: str, take: str, which: Which = Depends(_which)):
    return _desk(desks.take, *which, stamp, line, take)


class ScoreRequest(BaseModel):
    song: str
    version: int = DEFAULT_VERSION
    do: Literal["open", "use", "first"] = Field(description="open = OpenUtau で開く、use = 直した楽譜で歌うことにする、first = はじめの楽譜に戻す")


@router.post("/score")
def score(request: ScoreRequest):
    _source_of(request.song)
    if request.version not in VERSIONS:
        raise HTTPException(status_code=400, detail=f"番号は {'・'.join(map(str, VERSIONS))} から選んでください")
    try:
        if request.do == "open":
            return {"path": scores.open_score(request.song, request.version)}
        scores.choose(request.song, request.version, first=request.do == "first")
    except scores.Broken as problem:
        raise HTTPException(status_code=409, detail=str(problem)) from problem
    return {"path": None}
