"""HTTP API + tiny UI. Upload -> object store, row in Postgres, message on the queue."""

from __future__ import annotations

import logging
import re
import uuid
from contextlib import asynccontextmanager
from importlib import resources
from typing import Any

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse, Response

from . import adapters, cache, db, status
from .config import settings

log = logging.getLogger("refapp.api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        db.migrate()
    except Exception:
        # Don't crash-loop on a slow DB; /status will show it red and the next start retries.
        log.exception("migration failed at startup")
    yield
    db.close()


app = FastAPI(title="refapp", lifespan=lifespan)


def _public(job: dict[str, Any]) -> dict[str, Any]:
    j = jsonable_encoder(job)
    j.pop("upload_key", None)
    j["thumbnail_url"] = f"/api/jobs/{j['id']}/thumbnail" if j.get("thumbnail_key") else None
    j["result_url"] = f"/api/jobs/{j['id']}/result" if j.get("result_key") else None
    j.pop("thumbnail_key", None)
    j.pop("result_key", None)
    return j


def _safe_name(name: str | None) -> str:
    base = (name or "upload").replace("\\", "/").rsplit("/", 1)[-1]
    return re.sub(r"[^A-Za-z0-9._-]", "_", base)[:200] or "upload"


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return resources.files("refapp").joinpath("static/index.html").read_text()


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"ok": "true"}  # liveness only: no dependencies


@app.get("/status")
def get_status() -> JSONResponse:
    result = status.run_all()
    return JSONResponse(result, status_code=200 if result["ok"] else 503)


@app.post("/api/uploads", status_code=202)
async def upload(request: Request, file: UploadFile) -> dict[str, Any]:
    s = settings()
    client_ip = request.client.host if request.client else "unknown"
    if not cache.allow(f"upload:{client_ip}", s.rate_limit_per_minute):
        raise HTTPException(429, "rate limit exceeded, try again in a minute")

    data = await file.read(s.max_upload_bytes + 1)
    if len(data) > s.max_upload_bytes:
        raise HTTPException(413, f"file larger than {s.max_upload_bytes} bytes")
    if not data:
        raise HTTPException(400, "empty file")

    job_id = uuid.uuid4()
    name = _safe_name(file.filename)
    ctype = file.content_type or "application/octet-stream"
    key = f"uploads/{job_id}/{name}"

    adapters.object_store().put(key, data, ctype)
    job = db.create_job(name, ctype, len(data), key, job_id)
    adapters.queue().send({"job_id": str(job_id)})
    return _public(job)


@app.get("/api/jobs")
def jobs(limit: int = 20) -> list[dict[str, Any]]:
    return [_public(j) for j in db.list_jobs(max(1, min(limit, 100)))]


def _load(job_id: uuid.UUID) -> dict[str, Any]:
    job = db.get_job(job_id)
    if job is None:
        raise HTTPException(404, "no such job")
    return job


@app.get("/api/jobs/{job_id}")
def job(job_id: uuid.UUID) -> dict[str, Any]:
    try:
        cached = cache.get_job(str(job_id))
    except Exception:
        cached = None
    if cached:
        return cached
    j = _public(_load(job_id))
    if j["status"] in ("done", "failed"):  # terminal states are safe to cache
        try:
            cache.put_job(str(job_id), j)
        except Exception:
            pass
    return j


@app.get("/api/jobs/{job_id}/result")
def result(job_id: uuid.UUID) -> Response:
    j = _load(job_id)
    if not j["result_key"]:
        raise HTTPException(404, "not processed yet")
    return Response(adapters.object_store().get(j["result_key"]), media_type="application/json")


@app.get("/api/jobs/{job_id}/thumbnail")
def thumbnail(job_id: uuid.UUID) -> Response:
    j = _load(job_id)
    if not j["thumbnail_key"]:
        raise HTTPException(404, "no thumbnail")
    return Response(adapters.object_store().get(j["thumbnail_key"]), media_type="image/png")
