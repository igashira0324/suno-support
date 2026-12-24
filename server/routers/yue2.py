"""YuE2 Studio API — 公式 YuE2 でインストに歌を付与する。

  GET  /api/yue2/health      導入状況 + `yue2 doctor` (GPU / 依存関係)
  GET  /api/yue2/presets     スタイルプリセット
  POST /api/yue2/upload      インスト音源アップロード + BPM/キー/尺の解析 (同期・数秒)
  POST /api/yue2/transcribe  SheetSage2 でインストを採譜 → メロディ ABC 譜  (非同期)
  POST /api/yue2/plan        YuE2 プランナで ABC 譜を生成                   (非同期)
  POST /api/yue2/generate    YuE2 で 48kHz 生成 → 仕上げ (hybrid/reimagine)  (非同期)

採譜・プラン・生成は数分〜数十分かかるため、すべて既存のタスク基盤に載せて
`GET /task/{task_id}` でポーリングする (`POST /task/{task_id}/cancel` で中断可)。
"""

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from core.jobs import raise_if_cancelled
from core.state import tasks
from lyrics_ja import normalize_lyrics
from yue2_service import OUTPUTS_DIR, SEED_MAX, UPLOADS_DIR, Yue2NotInstalled, yue2_service

logger = logging.getLogger("SunoArchitect.YuE2Router")

router = APIRouter(prefix="/api/yue2", tags=["YuE2 Studio"])

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
ALLOWED_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".aac", ".m4a", ".mp4"}
UPLOAD_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


# ─── リクエストモデル ─────────────────────────────────────────────────────────

class TranscribeRequest(BaseModel):
    upload_id: str
    melody_only: bool = Field(True, description="True でメロディのみ (公式カバー手順の推奨)")
    max_seconds: Optional[float] = Field(None, description="採譜する長さの上限(秒)")
    # 歌の無いインストでは SheetSage2 が旋律を Ins 声部に書く。True なら Vocal 声部へ自動で写す。
    adopt_instrumental_melody: bool = True
    vocal_octave_shift: Optional[int] = Field(None, description="採用する旋律のオクターブ移動。省略で自動")
    # 渡すと、採譜した譜面の Vocal 音符数と歌詞のモーラ数を節ごとに突き合わせて警告する。
    lyrics: Optional[str] = None
    # 旋律を採用するときの音域の目安 (female / male を含むスタイル文)。
    style: Optional[str] = None


class PlanRequest(BaseModel):
    style: str
    lyrics: str
    cot_mode: str = Field("melody", description="melody | full (off はプラン不可)")
    seed: Optional[int] = None
    cfg_scale: Optional[float] = None
    instrumental_upload_id: Optional[str] = None
    # 歌詞の読み整形 (助詞 は/へ/を → わ/え/お、数字のかな読み)。表示用の歌詞は変えない。
    normalize_lyrics: bool = True
    lyrics_kana: bool = False       # 全文をひらがなにして渡す


class GenerateRequest(BaseModel):
    style: str
    lyrics: str
    abc_score: Optional[str] = None
    cot_mode: str = "melody"
    seed: Optional[int] = None
    cfg_scale: Optional[float] = None
    instrumental_upload_id: Optional[str] = None
    normalize_lyrics: bool = True
    lyrics_kana: bool = False
    adopt_instrumental_melody: bool = True
    vocal_octave_shift: Optional[int] = None
    # hybrid    : YuE2 の歌声だけを分離し、アップロードした元インストに重ねる
    # reimagine : YuE2 の 48kHz 完成曲をそのまま使う (公式カバー手順)
    # vocal_only: 抜き出した歌声ステムのみ (DAW 用)
    blend_mode: str = "hybrid"
    vocal_gain: float = 1.0
    master: bool = False
    # hybrid のミックス調整。YuE2 は元波形に同期しないので、歌い出しの整合が要る。
    align_onset: bool = True        # YuE2 出力先頭の無声部 (イントロ) をトリムして歌い出しを揃える
    vocal_offset: float = 0.0       # 秒。正で歌を遅らせる / 負で早める
    auto_level: bool = True         # 有声区間の RMS をインストに合わせてから vocal_gain を掛ける
    level_ratio: float = 1.0        # auto_level の目標比 (1.0 = インストと同程度)
    # 歌い出しの整列: lyrics (Whisper で歌詞の歌い出しを譜面に合わせる。既定) / onset (無声部トリム) / none
    align_mode: str = "lyrics"
    tempo_correction: bool = True   # lyrics のとき、最初〜最後に認識した行の間隔を譜面に合わせて一様に伸縮
    abc_offset_seconds: Optional[float] = None  # 採譜結果の abc_offset_seconds (譜面と音声の時刻差)


