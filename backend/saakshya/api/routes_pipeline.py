"""`/pipeline/*`: start a New IPO pipeline run from an uploaded prospectus and follow it.

The run itself is `saakshya.pipeline.new_ipo.run_job` on a daemon thread in this process (one
run at a time). Starting, cancelling and retrying need the `run` permission; reading needs `read`.
"""

from __future__ import annotations

import json
import tempfile
import threading
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from saakshya.api.app import get_session
from saakshya.auth import CurrentUser, require
from saakshya.db import iso_utc
from saakshya.ingest.fetch import FetchError, fetch_pdf, load_allowlist
from saakshya.ingest.registry import sha256_file
from saakshya.models import AuditEvent, Case, PipelineJob
from saakshya.pipeline.new_ipo import (
    JobConflict,
    NewIpoRequest,
    create_job,
    job_to_dict,
    request_cancel,
    retry_job,
    run_job,
)
from saakshya.settings import Settings
from saakshya.synthetic_cme import bank_industries

router = APIRouter(tags=["pipeline"])
MAX_UPLOAD_BYTES = 100 * 1024 * 1024


def provider_status(settings: Settings) -> list[dict]:
    """Which live models a run may use right now (replay is never offered: nothing recorded)."""
    out = []
    try:
        r = httpx.get(f"{settings.ollama_host.rstrip('/')}/api/tags", timeout=2.0)
        r.raise_for_status()
        names = {m.get("name") for m in r.json().get("models", [])}
        if settings.ollama_model in names:
            out.append({"name": "ollama", "available": True, "reason": None})
        else:
            out.append({"name": "ollama", "available": False,
                        "reason": f"model {settings.ollama_model} is not pulled in Ollama"})  # fmt: skip
    except (httpx.HTTPError, ValueError):
        out.append({"name": "ollama", "available": False,
                    "reason": f"Ollama is not reachable at {settings.ollama_host}"})  # fmt: skip
    has_key = settings.gemini_api_key is not None and bool(settings.gemini_api_key.get_secret_value())
    out.append({"name": "gemini", "available": has_key,
                "reason": None if has_key else "GEMINI_API_KEY is not set"})  # fmt: skip
    return out


def _start(app, job_id: int) -> None:
    threading.Thread(
        target=run_job, args=(app.state.session_factory, app.state.settings, job_id),
        name=f"pipeline-job-{job_id}", daemon=True,
    ).start()  # fmt: skip


def _job_or_404(session: Session, job_id: int) -> PipelineJob:
    job = session.get(PipelineJob, job_id)
    if job is None:
        raise HTTPException(404, "Pipeline run not found")
    return job


def _detail(session: Session, job: PipelineJob) -> dict:
    case = session.scalar(select(Case).where(Case.slug == job.case_slug))
    mine = (AuditEvent.entity_type == "pipeline_job") & (AuditEvent.entity_id == str(job.id))
    cond = or_(mine, AuditEvent.case_id == case.id) if case is not None else mine
    events = list(session.scalars(select(AuditEvent).where(cond).order_by(AuditEvent.id.desc()).limit(20)))
    log = [{"at": iso_utc(e.ts), "action": e.action, "detail": _event_detail(e)}
           for e in reversed(events)]  # fmt: skip
    return {**job_to_dict(job), "issuer_name": _issuer(job, case), "case_exists": case is not None,
            "log": log}  # fmt: skip


def _issuer(job: PipelineJob, case: Case | None) -> str:
    if case is not None:
        return case.issuer_name
    return job.issuer_name


def _event_detail(e: AuditEvent) -> str | None:
    try:
        after = json.loads(e.after_json) if e.after_json else None
    except ValueError:
        return None
    if not isinstance(after, dict):
        return None
    for key in ("detail", "stage", "error", "status"):
        if after.get(key):
            return str(after[key])
    return None


@router.get("/pipeline/providers", dependencies=[Depends(require("read"))])
def get_providers(request: Request) -> list[dict]:
    return provider_status(request.app.state.settings)


