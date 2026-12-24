from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from .config import settings


def allowed_origins() -> list[str]:
    """The UI's address, by either of the two names this PC has for itself."""
    origin = settings.frontend_origin.rstrip("/")
    return list(dict.fromkeys([origin, origin.replace("//localhost", "//127.0.0.1")]))


def setup_cors(app: FastAPI):
    origins = allowed_origins()
    own_pages = {*origins, *(f"http://{host}:{settings.backend_port}" for host in ("localhost", "127.0.0.1"))}      # + /docs

    # CORS only keeps other sites from reading the answers; a form on any web page can still POST here.
    # Browsers name the page in Origin; tools such as curl send none and are let through.
    @app.middleware("http")
    async def refuse_other_sites(request, call_next):
        origin = request.headers.get("origin")
        if origin and origin not in own_pages and request.method not in ("GET", "HEAD", "OPTIONS"):
            return JSONResponse(status_code=403, content={"detail": f"Requests from {origin} are not accepted."})
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