class RemixRequest(BaseModel):
    """生成済みタスクの歌声ステムを、再生成なしで元インストに重ね直す (CPU のみ・数秒)。"""
    task_id: str
    vocal_gain: float = 1.0
    vocal_offset: float = 0.0
    align_onset: bool = True
    auto_level: bool = True
    level_ratio: float = 1.0
    master: bool = False
    instrumental_upload_id: Optional[str] = None  # 省略時は生成時のインストを使う
    align_mode: str = "lyrics"
    tempo_correction: bool = True
    abc_offset_seconds: Optional[float] = None   # 省略時は生成時の値
    lyrics: Optional[str] = None                 # 省略時は生成時に渡した歌詞
    abc_score: Optional[str] = None              # 省略時は生成に使った譜面


# ─── 補助 ────────────────────────────────────────────────────────────────────

def _resolve_upload(upload_id: Optional[str]) -> Optional[Path]:
    if not upload_id:
        return None
    if not UPLOAD_ID.fullmatch(upload_id):
        raise HTTPException(status_code=400, detail=f"不正な upload_id: {upload_id}")
    matches = sorted(UPLOADS_DIR.glob(f"{upload_id}.*"))
    return matches[0] if matches else None


def _require_upload(upload_id: Optional[str]) -> Path:
    path = _resolve_upload(upload_id)
    if path is None:
        raise HTTPException(status_code=404,
                            detail=f"アップロードされたインストが見つかりません: {upload_id}")
    return path


def _check_seed(seed: Optional[int]) -> None:
    # UI とは JSON 数値でやり取りするので、ブラウザで丸められない範囲に限る。
    if seed is not None and not 0 <= seed < SEED_MAX:
        raise HTTPException(status_code=400,
                            detail=f"seed は 0 以上 {SEED_MAX} 未満の整数で指定してください")


def _register(task_id: str, task_type: str, stage: str) -> None:
    tasks[task_id] = {"status": "processing", "progress": 0, "stage": stage, "type": task_type}


def _fail(task_id: str, exc: BaseException) -> None:
    if isinstance(exc, Yue2NotInstalled):
        message = str(exc)
        tasks[task_id]["needs_setup"] = True
    elif isinstance(exc, InterruptedError):
        tasks[task_id]["status"] = "cancelled"
        tasks[task_id]["error"] = str(exc)
        return
    else:
        message = str(exc)
        logger.error(f"[{task_id}] YuE2 task failed: {exc}", exc_info=True)
    tasks[task_id]["status"] = "failed"
    tasks[task_id]["error"] = message


