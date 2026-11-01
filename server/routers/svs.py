import logging
from typing import Optional

from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException

from core.config import settings
from core.utils import resolve_web_path
from svs_melody import BARS_PER_LINE_CHOICES
from svs_service import DEFAULT_VOCAL_LEVEL_DB, MELODY_SOURCES, SVSService

logger = logging.getLogger("SunoArchitect.SVSRouter")

router = APIRouter(prefix="/svs", tags=["svs"])

# 最小修正として settings.output_dir をそのまま渡す (URL 生成ロジックと一致させるため)
svs_service = SVSService(
    upload_dir=str(settings.upload_dir),
    output_dir=str(settings.output_dir),
)

class SVSGenerateRequest(BaseModel):
    file_url: str
    lyrics: str
    # auto: 歌が採れていれば歌 (仮歌をなぞる)、無ければ楽器の主旋律 / instrumental / vocal
    melody_source: str = "auto"
    # 歌詞 1 行に使う小節数。省略時は歌詞の長さとテンポから自動で決める
    bars_per_line: Optional[int] = None
    # 歌声を伴奏よりどれだけ前に出すか (dB)
    vocal_level_db: float = Field(DEFAULT_VOCAL_LEVEL_DB, ge=-12.0, le=12.0)

@router.get("/health")
async def svs_health():
    """音源・採譜モデル・漢字の読みの導入状況 (UI が生成前に案内を出すため)。"""
    return svs_service.health()

@router.post("/generate")
async def generate_svs(request: SVSGenerateRequest):
    try:
        if not request.lyrics.strip():
            raise HTTPException(status_code=400, detail="歌詞を入力してください")
        if request.melody_source not in MELODY_SOURCES:
            raise HTTPException(status_code=400,
                                detail="melody_source は auto / instrumental / vocal のいずれかです")
        if request.bars_per_line is not None and request.bars_per_line not in BARS_PER_LINE_CHOICES:
            raise HTTPException(status_code=400, detail="bars_per_line は 1 / 2 / 4 / 8 のいずれかです")

        # resolve_web_path は /uploads/ や /outputs/ をローカルパスに変換する
        try:
            file_path = resolve_web_path(request.file_url)
        except ValueError:
            # uploads / outputs の外を指すパス ("../" など)。利用者の入力の誤りなので 400。
            raise HTTPException(status_code=400, detail="file_url が不正です")

        if not file_path.exists():
            raise HTTPException(status_code=404, detail=f"Audio file not found: {request.file_url}")

        task_id = await svs_service.start_task(
            file_path=str(file_path),
            lyrics=request.lyrics,
            melody_source=request.melody_source,
            bars_per_line=request.bars_per_line,
            vocal_level_db=request.vocal_level_db,
        )

        return {"task_id": task_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"SVS generate failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/status/{task_id}")
async def get_svs_status(task_id: str):
    task = svs_service.get_task_status(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task

@router.post("/cancel/{task_id}")
async def cancel_svs_task(task_id: str):
    success = svs_service.cancel_task(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"status": "success", "message": f"Task {task_id} cancelled"}