@router.get("/pipeline/bank-industries", dependencies=[Depends(require("read"))])
def get_bank_industries() -> dict:
    return {"industries": bank_industries()}


@router.get("/pipeline/runs", dependencies=[Depends(require("read"))])
def list_runs(session: Session = Depends(get_session)) -> list[dict]:
    jobs = session.scalars(select(PipelineJob).order_by(PipelineJob.id.desc()).limit(20))
    return [{**job_to_dict(j), "issuer_name": j.issuer_name} for j in jobs]


@router.post("/pipeline/runs", status_code=201)
def start_run(
    request: Request,
    meta: str = Form(...),
    rhp: UploadFile | None = File(None),
    rhp_url: str | None = Form(None, max_length=2000),
    user: CurrentUser = Depends(require("run")),
    session: Session = Depends(get_session),
) -> dict:
    """Start a run from an uploaded prospectus (`rhp`) or a link the server fetches (`rhp_url`,
    allowlisted hosts only, see saakshya.ingest.fetch)."""
    settings: Settings = request.app.state.settings
    try:
        req = NewIpoRequest.model_validate(json.loads(meta))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(422, f"Invalid request: {exc}") from None
    url = (rhp_url or "").strip() or None
    if (rhp is None) == (url is None):
        raise HTTPException(422, "give either the prospectus file or a link to it")
    status = {p["name"]: p for p in provider_status(settings)}[req.provider]
    if not status["available"]:
        raise HTTPException(422, f"{req.provider} cannot be used: {status['reason']}")
    session.commit()  # no read snapshot held across the upload or fetch
    with tempfile.TemporaryDirectory() as tmp:
        source = None
        if url is not None:
            kwargs = {k: v for k, v in (("resolver", getattr(request.app.state, "fetch_resolver", None)),
                                        ("transport", getattr(request.app.state, "fetch_transport", None)))
                      if v is not None}  # fmt: skip
            try:
                got = fetch_pdf(url, Path(tmp), allowlist=load_allowlist(settings.config_dir), **kwargs)
            except FetchError as exc:
                raise HTTPException(422, str(exc)) from None
            path = got.path
            source = {"requested_url": got.requested_url, "final_url": got.final_url, "bytes": got.size,
                      "sha256": sha256_file(path), "fetched_at": got.fetched_at.isoformat()}  # fmt: skip
        else:
            path = Path(tmp) / "rhp.pdf"
            size = 0
            with open(path, "wb") as out:
                while chunk := rhp.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(422, "the prospectus is larger than 100 MB")
                    out.write(chunk)
            with open(path, "rb") as f:
                if size == 0 or f.read(5) != b"%PDF-":
                    raise HTTPException(422, "the uploaded file is not a PDF")
        try:
            job = create_job(session, settings, req, path, user.username, rhp_source=source)
        except JobConflict as exc:
            raise HTTPException(409, str(exc)) from None
    _start(request.app, job.id)
    return {"job_id": job.id, "slug": job.case_slug}


@router.get("/pipeline/runs/{job_id}", dependencies=[Depends(require("read"))])
def get_run(job_id: int, session: Session = Depends(get_session)) -> dict:
    return _detail(session, _job_or_404(session, job_id))


@router.post("/pipeline/runs/{job_id}/cancel")
def cancel_run(
    job_id: int,
    user: CurrentUser = Depends(require("run")),
    session: Session = Depends(get_session),
) -> dict:
    _job_or_404(session, job_id)
    try:
        job = request_cancel(session, job_id, user.username)
    except JobConflict as exc:
        raise HTTPException(409, str(exc)) from None
    return _detail(session, job)


@router.post("/pipeline/runs/{job_id}/retry")
def retry_run(
    job_id: int,
    request: Request,
    user: CurrentUser = Depends(require("run")),
    session: Session = Depends(get_session),
) -> dict:
    _job_or_404(session, job_id)
    try:
        job = retry_job(session, job_id, user.username)
    except JobConflict as exc:
        raise HTTPException(409, str(exc)) from None
    _start(request.app, job.id)
    return _detail(session, job)