def _prepare_lyrics(lyrics: str, normalize: bool, kana: bool) -> tuple[str, list[str], dict]:
    """歌詞をモデルに渡す形に整える。(渡す歌詞, 警告/情報, 詳細) を返す。元の歌詞は呼び出し側が保持する。"""
    if not normalize and not kana:
        return lyrics, [], {"normalized": False, "changes": []}
    try:
        result = normalize_lyrics(lyrics, particles=normalize, numbers=normalize, kana=kana)
    except Exception as exc:  # noqa: BLE001 - 整形できなくても生成は止めない
        logger.warning(f"Lyrics normalization skipped: {exc}")
        return lyrics, [f"歌詞の読み整形をスキップしました（{exc}）。"], {"normalized": False, "changes": []}
    notes: list[str] = []
    if result.changes:
        shown = "、".join(result.changes[:8]) + ("…" if len(result.changes) > 8 else "")
        notes.append(f"歌詞の読みを整えてから渡しました（{shown}）。表示用の歌詞は元のままです。")
    if kana:
        notes.append("歌詞をすべてひらがなにして渡しました。")
    return result.text, notes, {"normalized": True, "kana": kana, "changes": result.changes}


# ─── バックグラウンド処理 ─────────────────────────────────────────────────────

def run_transcribe_task(task_id: str, audio_path: Path, req: TranscribeRequest) -> None:
    started = time.time()
    try:
        out_dir = OUTPUTS_DIR / task_id / "transcription"
        result = yue2_service.transcribe_instrumental(
            audio_path, out_dir, melody_only=req.melody_only, task_id=task_id,
            max_seconds=req.max_seconds, adopt_melody=req.adopt_instrumental_melody,
            vocal_octave_shift=req.vocal_octave_shift, style=req.style,
        )
        raise_if_cancelled(task_id)  # 中断済みの状態を completed で上書きしない
        warnings = list(result["warnings"])
        lyrics_fit: dict = {}
        if req.lyrics and req.lyrics.strip():
            lyrics_used, _, _ = _prepare_lyrics(req.lyrics, True, False)
            fit_warnings, lyrics_fit = yue2_service.check_lyrics_fit(result["abc_score"], lyrics_used)
            warnings += fit_warnings
        tasks[task_id].update({
            "status": "completed",
            "progress": 100,
            "stage": "完了",
            "result": {
                "abc_score": result["abc_score"],
                "melody_only": result["melody_only"],
                "melody_adoption": result.get("melody_adoption", {}),
                # 歌詞基準の整列が、この値で譜面の時刻を音声に合わせる
                "abc_offset_seconds": result.get("abc_offset_seconds"),
                "lyrics_fit": lyrics_fit,
                "warnings": warnings,
                "processing_time": round(time.time() - started, 1),
            },
        })
    except BaseException as exc:  # noqa: BLE001 - タスク状態に必ず反映させる
        _fail(task_id, exc)


def run_plan_task(task_id: str, req: PlanRequest, instrumental: Optional[Path]) -> None:
    started = time.time()
    try:
        analysis = yue2_service.analyze_instrumental(instrumental) if instrumental else None
        style = yue2_service.suggest_style(req.style, analysis)
        lyrics_used, lyric_notes, lyric_info = _prepare_lyrics(req.lyrics, req.normalize_lyrics, req.lyrics_kana)
        result = yue2_service.plan_score(
            style=style, lyrics=lyrics_used, cot=req.cot_mode, seed=req.seed,
            cfg_scale=req.cfg_scale, run_dir=OUTPUTS_DIR / task_id, task_id=task_id,
        )
        raise_if_cancelled(task_id)
        tasks[task_id].update({
            "status": "completed", "progress": 100, "stage": "完了",
            "result": {**result, "style_used": style, "lyrics_used": lyrics_used,
                       "lyrics_changes": lyric_info.get("changes", []), "warnings": lyric_notes,
                       "processing_time": round(time.time() - started, 1)},
        })
    except BaseException as exc:  # noqa: BLE001
        _fail(task_id, exc)


