from fastapi import APIRouter, HTTPException
from core.state import tasks

router = APIRouter(prefix="/task", tags=["tasks"])

# 終了済みのタスクを "cancelled" に書き換えると、完成した結果が UI から隠れてしまう。
TERMINAL_STATUSES = {"completed", "success", "failed", "error", "cancelled"}

@router.get("/{task_id}")
async def get_task_status(task_id: str):
    """Retrieves the status and results of a background task."""
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    return tasks[task_id]
@router.post("/{task_id}/cancel")
async def cancel_task(task_id: str):
    """Requests cancellation of a background task."""
    if task_id in tasks:
        status = tasks[task_id].get("status")
        if status in TERMINAL_STATUSES:
            return {"message": f"Task already {status}"}
        tasks[task_id]["status"] = "cancelled"
        return {"message": "Cancellation requested"}
    raise HTTPException(status_code=404, detail="Task not found")
