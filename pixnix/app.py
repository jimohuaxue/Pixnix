import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from . import preferences, storage
from .search import SearchIndex

ROOT = Path(__file__).resolve().parents[1]


def create_app(home=None):
    shelf = storage.open_library(
        Path(home or os.environ.get("PIXNIX_HOME", ROOT / "data"))
    )
    index = SearchIndex(shelf.path)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            index.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    index.routes(app)

    @app.middleware("http")
    async def local(request: Request, call_next):
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        api = request.url.path.startswith("/api/")
        if (
            request.url.hostname not in ("localhost", "127.0.0.1")
            or (api and origin and origin != f"{request.url.scheme}://{host}")
            or (api and request.headers.get("sec-fetch-site") == "cross-site")
            or (
                request.method not in ("GET", "HEAD")
                and request.headers.get("x-pixnix") != "1"
            )
        ):
            return JSONResponse({"detail": "仅接受本机同源请求"}, status_code=403)
        if int(request.headers.get("content-length", "0")) > 100 * 1024 * 1024:
            return JSONResponse({"detail": "文件过大，单次限 100 MB"}, status_code=413)
        if api and storage.location(shelf.profile)["path"] != str(shelf.home):
            return JSONResponse(
                {"detail": "文献库位置已切换，请重启此 Pixnix 服务。"}, status_code=409
            )
        if request.url.path in {
            "/api/discover",
            "/api/open-access",
            "/api/models",
            "/api/model-info",
            "/api/test-model",
            "/api/translate",
            "/api/vision",
            "/api/ask",
            "/api/ask-pdf",
            "/api/evidence/suggest",
            "/api/research/answer",
            "/api/metadata-match/preview",
            "/api/metadata-match/pick",
            "/api/library-ai/suggest",
            "/api/library-ai/chat",
        }:
            token = preferences.active.set(preferences.read(shelf.profile))
            try:
                response = await call_next(request)
            finally:
                preferences.active.reset(token)
        else:
            response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if api:
            response.headers["Cache-Control"] = "no-store"
        if not request.url.path.startswith("/word/"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
            )
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        message = (
            error.errors()[0]["msg"]
            if isinstance(error, ValidationError)
            else str(error)
        )
        return JSONResponse({"detail": message[:400]}, status_code=400)

    @app.get("/api/papers")
    def papers():
        with shelf.db() as db:
            rows = shelf.list_papers(db)
        # Summaries contain only JSON values; don't traverse the whole tree twice.
        return JSONResponse(rows)

    @app.post("/api/papers")
    def add(data: dict):
        with shelf.db(True) as db:
            paper = shelf.save(db, data)
            projects.on_import(db, data.get('project'), [paper['id']])
            return paper

    @app.patch("/api/papers/{pid}")
    def update(pid: str, data: dict):
        with shelf.db(True) as db:
            return shelf.save(db, data, pid)

    from . import (
        backups,
        comparisons,
        notebooks,
        open_access,
        organize,
        projects,
        reading,
        research_notes,
        styles,
        trash,
    )

    projects.routes(app, shelf)
    comparisons.routes(app, shelf)
    research_notes.routes(app, shelf)
    open_access.routes(app, shelf)
    trash.routes(app, shelf)

    storage.routes(app, shelf)
    styles.routes(app, shelf)
    preferences.routes(app, shelf)
    notebooks.routes(app, shelf)

    backups.routes(app, shelf)

    organize.routes(app, shelf)

    reading.routes(app, shelf)
    from . import speech

    speech.routes(app, shelf)
    from . import ai, reflow

    plan = reflow.routes(app, shelf)
    ai.routes(app, shelf, plan)
    from . import files

    files.routes(app, shelf)
    if (ROOT / "word").is_dir():
        app.mount("/word", StaticFiles(directory=ROOT / "word"), name="word")
    if (ROOT / "dist").is_dir():
        app.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="ui")
    return app