def run_generate_task(task_id: str, req: GenerateRequest, instrumental: Optional[Path]) -> None:
    started = time.time()
    run_dir = OUTPUTS_DIR / task_id
    warnings: list[str] = []
    try:
        analysis = yue2_service.analyze_instrumental(instrumental) if instrumental else None
        # 譜面を使う場合は譜面のテンポを優先 (librosa 推定値と食い違うことがある)。
        style = yue2_service.suggest_style(
            req.style, analysis, req.abc_score if req.cot_mode != "off" else None)

        lyrics_used, lyric_notes, lyric_info = _prepare_lyrics(req.lyrics, req.normalize_lyrics, req.lyrics_kana)
        warnings += lyric_notes
        song = yue2_service.generate_song(
            style=style, lyrics=lyrics_used, cot=req.cot_mode, seed=req.seed,
            cfg_scale=req.cfg_scale, abc_score=req.abc_score,
            run_dir=run_dir, task_id=task_id, adopt_melody=req.adopt_instrumental_melody,
            vocal_octave_shift=req.vocal_octave_shift,
        )
        # ウォッチドッグが見ているのは YuE2 実行中だけ。以降の工程は境界ごとに中断を確認する。
        raise_if_cancelled(task_id)
        warnings += song.get("warnings", [])
        lyrics_fit: dict = {}
        if req.cot_mode != "off" and (song.get("abc_score") or "").strip():
            # 次のテイクのための目安: 歌った譜面の音符数と歌詞のモーラ数の釣り合い。
            fit_warnings, lyrics_fit = yue2_service.check_lyrics_fit(song["abc_score"], lyrics_used)
            warnings += fit_warnings
        if any((song.get("truncated") or {}).values()):
            warnings.append("生成上限に達したため曲が途中で切れています"
                            "(歌詞を短くするか、セクションを分けて生成してください)。")

        blend_mode = req.blend_mode
        if blend_mode == "hybrid" and instrumental is None:
            # /generate 側で弾いているので通常は来ない (防御的フォールバック)。
            warnings.append("元インストが無いため、YuE2 の完成曲をそのまま返しました (reimagine 相当)。")
            blend_mode = "reimagine"

        master_audio = song["audio_path"]
        final_audio = master_audio
        vocal_stem: Optional[Path] = None
        mix_info: dict = {}
        # 再ミックス (/remix) が元インストを引けるように残す。
        if instrumental is not None:
            (run_dir / "mix.json").write_text(json.dumps({
                "instrumental_path": str(instrumental),
                "instrumental_upload_id": req.instrumental_upload_id,
                "lyrics": lyrics_used,
                "abc_score": song.get("abc_score"),
                "abc_offset_seconds": req.abc_offset_seconds,
            }, ensure_ascii=False, indent=2), encoding="utf-8")

        separator_label: Optional[str] = None
        if blend_mode in ("hybrid", "vocal_only"):
            tasks[task_id]["stage"] = "歌声を分離中"
            tasks[task_id]["progress"] = max(int(tasks[task_id].get("progress", 0)), 96)
            separation = yue2_service.separate_vocal(master_audio, run_dir / "stems", task_id)
            if separation is None:
                warnings.append("歌声の分離に失敗したため、YuE2 の完成曲をそのまま返しました。")
                blend_mode = "reimagine"
            else:
                vocal_stem = separation.vocal_path
                separator_label = separation.label
                warnings += separation.warnings

        raise_if_cancelled(task_id)
        if blend_mode == "hybrid" and vocal_stem is not None and instrumental is not None:
            tasks[task_id]["stage"] = "歌い出しを合わせて元インストにミックス中"
            tasks[task_id]["progress"] = 98
            mix = yue2_service.overlay_on_instrumental(
                vocal_path=vocal_stem, instrumental_path=instrumental,
                out_path=run_dir / "hybrid_mix.wav",
                vocal_gain=req.vocal_gain, master=req.master,
                align_onset=req.align_onset, vocal_offset=req.vocal_offset,
                auto_level=req.auto_level, level_ratio=req.level_ratio,
                align_mode=req.align_mode, lyrics=lyrics_used, abc_score=song.get("abc_score"),
                abc_offset_seconds=req.abc_offset_seconds, tempo_correction=req.tempo_correction,
                task_id=task_id, aligned_vocal_path=run_dir / "vocal_aligned.wav",
            )
            final_audio = mix["path"]
            warnings += mix["warnings"]
            mix_info = {k: v for k, v in mix.items() if k not in ("path", "warnings")}
        elif blend_mode == "vocal_only" and vocal_stem is not None:
            final_audio = vocal_stem

        # 配信するファイルの実レートを読む。hybrid / vocal_only は分離モデルが 44.1kHz で
        # 書き出すため YuE2 の 48kHz とは一致しない (hybrid は元インストのレートに揃う)。
        delivered_rate = yue2_service.sample_rate_of(final_audio) or song["sample_rate"]
        if blend_mode != "reimagine" and delivered_rate != song["sample_rate"]:
            warnings.append(
                f"歌声分離モデルが 44.1kHz で書き出すため、最終音源は {delivered_rate} Hz です。"
                f"YuE2 の 48kHz をそのまま使いたい場合は Reimagine モード、または "
                f"「YuE2 オリジナル出力」を使ってください。")

        raise_if_cancelled(task_id)
        tasks[task_id]["stage"] = "配信用に変換中"
        playable = yue2_service.to_mp3(final_audio) or final_audio
        vocal_url = None
        if vocal_stem is not None:
            vocal_url = yue2_service.web_url(yue2_service.to_mp3(vocal_stem) or vocal_stem)
        aligned_url = None
        aligned_path = run_dir / "vocal_aligned.wav"
        if aligned_path.exists():
            aligned_url = yue2_service.web_url(yue2_service.to_mp3(aligned_path) or aligned_path)

        raise_if_cancelled(task_id)  # 中断済みの状態を completed で上書きしない
        tasks[task_id].update({
            "status": "completed", "progress": 100, "stage": "完了",
            "result": {
                "audio_url": yue2_service.web_url(playable),
                "master_url": yue2_service.web_url(master_audio),
                "lossless_url": yue2_service.web_url(final_audio),
                "vocal_url": vocal_url,
                "aligned_vocal_url": aligned_url,
                "abc_score": song["abc_score"],
                "seed": song["seed"],
                "cot_mode": song["cot_mode"],
                "blend_mode": blend_mode,
                "sample_rate": delivered_rate,
                "yue2_sample_rate": song["sample_rate"],
                "audio_seconds": song.get("audio_seconds"),
                "style_used": style,
                "analysis": analysis,
                "engine": "yue2-native",
                "model": (song.get("weights") or {}).get("model"),
                "truncated": song.get("truncated", {}),
                "yue2_timing": song.get("timing", {}),
                "mix": mix_info,
                "separator": separator_label,
                "lyrics_used": lyrics_used,
                "lyrics_changes": lyric_info.get("changes", []),
                "lyrics_fit": lyrics_fit,
                "warnings": warnings,
                "processing_time": round(time.time() - started, 1),
            },
        })
    except BaseException as exc:  # noqa: BLE001
        _fail(task_id, exc)


