"""Serviciu local pentru fluxul Toyota cu Demo, OCR Windows și persistență SQLite."""
from contextlib import asynccontextmanager
import asyncio
import os
from pathlib import Path
import sqlite3

from fastapi import BackgroundTasks, Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import ValidationError
import uvicorn

from budget import Ledger
from budget_panel import panel
from domain import Confirm, Start, Update
from local_store import ImportErrorResponse, Store
from pilot import SETTINGS, sample_result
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


def create_app(directory):
    store = Store(directory / "imports.sqlite3")
    ledger = Ledger(directory / "tokens.sqlite3")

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
        response = await call_next(request)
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
        return SETTINGS.model_copy(update={"local_ocr": os.name == "nt"})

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

    @app.get(BASE + "/imports/{job_id}/plan")
    def get_plan(job_id: str):
        job = store.get(job_id)
        if job.mode == "local_review":
            return Plan(basis="original_ocr", external_call=False, items=[
                decision("local", range(1, job.page_count + 1), [], ["WINDOWS_OCR"])])
        return plan(job.extraction or sample_result())

    @app.get(BASE + "/imports/{job_id}/source")
    def source(job_id: str):
        return Response(store.source(job_id), media_type="application/pdf")

    @app.post(BASE + "/imports/{job_id}/recognize", status_code=202)
    def recognize(job_id: str, background: BackgroundTasks, data: bytes = Depends(body)):
        job = store.apply(job_id, decode(Start, data))
        background.add_task(store.finish, job_id)
        return job

    @app.put(BASE + "/imports/{job_id}/draft")
    def save(job_id: str, data: bytes = Depends(body)):
        return store.apply(job_id, decode(Update, data))

    @app.post(BASE + "/imports/{job_id}/confirm")
    def confirm(job_id: str, data: bytes = Depends(body)):
        return store.apply(job_id, decode(Confirm, data))

    return app


if __name__ == "__main__":
    directory = Path(os.environ.get("TOYOTA_OCR_DATA") or Path(__file__).with_name("data"))
    uvicorn.run(create_app(directory), host="127.0.0.1", port=8765, access_log=False, proxy_headers=False)
