"""The web server: REST API, the WebSocket for live events, and the built dashboard (Nuxt).

Only listens on 127.0.0.1 (see config). Start with ``python -m rtda``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from rtda import __version__
from rtda.audio.sources import AudioUnavailable, default_selection, list_sources
from rtda.config import RUNTIME_SETTINGS, Settings, load_settings, save_runtime_settings, setup_logging
from rtda.documents.ingest import UnsupportedDocument
from rtda.events import EventBus
from rtda.pipeline import Assistant

log = logging.getLogger(__name__)
MAX_UPLOAD = 50 * 1024 * 1024
STARTED = time.time()  # when this process loaded the code (launchers compare it with the files)


class SourceChoice(BaseModel):
    name: str
    speaker: str = "Gegenüber"


class SessionRequest(BaseModel):
    sources: list[SourceChoice] = []
    audio_file: str | None = None  # play a file in instead (tests, demo)
    file_speed: float = 1.0


class SettingsUpdate(BaseModel):
    whisper_model: str | None = None
    min_score: float | None = None
    max_matches: int | None = None
    claude_enabled: bool | None = None
    log_content: bool | None = None
    partial_results: bool | None = None


class SearchRequest(BaseModel):
    text: str


WHISPER_MODELS = ["tiny", "base", "small", "medium", "large-v3-turbo", "large-v3"]
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
SHUTDOWN_HEADER = "x-rtda-launcher"  # only programs send it; a web page cannot without CORS (there is none)


class LocalOriginOnly:
    """Refuse requests a browser sends on behalf of another web site (Origin not localhost).

    Without this, any page open in the browser could upload documents to the assistant, start a
    recording or read events. Requests without Origin (curl, the Job Scraper's launcher) pass."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            origin = dict(scope.get("headers") or []).get(b"origin", b"").decode("latin-1")
            if origin and origin != "null":
                try:
                    host = urlsplit(origin).hostname or ""
                except ValueError:
                    host = ""
                if host not in LOCAL_HOSTS:
                    log.warning("request from %s refused", origin)
                    if scope["type"] == "websocket":
                        await send({"type": "websocket.close", "code": 1008})
                        return
                    await send({"type": "http.response.start", "status": 403,
                                "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
                    await send({"type": "http.response.body", "body": "Nur von diesem Rechner.".encode()})
                    return
        await self.app(scope, receive, send)


def create_app(settings: Settings | None = None, index_in_background: bool = True) -> FastAPI:
    settings = settings or load_settings()
    bus = EventBus()
    assistant = Assistant(settings, bus)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        bus.bind(asyncio.get_running_loop())
        if index_in_background:
            threading.Thread(target=assistant.index_documents, name="indexing", daemon=True).start()
        else:
            assistant.index_documents()
        yield
        assistant.shutdown()

    app = FastAPI(title="Real-Time Document Assistant", version=__version__, lifespan=lifespan)
    app.add_middleware(LocalOriginOnly)
    app.state.assistant = assistant
    app.state.settings = settings
    app.state.server = None  # the uvicorn server (run()), for /api/shutdown

    # ------------------------------------------------------------ status
    @app.get("/api/health")
    def health() -> dict:
        """For launchers: which process this is, since when it runs (older than the code files: restart
        it) and whether it is recording (then a restart would cut off a conversation)."""
        return {"ok": True, "version": __version__, "pid": os.getpid(), "started": STARTED,
                "recording": bool(assistant.status.get("recording")), "transcript": len(assistant.transcript)}

    @app.post("/api/shutdown")
    async def shutdown(request: Request) -> dict:
        """End the assistant (the launcher restarts an outdated one; works the same on Windows and Linux).
        Needs the header ``X-RTDA-Launcher`` - a web page cannot send it."""
        if request.headers.get(SHUTDOWN_HEADER) != "1":
            raise HTTPException(403, "only for the launcher")
        await asyncio.to_thread(assistant.stop_session)
        server = app.state.server
        if server is not None:
            asyncio.get_running_loop().call_later(0.3, setattr, server, "should_exit", True)
        log.info("shutdown requested")
        return {"stopping": True}

    @app.get("/api/state")
    def state() -> dict:
        return assistant.snapshot()

    # ------------------------------------------------------------ audio
    @app.get("/api/audio/sources")
    def audio_sources() -> dict:
        try:
            sources = list_sources(settings.audio_backend)
        except AudioUnavailable as error:
            raise HTTPException(503, f"Audio nicht verfügbar: {error}") from error
        return {"sources": [source.to_dict() for source in sources], "suggested": default_selection(sources)}

    @app.post("/api/session/start")
    def start_session(request: SessionRequest) -> dict:
        try:
            assistant.start_session([s.model_dump() for s in request.sources], request.audio_file, request.file_speed)
        except (ValueError, RuntimeError) as error:
            raise HTTPException(400, str(error)) from error
        return assistant.status

    @app.post("/api/session/stop")
    def stop_session() -> dict:
        assistant.stop_session()
        return assistant.status

    # ------------------------------------------------------------ documents
    @app.get("/api/documents")
    def documents() -> list[dict]:
        return [document.to_dict(with_segments=False) for document in assistant.store.all()]

    @app.post("/api/documents")
    async def upload(files: list[UploadFile] = File(...)) -> list[dict]:
        imported = []
        for upload in files:
            data = await upload.read(MAX_UPLOAD + 1)
            if len(data) > MAX_UPLOAD:
                raise HTTPException(413, f"{upload.filename}: größer als 50 MB")
            try:
                document = await asyncio.to_thread(assistant.add_document, data, upload.filename or "Dokument")
            except UnsupportedDocument as error:
                raise HTTPException(415, f"{upload.filename}: {error}") from error
            imported.append(document.to_dict(with_segments=False))
        return imported

    @app.get("/api/documents/{document_id}")
    def document(document_id: str) -> dict:
        found = assistant.store.get(document_id)
        if found is None:
            raise HTTPException(404, "Dokument nicht gefunden")
        return found.to_dict()

    @app.delete("/api/documents/{document_id}")
    def delete_document(document_id: str) -> dict:
        try:
            removed = assistant.remove_document(document_id)
        except KeyError as error:
            raise HTTPException(404, "Dokument nicht gefunden") from error
        if not removed:
            raise HTTPException(404, "Dokument nicht gefunden")
        return {"removed": document_id}

    @app.get("/api/documents/{document_id}/pages/{page}.png")
    def page_image(document_id: str, page: int) -> FileResponse:
        try:
            path = assistant.store.page_image(document_id, page)
        except KeyError as error:
            raise HTTPException(404, "Seite nicht gefunden") from error
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "max-age=3600"})

    # ------------------------------------------------------------ search, transcript
    @app.post("/api/search")
    def search(request: SearchRequest) -> dict:
        if not request.text.strip():
            raise HTTPException(400, "Leere Suche")
        return assistant.manual_search(request.text)

    @app.post("/api/transcript/clear")
    def clear() -> dict:
        assistant.clear_transcript()
        return {"cleared": True}

    @app.get("/api/transcript/export", response_class=PlainTextResponse)
    def export() -> PlainTextResponse:
        return PlainTextResponse(assistant.export_transcript(), headers={
            "Content-Disposition": 'attachment; filename="transkript.txt"'})

    # ------------------------------------------------------------ settings
    @app.get("/api/settings")
    def get_settings() -> dict:
        return {**{key: getattr(settings, key) for key in RUNTIME_SETTINGS}, "whisper_models": WHISPER_MODELS,
                "save_audio": settings.save_audio, "embedding_model": settings.embedding_model,
                "claude_model": settings.claude_model}

    @app.put("/api/settings")
    def put_settings(update: SettingsUpdate) -> dict:
        changes = update.model_dump(exclude_none=True)
        if "whisper_model" in changes and changes["whisper_model"] not in WHISPER_MODELS:
            raise HTTPException(400, f"Unbekanntes Modell: {changes['whisper_model']}")
        if "min_score" in changes and not 0 <= changes["min_score"] <= 1:
            raise HTTPException(400, "Schwellwert muss zwischen 0 und 1 liegen")
        if "max_matches" in changes and not 1 <= changes["max_matches"] <= 30:
            raise HTTPException(400, "Trefferzahl muss zwischen 1 und 30 liegen")
        for key, value in changes.items():
            setattr(settings, key, value)
        save_runtime_settings(settings)
        log.info("settings changed: %s", ", ".join(sorted(changes)))
        return get_settings()

    # ------------------------------------------------------------ live events
    @app.websocket("/ws")
    async def websocket(socket: WebSocket) -> None:
        await socket.accept()
        queue = bus.subscribe()
        try:
            await socket.send_json({"type": "snapshot", "data": assistant.snapshot()})

            async def receive() -> None:
                while True:
                    message = await socket.receive_json()
                    if message.get("type") == "search" and str(message.get("text", "")).strip():
                        await asyncio.to_thread(assistant.manual_search, str(message["text"]))

            receiver = asyncio.create_task(receive())
            try:
                while True:
                    getter = asyncio.create_task(queue.get())
                    done, _pending = await asyncio.wait({getter, receiver}, return_when=asyncio.FIRST_COMPLETED)
                    if receiver in done:
                        getter.cancel()
                        receiver.result()  # raises WebSocketDisconnect
                        break
                    await socket.send_json(getter.result())
            finally:
                receiver.cancel()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            bus.unsubscribe(queue)

    # ------------------------------------------------------------ dashboard
    frontend = Path(settings.frontend_dir)
    if (frontend / "index.html").is_file():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="dashboard")
    else:
        @app.get("/", response_class=HTMLResponse)
        def no_dashboard() -> str:
            return ("<h1>Real-Time Document Assistant</h1><p>Das Dashboard ist noch nicht gebaut: "
                    "<code>cd frontend &amp;&amp; npm install &amp;&amp; npm run generate</code></p>")

    return app


def run() -> None:
    import uvicorn

    settings = load_settings()
    setup_logging(settings)
    if settings.host not in ("127.0.0.1", "localhost", "::1"):
        log.warning("listening on %s: the dashboard is reachable from other computers", settings.host)
    log.info("Real-Time Document Assistant %s on http://%s:%d", __version__, settings.host, settings.port)
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning"))
    app.state.server = server
    server.run()