# ─── エンドポイント ──────────────────────────────────────────────────────────

@router.get("/health")
async def health(refresh: bool = False):
    """導入状況と GPU 診断。UI はこれを見てセットアップ案内か生成 UI かを出し分ける。"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, yue2_service.doctor, refresh)


@router.get("/presets")
async def presets():
    return {"presets": yue2_service.get_presets()}


@router.post("/upload")
async def upload_instrumental(audio: UploadFile = File(...)):
    """インスト音源を保存し、BPM・キー・尺を解析して返す (YuE2 は未使用・数秒)。"""
    ext = Path(audio.filename or "").suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"対応していない形式です: {audio.filename}。mp3 / wav / flac / ogg / aac / m4a")

    upload_id = yue2_service.new_task_id("inst").replace("inst_", "")
    dest = UPLOADS_DIR / f"{upload_id}{ext}"
    try:
        size = 0
        with open(dest, "wb") as handle:
            while chunk := await audio.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="ファイルが大きすぎます (最大 200MB)")
                handle.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    except Exception as exc:
        dest.unlink(missing_ok=True)
        logger.error(f"Upload failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"アップロードに失敗しました: {exc}")
    finally:
        await audio.close()

    loop = asyncio.get_running_loop()
    analysis = await loop.run_in_executor(None, yue2_service.analyze_instrumental, dest)
    return {"upload_id": upload_id, "upload_path": f"/uploads/yue2/{dest.name}", **analysis}


@router.post("/transcribe")
async def transcribe(req: TranscribeRequest, background_tasks: BackgroundTasks):
    """SheetSage2 でインストを採譜する (GPU・数分)。"""
    audio_path = _require_upload(req.upload_id)
    state = yue2_service.install_state()
    if not state["sheetsage2_ready"]:
        raise HTTPException(
            status_code=503,
            detail="SheetSage2 (インスト採譜) が未導入です。"
                   "`py -3.12 scripts/setup_yue2.py --stage sheetsage2` を実行してください。")
    task_id = yue2_service.new_task_id("yue2tr")
    _register(task_id, "yue2_transcribe", "採譜を開始します")
    background_tasks.add_task(run_transcribe_task, task_id, audio_path, req)
    return {"task_id": task_id}


@router.post("/plan")
async def plan(req: PlanRequest, background_tasks: BackgroundTasks):
    """YuE2 のプランナで ABC 譜を生成する (GPU・数分)。"""
    if req.cot_mode == "off":
        raise HTTPException(status_code=400, detail="cot=off ではプランを生成しません")
    if not req.style.strip() or not req.lyrics.strip():
        raise HTTPException(status_code=400, detail="スタイルと歌詞は必須です")
    _check_seed(req.seed)
    instrumental = _resolve_upload(req.instrumental_upload_id)
    task_id = yue2_service.new_task_id("yue2pl")
    _register(task_id, "yue2_plan", "プラン生成を開始します")
    background_tasks.add_task(run_plan_task, task_id, req, instrumental)
    return {"task_id": task_id}


TASK_ID = re.compile(r"yue2gen_[0-9a-f]{8}")


def _run_remix(req: RemixRequest) -> dict:
    run_dir = OUTPUTS_DIR / req.task_id
    stem = next(iter((run_dir / "stems").glob("*ocals*.wav")), None)
    if stem is None:
        raise FileNotFoundError("このタスクには歌声ステムがありません (hybrid / vocal_only で生成したものが対象)")
    meta: dict = {}
    if (run_dir / "mix.json").exists():
        meta = json.loads((run_dir / "mix.json").read_text(encoding="utf-8"))
    instrumental = _resolve_upload(req.instrumental_upload_id) if req.instrumental_upload_id else None
    if instrumental is None and meta:
        candidate = Path(meta.get("instrumental_path", ""))
        instrumental = candidate if candidate.exists() else _resolve_upload(meta.get("instrumental_upload_id"))
    if instrumental is None:
        raise FileNotFoundError("元インストが見つかりません。instrumental_upload_id を指定してください")
    # 歌詞基準の整列に使う歌詞・譜面・時刻差。リクエストで上書きでき、無ければ生成時の値を使う。
    lyrics = req.lyrics if req.lyrics and req.lyrics.strip() else meta.get("lyrics")
    abc_score = req.abc_score if req.abc_score and req.abc_score.strip() else meta.get("abc_score")
    if not abc_score:
        score_file = run_dir / "out" / "song" / "score.abc"
        abc_score = score_file.read_text(encoding="utf-8") if score_file.exists() else None
    abc_offset = req.abc_offset_seconds if req.abc_offset_seconds is not None else meta.get("abc_offset_seconds")
    # 以前のミックスを潰さず版を重ねる (聴き比べ用)。
    version = 1 + len(list(run_dir.glob("hybrid_mix_r*.wav")))
    out_path = run_dir / f"hybrid_mix_r{version}.wav"
    aligned_path = run_dir / f"vocal_aligned_r{version}.wav"
    mix = yue2_service.overlay_on_instrumental(
        vocal_path=stem, instrumental_path=instrumental, out_path=out_path,
        vocal_gain=req.vocal_gain, master=req.master,
        align_onset=req.align_onset, vocal_offset=req.vocal_offset,
        auto_level=req.auto_level, level_ratio=req.level_ratio,
        align_mode=req.align_mode, lyrics=lyrics, abc_score=abc_score,
        abc_offset_seconds=abc_offset, tempo_correction=req.tempo_correction,
        aligned_vocal_path=aligned_path,
    )
    playable = yue2_service.to_mp3(mix["path"]) or mix["path"]
    aligned_url = None
    if aligned_path.exists():
        aligned_url = yue2_service.web_url(yue2_service.to_mp3(aligned_path) or aligned_path)
    return {
        "task_id": req.task_id,
        "version": version,
        "audio_url": yue2_service.web_url(playable),
        "lossless_url": yue2_service.web_url(mix["path"]),
        "aligned_vocal_url": aligned_url,
        "sample_rate": mix["sample_rate"],
        "mix": {k: v for k, v in mix.items() if k not in ("path", "warnings")},
        "warnings": mix["warnings"],
    }


@router.post("/remix")
async def remix(req: RemixRequest):
    """歌声ステムを元インストに重ね直す。GPU 不要で数秒。歌い出しやレベルの微調整用。"""
    if not TASK_ID.fullmatch(req.task_id):
        raise HTTPException(status_code=400, detail=f"不正な task_id: {req.task_id}")
    if not (OUTPUTS_DIR / req.task_id).exists():
        raise HTTPException(status_code=404, detail=f"タスクの出力が見つかりません: {req.task_id}")
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, _run_remix, req)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logger.error(f"Remix failed for {req.task_id}: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"再ミックスに失敗しました: {exc}")


@router.post("/generate")
async def generate(req: GenerateRequest, background_tasks: BackgroundTasks):
    """YuE2 で楽曲を生成し、選んだモードで仕上げる (GPU・数分〜数十分)。"""
    if not req.style.strip() or not req.lyrics.strip():
        raise HTTPException(status_code=400, detail="スタイルと歌詞は必須です")
    if req.cot_mode not in ("melody", "full", "off"):
        raise HTTPException(status_code=400, detail="cot_mode は melody / full / off のいずれかです")
    if req.blend_mode not in ("hybrid", "reimagine", "vocal_only"):
        raise HTTPException(status_code=400,
                            detail="blend_mode は hybrid / reimagine / vocal_only のいずれかです")
    if req.cot_mode == "off" and (req.abc_score or "").strip():
        raise HTTPException(status_code=400,
                            detail="ABC 譜を使う場合は cot_mode を melody または full にしてください")
    _check_seed(req.seed)
    state = yue2_service.install_state()
    if not state["yue2_ready"]:
        raise HTTPException(
            status_code=503,
            detail="YuE2 本体が未導入です。`py -3.12 scripts/setup_yue2.py` を実行してください。")
    instrumental = _resolve_upload(req.instrumental_upload_id)
    if req.blend_mode == "hybrid" and instrumental is None:
        raise HTTPException(status_code=400,
                            detail="hybrid ミックスには元インストのアップロードが必要です")
    task_id = yue2_service.new_task_id("yue2gen")
    _register(task_id, "yue2_generate", "YuE2 生成を開始します")
    background_tasks.add_task(run_generate_task, task_id, req, instrumental)
    return {"task_id": task_id}
