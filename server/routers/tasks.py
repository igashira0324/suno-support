from fastapi import APIRouter, HTTPException
from core.jobs import find_job
from core.state import TERMINAL_STATUSES, tasks

router = APIRouter(prefix="/task", tags=["tasks"])

@router.get("/{task_id}")
async def get_task_status(task_id: str):
    """Retrieves the status and results of a background task."""
    job = find_job(task_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return job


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
