import logging
import shutil
from fastapi import FastAPI
from core.config import settings
from core.cors import setup_cors
from core.static_files import setup_static_files
from routers import tasks, acestep, files, suno, gemini, svs, yue2 as yue2_router, acemusic as acemusic_router, song_vocal
from core.jobs import finished_jobs, gpu_slot
from core.state import tasks as task_state
import acestep_service
import gpu_lease_holder

# Initialize logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("SunoArchitect")

app = FastAPI(title="Suno AI Backend", version="1.0.0")

@app.on_event("startup")
async def startup_event():
    # P1: FFmpeg check
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path:
        logger.info(f"FFmpeg found at: {ffmpeg_path}")
    else:
        logger.warning("FFmpeg NOT found in PATH. Audio transcoding (transcode_to_mp3) will fail!")
    app.state.stop_saving_jobs = finished_jobs.start()

@app.on_event("shutdown")
async def shutdown_event():
    app.state.stop_saving_jobs.set()
    finished_jobs.save_new()

# Hold the workspace-wide GPU lease while this backend generates; refuse to start a GPU job while someone else holds it
# (2026-12-06, workspace judgment 15. server/gpu_lease_holder.py)
gpu_activity = gpu_lease_holder.install(
    app, task_state, in_use=lambda: gpu_slot.holder is not None or acestep_service.active_jobs() > 0)
gpu_slot.other_gpu_work = lambda: acestep_service.active_jobs() > 0
gpu_slot.claim = gpu_activity.claim
gpu_slot.released = gpu_activity.finished

# Setup CORS
setup_cors(app)

# Setup Static Files
setup_static_files(app)

# Include Routers
app.include_router(tasks.router)
app.include_router(acestep.router)
app.include_router(files.router)
app.include_router(suno.router)
app.include_router(gemini.router)
app.include_router(svs.router)
app.include_router(yue2_router.router)
app.include_router(acemusic_router.router)
app.include_router(song_vocal.router)

@app.get("/")
async def root():
    return {
        "message": "Suno Architect API is active",
        "version": "1.0.0",
        "docs": "/docs"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.backend_host, port=settings.backend_port)
