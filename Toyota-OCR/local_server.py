"""Serviciu local pentru fluxul Toyota cu OpenAI opțional, OCR Windows, Demo și SQLite."""
from contextlib import asynccontextmanager
import asyncio
import base64
import os
from pathlib import Path
import sqlite3
import secrets

from fastapi import BackgroundTasks, Depends, FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
import uvicorn

from budget import Ledger
from budget_panel import panel
from domain import Confirm, Start, Update
from dkv_points import SetDkvReference
from compact_review import AcceptGroup
from openai_orders import MAX_PAGES, MODEL, OpenAIOrders, ServiceError, recognition_plan
from local_store import ImportErrorResponse, Store
from pilot import SETTINGS, sample_result
from pdf_worker import process_pdf, OcrError
from routing import Plan, decision, plan

BASE = "/api/v1/toyota"
HOSTS = {"localhost:8765", "127.0.0.1:8765"}
ORIGINS = {f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (5173, 8765)}


async def body(request: Request):
    pdf = request.url.path == BASE + "/imports"
    expected = "application/pdf" if pdf else "application/json"
    if request.headers.get("content-type", "").split(";")[0] != expected:
        raise ImportErrorResponse(415, "NOT_PDF" if pdf else "JSON_REQUIRED", f"Format așteptat · {expected}")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > SETTINGS.max_bytes:
            raise ImportErrorResponse(413, "FILE_TOO_LARGE", "Cererea depășește 10 MiB.")
        data.extend(chunk)
    return bytes(data)


def decode(model, data):
    try:
        return model.model_validate_json(data)
    except ValidationError:
        raise ImportErrorResponse(422, "INVALID_BODY", "Cererea nu respectă schema.")


