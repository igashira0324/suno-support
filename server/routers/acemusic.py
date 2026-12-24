"""ACE Music v1 Flash.

  GET  /api/acemusic/health    installed or not, and what is missing
  POST /api/acemusic/generate  start a song; poll GET /task/{id}, cancel with POST /task/{id}/cancel
"""

import logging
import secrets
import uuid
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, Field

import acemusic_service
from core.jobs import finish
from core.state import tasks

logger = logging.getLogger("SunoArchitect.AceMusicRouter")

router = APIRouter(prefix="/api/acemusic", tags=["ACE Music"])


class GenerateRequest(BaseModel):
    caption: str
    lyrics: str = ""
    duration: Optional[float] = Field(None, ge=10, le=600, description="seconds; omitted = the model decides")
    seed: Optional[int] = Field(None, ge=0, le=2**32 - 1)
    abc: bool = False


@router.get("/health")
def health():
    missing = acemusic_service.missing_parts()
    return {"ready": not missing, "missing": missing}


def _run(task_id: str, request: GenerateRequest, seed: int) -> None:
    try:
        result = acemusic_service.generate(task_id, request.caption.strip(), request.lyrics.strip(),
                                           request.duration, seed, request.abc)
        finish(task_id, "completed", progress=100, stage="完了", result={**result, "seed": seed})
    except InterruptedError:
        tasks[task_id].update(status="cancelled", stage="中断しました")
    except Exception as error:
        logger.exception("ACE Music generation failed")
        finish(task_id, "failed", error=str(error))


@router.post("/generate")
def generate(request: GenerateRequest, background: BackgroundTasks):
    if not request.caption.strip():
        raise HTTPException(status_code=400, detail="曲の説明を入力してください")
    if len(request.caption.strip()) + len(request.lyrics.strip()) > acemusic_service.MAX_TEXT:
        raise HTTPException(status_code=400, detail=f"説明と歌詞は合わせて {acemusic_service.MAX_TEXT} 文字までです")
    missing = acemusic_service.missing_parts()
    if missing:
        raise HTTPException(status_code=503, detail="ACE Music が未導入です: " + ", ".join(missing))
    seed = request.seed if request.seed is not None else secrets.randbits(32)
    task_id = str(uuid.uuid4())
    tasks[task_id] = {"status": "processing", "type": "acemusic", "progress": 0, "stage": "準備中"}
    background.add_task(_run, task_id, request, seed)
    return {"task_id": task_id}