def create_app(directory, *, config=None, session_token=None, web_dist=None):
    ledger = Ledger(directory / "tokens.sqlite3")
    provider = OpenAIOrders(config, ledger) if config is not None else None
    if provider and not session_token:
        raise ValueError("PRIVATE_SESSION_REQUIRED")
    store = Store(directory / "imports.sqlite3", provider)

    @asynccontextmanager
    async def lifespan(app):
        store.resume(local=False)
        recovery = asyncio.create_task(asyncio.to_thread(store.resume, local=True))
        try:
            yield
        finally:
            await recovery

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_only(request, call_next):
        origin = request.headers.get("origin")
        if request.headers.get("host") not in HOSTS or (origin is not None and origin not in ORIGINS):
            return Response(status_code=403)
        if provider:
            # Aplicație locală, un singur operator. Linkul din lansator deschide sesiunea.
            if request.scope["path"] == "/" or request.scope["path"].startswith("/api/"):
                value = request.headers.get("x-toyota-session", "")
                if not value.isascii() or not secrets.compare_digest(value, session_token):
                    return JSONResponse({"code": "SESSION_REQUIRED", "message":
                        "Redeschide aplicația din linkul afișat de PORNESTE-OPENAI.bat.", "issues": []},
                        status_code=403)
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(ImportErrorResponse)
    async def problem(request, exc):
        return JSONResponse(exc.problem.model_dump(), status_code=exc.status)

    @app.exception_handler(sqlite3.Error)
    async def database_unavailable(request, exc):
        return JSONResponse({"code": "STORAGE_UNAVAILABLE", "message": "Baza de date locală este indisponibilă.", "issues": []}, status_code=503)

    @app.get(BASE + "/settings")
    def settings():
        flags = {"local_ocr": os.name == "nt"}
        if provider:
            flags.update(mode="private", external_processing=True, may_incur_cost=True,
                         openai_configured=provider.config.configured, openai_model=MODEL.name,
                         openai_models=provider.models, openai_max_pages=MAX_PAGES)
        return SETTINGS.model_copy(update=flags)

    @app.post(BASE + "/openai/check")
    def check_openai():
        if not provider:
            raise ImportErrorResponse(403, "PRIVATE_ONLY", "Pornește PORNESTE-OPENAI.bat.")
        try:
            return provider.check_access()
        except ServiceError as exc:
            raise ImportErrorResponse(503, str(exc), "Accesul la model nu a putut fi verificat.")

    @app.get(BASE + "/storage")
    def storage():
        return {"storage": "sqlite"}

    @app.get(BASE + "/budget")
    def budget():
        try:
            return ledger.report()
        except (ValueError, sqlite3.Error, OSError):
            raise ImportErrorResponse(503, "LEDGER_UNAVAILABLE", "Bugetul nu poate fi verificat.")

    @app.get("/")
    def budget_page():
        try:
            snapshot = budget()
        except ImportErrorResponse:
            snapshot = None
        return HTMLResponse(panel(snapshot), headers={"Content-Security-Policy":
            "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})

    @app.post(BASE + "/imports")
    def upload(data: bytes = Depends(body), mode: str = "demo"):
        if mode == "local_review" and os.name != "nt":
            raise ImportErrorResponse(422, "OCR_WINDOWS_REQUIRED", "OCR local necesită Windows.")
        status, job = store.upload(data, mode)
        return JSONResponse(job.model_dump(), status_code=status)

    @app.get(BASE + "/imports/{job_id}")
    def get(job_id: str):
        return store.get(job_id)

    @app.get(BASE + "/imports/{job_id}/catalog/{order_index}")
    def catalog(job_id: str, order_index: int):
        return store.catalog(job_id, order_index)

    @app.get(BASE + "/imports/{job_id}/dkv-points")
    def dkv_review(job_id: str):
        return store.dkv_review(job_id)

    @app.put(BASE + "/imports/{job_id}/dkv-points")
    def set_dkv_reference(job_id: str, data: bytes = Depends(body)):
        return store.dkv_review(job_id, decode(SetDkvReference, data))

    @app.get(BASE + "/imports/{job_id}/plan")
    def get_plan(job_id: str, model: str | None = None):
        job = store.get(job_id)
        if job.mode == "private":
            try:
                return recognition_plan(job, provider.resolve(model) if model is not None else MODEL)
            except ServiceError as exc:
                raise ImportErrorResponse(422, str(exc), 'Verifică accesul la modelul ales.')
        if model is not None:
            raise ImportErrorResponse(422, 'LOCAL_ONLY', 'Modelul este disponibil doar în modul OpenAI.')
        if job.mode == "local_review":
            return Plan(basis="original_ocr", external_call=False, items=[
                decision("local", range(1, job.page_count + 1), [], ["WINDOWS_OCR"])])
        return plan(job.extraction or sample_result())

    @app.get(BASE + "/imports/{job_id}/source")
    def source(job_id: str):
        return Response(store.source(job_id), media_type="application/pdf")

    @app.get(BASE + "/imports/{job_id}/preview/{page}")
    def preview(job_id: str, page: int):
        job = store.get(job_id)
        if job.mode != "private" or not 1 <= page <= job.page_count:
            raise ImportErrorResponse(422, "INVALID_PAGES", "Pagina nu este disponibilă.")
        try:
            image = process_pdf(store.source(job_id), render=[page])[0]
            return Response(base64.b64decode(image), media_type="image/jpeg")
        except OcrError:
            raise ImportErrorResponse(422, "RENDER_FAILED", "Imaginea nu poate fi pregătită local.")

    @app.post(BASE + "/imports/{job_id}/recognize", status_code=202)
    def recognize(job_id: str, background: BackgroundTasks, data: bytes = Depends(body)):
        job = store.apply(job_id, decode(Start, data))
        background.add_task(store.finish, job_id, job.revision)
        return job

    @app.get(BASE + "/imports/{job_id}/compact-review")
    def compact(job_id: str):
        return store.compact(job_id)

    @app.put(BASE + "/imports/{job_id}/compact-review")
    def accept_group(job_id: str, data: bytes = Depends(body)):
        return store.apply(job_id, decode(AcceptGroup, data))

    @app.put(BASE + "/imports/{job_id}/draft")
    def save(job_id: str, data: bytes = Depends(body)):
        return store.apply(job_id, decode(Update, data))

    @app.post(BASE + "/imports/{job_id}/confirm")
    def confirm(job_id: str, data: bytes = Depends(body)):
        return store.apply(job_id, decode(Confirm, data))

    if web_dist is not None:
        # Doar bundle-ul web, niciodată directorul părinte, PDF-urile locale sau .env.
        app.mount("/assets", StaticFiles(directory=web_dist / "assets"), name="assets")

        @app.get("/toyota/import")
        def index():
            return FileResponse(web_dist / "index.html", media_type="text/html", headers={
                "Content-Security-Policy": "default-src 'self'; connect-src 'self'; img-src 'self' data: blob:; "
                "worker-src 'self' blob:; style-src 'self' 'unsafe-inline'; object-src 'none'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            })

        @app.get("/Toyota-DEMO.pdf")
        def demo_pdf():
            return FileResponse(web_dist / "Toyota-DEMO.pdf", media_type="application/pdf")

        @app.get("/toyota.svg")
        def icon():
            return FileResponse(web_dist / "toyota.svg", media_type="image/svg+xml")

    return app


if __name__ == "__main__":
    directory = Path(os.environ.get("TOYOTA_OCR_DATA") or Path(__file__).with_name("data"))
    uvicorn.run(create_app(directory), host="127.0.0.1", port=8765, access_log=False, proxy_headers=False)
