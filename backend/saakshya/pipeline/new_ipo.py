"""The New IPO pipeline: one prospectus from the browser to a scored case.

`create_job` checks the request, writes the case's settings and files under
`storage/cases/<slug>/` and records a `PipelineJob`. `run_job` then runs the stages in order:

    register  create the case; register the RHP (public) and the bank's synthetic policy and
              CME (confidential)
    parse     parse and OCR every document (the RHP is also section-mapped)
    extract   rules + the chosen live model, the five gates, gap hunt (progress per model call)
    analyse   facts, metrics, policy tests at the requested bid
    render    the Working, the IC note (narrative by the same model), reports
    score     the rubric scorecard over every case (no answer key: the extraction row is INFO)

Each stage's start, finish or failure is audited (`pipeline.stage_*`). The first failure stops
the job; `retry_job` resumes from the failed stage. Cancellation is checked between stages and
after every model call during extraction. One job runs at a time across the app; a job left
running by an API restart is marked `interrupted` at the next start-up.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.analyse.policy import CaseAnalysisConfig
from saakshya.audit import append_event
from saakshya.case_config import BANK_POLICY, case_storage_dir, write_case_config
from saakshya.catalog import OfferStructure
from saakshya.db import iso_utc, utc_now
from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage, ParseStatus
from saakshya.models import Case, Document, PipelineJob
from saakshya.settings import Settings
from saakshya.synthetic_cme import bank_industries, build, save_deterministic

log = logging.getLogger(__name__)

STAGES = ("register", "parse", "extract", "analyse", "render", "score")
ACTIVE = ("queued", "running")
RETRYABLE = ("failed", "cancelled", "interrupted")
SLUG_RE = re.compile(r"^[a-z0-9-]{3,40}$")
_RUN_LOCK = threading.Lock()
# Serialises create_job's checks and writes, so two starts at once give one job and one 409
# (SQLite would otherwise answer the second with "database is locked").
_CREATE_LOCK = threading.Lock()


class JobConflict(Exception):
    """The job cannot be created or changed in its current state (HTTP 409)."""


class NewIpoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    issuer_name: str
    issue_profile: IssueProfile
    lifecycle_stage: LifecycleStage = LifecycleStage.pre_anchor
    as_of: AwareDatetime
    offer_structure: OfferStructure
    bank_industry: str
    bid: str
    provider: Literal["ollama", "gemini"]

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not SLUG_RE.fullmatch(v):
            raise ValueError("slug must be 3-40 characters: lowercase letters, digits and hyphens")
        return v

    @field_validator("issuer_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not 1 <= len(v) <= 200:
            raise ValueError("issuer name must be 1-200 characters")
        return v

    @field_validator("bank_industry")
    @classmethod
    def _industry(cls, v: str) -> str:
        if v not in bank_industries():
            raise ValueError(f"bank industry must be one of: {', '.join(bank_industries())}")
        return v

    @field_validator("bid")
    @classmethod
    def _bid(cls, v: str) -> str:
        from saakshya.pipeline.analyse_job import parse_bid

        amount = parse_bid(v)
        if amount <= 0:
            raise ValueError("bid must be more than 0")
        return str(amount)


def _stage_list() -> list[dict]:
    return [{"name": n, "status": "waiting", "started_at": None, "finished_at": None, "detail": None}
            for n in STAGES]  # fmt: skip


def _label(issuer_name: str) -> str:
    """The CME's single-issuer row label: the issuer name without odd characters."""
    label = "".join(c if c.isalnum() or c in " .&-" else " " for c in issuer_name)
    return " ".join(label.split())[:60] or "Issuer"


def create_job(
    session: Session, settings: Settings, req: NewIpoRequest, rhp_path: Path, actor: str,
    *, rhp_source: dict | None = None,
) -> PipelineJob:
    """Check, then write the case's files and a queued job. Raises JobConflict (nothing written).

    `rhp_source` describes a prospectus the server fetched by link (requested_url, final_url,
    bytes, sha256, fetched_at); it is kept beside the case files and in the audit event, and the
    registered prospectus records final_url as its source."""
    with _CREATE_LOCK:
        session.commit()  # read what other starts have committed, not an older snapshot
        return _create_job(session, settings, req, rhp_path, actor, rhp_source)


def _create_job(session, settings, req, rhp_path, actor, rhp_source) -> PipelineJob:
    running = session.scalar(select(PipelineJob).where(PipelineJob.status.in_(ACTIVE)))
    if running is not None:
        raise JobConflict(f"a pipeline run is in progress for {running.case_slug}")
    if session.scalar(select(Case).where(Case.slug == req.slug)) is not None or (
        settings.data_dir / "cases" / req.slug
    ).exists():
        raise JobConflict(f"a case called {req.slug!r} already exists")
    earlier = session.scalar(select(PipelineJob).where(PipelineJob.case_slug == req.slug))
    if earlier is not None:
        raise JobConflict(f"{req.slug!r} already has a pipeline run (#{earlier.id}, {earlier.status}); "
                          "retry that run or choose another case ID")  # fmt: skip
    if not (settings.data_dir / BANK_POLICY).is_file():
        raise JobConflict(f"the bank's policy file is missing ({BANK_POLICY})")

    folder = case_storage_dir(settings, req.slug)
    folder.mkdir(parents=True, exist_ok=True)
    label = _label(req.issuer_name)
    write_case_config(settings, req.slug, CaseAnalysisConfig(
        cme_issuer_label=label, bank_industry=req.bank_industry,
        industry_mapping_confirmed_by=None, offer_structure=req.offer_structure,
    ))  # fmt: skip
    shutil.copyfile(rhp_path, folder / "rhp.pdf")
    save_deterministic(build(label), folder / "cme_summary.xlsx")
    (folder / "request.json").write_text(req.model_dump_json(indent=2), encoding="utf-8")
    if rhp_source is not None:
        (folder / "rhp_source.json").write_text(json.dumps(rhp_source, indent=2), encoding="utf-8")

    job = PipelineJob(
        case_slug=req.slug, issuer_name=req.issuer_name, provider=req.provider, bid=req.bid, status="queued",
        stages_json=json.dumps(_stage_list()), cancel_requested=False, created_by=actor,
    )  # fmt: skip
    session.add(job)
    session.flush()
    append_event(session, case_id=None, actor=actor, action="pipeline.job_created",
                 entity_type="pipeline_job", entity_id=job.id,
                 after={"slug": req.slug, "provider": req.provider, "bid": req.bid,
                        **({"rhp_source": rhp_source} if rhp_source else {})})  # fmt: skip
    session.commit()
    return job


def request_cancel(session: Session, job_id: int, actor: str) -> PipelineJob:
    job = _get(session, job_id)
    if job.status not in ACTIVE:
        raise JobConflict(f"job {job_id} is {job.status}; only a queued or running job can be cancelled")
    job.cancel_requested = True
    append_event(session, case_id=None, actor=actor, action="pipeline.cancel_requested",
                 entity_type="pipeline_job", entity_id=job.id)  # fmt: skip
    session.commit()
    return job


def retry_job(session: Session, job_id: int, actor: str) -> PipelineJob:
    job = _get(session, job_id)
    if job.status not in RETRYABLE:
        raise JobConflict(f"job {job_id} is {job.status}; only a failed, cancelled or interrupted job can be retried")
    running = session.scalar(
        select(PipelineJob).where(PipelineJob.status.in_(ACTIVE), PipelineJob.id != job_id)
    )
    if running is not None:
        raise JobConflict(f"a pipeline run is in progress for {running.case_slug}")
    stages = json.loads(job.stages_json)
    for st in stages:
        if st["status"] != "done":
            st.update(status="waiting", started_at=None, finished_at=None, detail=None)
    job.stages_json = json.dumps(stages)
    job.status, job.cancel_requested = "queued", False
    append_event(session, case_id=None, actor=actor, action="pipeline.retry_requested",
                 entity_type="pipeline_job", entity_id=job.id)  # fmt: skip
    session.commit()
    return job


def sweep_interrupted_jobs(session_factory) -> int:
    """Mark jobs left queued or running by a stopped API as interrupted; returns how many."""
    n = 0
    with session_factory() as session:
        for job in session.scalars(select(PipelineJob).where(PipelineJob.status.in_(ACTIVE))):
            stages = json.loads(job.stages_json)
            for st in stages:
                if st["status"] == "running":
                    st.update(status="failed", finished_at=iso_utc(utc_now()),
                              detail="interrupted by an API restart")  # fmt: skip
            job.stages_json, job.status = json.dumps(stages), "interrupted"
            append_event(session, case_id=None, actor="system", action="pipeline.job_interrupted",
                         entity_type="pipeline_job", entity_id=job.id)  # fmt: skip
            n += 1
        session.commit()
    return n


def _get(session: Session, job_id: int) -> PipelineJob:
    job = session.get(PipelineJob, job_id)
    if job is None:
        raise KeyError(job_id)
    return job


class _Book:
    """Stage bookkeeping in its own short sessions, so a failing stage's rollback never erases it."""

    def __init__(self, session_factory, job_id: int) -> None:
        self.factory, self.job_id = session_factory, job_id

    def _update(self, fn) -> PipelineJob:
        with self.factory() as s:
            job = _get(s, self.job_id)
            stages = json.loads(job.stages_json)
            fn(job, stages, s)
            job.stages_json = json.dumps(stages)
            s.commit()
            s.refresh(job)
            s.expunge(job)
            return job

    def job(self) -> PipelineJob:
        return self._update(lambda job, stages, s: None)

    def cancelled(self) -> bool:
        return self.job().cancel_requested

    def set_status(self, status: str) -> None:
        def fn(job, stages, s):
            job.status = status
            append_event(s, case_id=_case_id(s, job.case_slug), actor="system",
                         action=f"pipeline.job_{status}", entity_type="pipeline_job",
                         entity_id=job.id)  # fmt: skip
        self._update(fn)

    def stage(self, name: str, status: str, detail: str | None = None, audit: str | None = None) -> None:
        def fn(job, stages, s):
            st = next(x for x in stages if x["name"] == name)
            now = iso_utc(utc_now())
            if status == "running" and st["started_at"] is None:
                st["started_at"] = now
            if status in ("done", "failed", "cancelled"):
                st["finished_at"] = now
            st["status"] = status
            if detail is not None:
                st["detail"] = detail
            if audit:
                append_event(s, case_id=_case_id(s, job.case_slug), actor="system", action=audit,
                             entity_type="pipeline_job", entity_id=job.id,
                             after={"stage": name, "detail": detail})  # fmt: skip
        self._update(fn)

    def detail(self, name: str, detail: str) -> None:
        def fn(job, stages, s):
            next(x for x in stages if x["name"] == name)["detail"] = detail
        self._update(fn)


def _case_id(session: Session, slug: str) -> int | None:
    return session.scalar(select(Case.id).where(Case.slug == slug))


def run_job(session_factory, settings: Settings, job_id: int, *, provider=None) -> None:
    """Run the job's remaining stages. Never raises: the outcome is written to the job.
    `provider` replaces the live model (tests); the narrative then uses no model."""
    from saakshya.pipeline.extract_job import Cancelled

    with _RUN_LOCK:
        book = _Book(session_factory, job_id)
        job = book.job()
        if job.status not in ACTIVE:
            return
        book.set_status("running")
        for name in STAGES:
            st = next(x for x in json.loads(book.job().stages_json) if x["name"] == name)
            if st["status"] == "done":
                continue
            if book.cancelled():
                book.set_status("cancelled")
                return
            book.stage(name, "running", audit="pipeline.stage_started")
            try:
                with session_factory() as session:
                    _STAGE_FNS[name](session, settings, job, book, provider)
            except Cancelled:
                book.stage(name, "cancelled", "cancelled during the stage", audit="pipeline.stage_cancelled")
                book.set_status("cancelled")
                return
            except Exception as exc:
                log.exception("pipeline job %s failed at %s", job_id, name)
                book.stage(name, "failed", scrub_paths(f"{type(exc).__name__}: {exc}")[:500],
                           audit="pipeline.stage_failed")  # fmt: skip
                book.set_status("failed")
                return
            book.stage(name, "done", audit="pipeline.stage_finished")
        book.set_status("succeeded")


_WIN_PATH = re.compile(r"[A-Za-z]:\\(?:[^\\\s'\"]+\\)*([^\\\s'\"]+)")
_POSIX_PATH = re.compile(r"(?<![\w:/.])/(?:[^/\s'\"]+/)+([^/\s'\"]+)")


def scrub_paths(message: str) -> str:
    """Keep only the file name of any absolute path, so a failure shown to every reader does not
    reveal where the server keeps its files. URLs are left alone."""
    return _POSIX_PATH.sub(r"\1", _WIN_PATH.sub(r"\1", message))


def _request(settings: Settings, slug: str) -> NewIpoRequest:
    path = case_storage_dir(settings, slug) / "request.json"
    return NewIpoRequest.model_validate_json(path.read_text(encoding="utf-8"))


def _stage_register(session: Session, settings: Settings, job, book, provider) -> None:
    from saakshya.case_service import create_case
    from saakshya.ingest.registry import DocumentMeta, register_document

    req = _request(settings, job.case_slug)
    case = session.scalar(select(Case).where(Case.slug == job.case_slug))
    if case is None:
        case = create_case(session, slug=req.slug, issuer_name=req.issuer_name,
                           issue_profile=req.issue_profile, lifecycle_stage=req.lifecycle_stage,
                           as_of=req.as_of, actor=job.created_by)  # fmt: skip
        session.flush()
    have = {d.doc_type for d in session.scalars(select(Document).where(Document.case_id == case.id))}
    folder = case_storage_dir(settings, job.case_slug)
    source = folder / "rhp_source.json"
    rhp_url = json.loads(source.read_text(encoding="utf-8"))["final_url"] if source.is_file() else None
    files = [
        (DocType.rhp, folder / "rhp.pdf",
         DocumentMeta(doc_type=DocType.rhp, source_owner=req.issuer_name,
                      confidentiality=Confidentiality.public, source_url=rhp_url)),
        (DocType.investment_policy, settings.data_dir / BANK_POLICY,
         DocumentMeta(doc_type=DocType.investment_policy, source_owner="Bank (synthetic)",
                      confidentiality=Confidentiality.confidential, is_synthetic=True)),
        (DocType.cme_summary, folder / "cme_summary.xlsx",
         DocumentMeta(doc_type=DocType.cme_summary, source_owner="Bank (synthetic)",
                      confidentiality=Confidentiality.confidential, is_synthetic=True)),
    ]  # fmt: skip
    for doc_type, path, meta in files:
        if doc_type not in have:
            register_document(session, settings, case, path, meta, actor=job.created_by)
    session.commit()
    book.detail("register", f"{len(files)} documents registered")


def _stage_parse(session: Session, settings: Settings, job, book, provider) -> None:
    from saakshya.pipeline.ingest_job import run_ingest_job

    case_id = _case_id(session, job.case_slug)
    docs = list(session.scalars(
        select(Document).where(Document.case_id == case_id, Document.duplicate_of.is_(None))
        .order_by(Document.id)
    ))  # fmt: skip
    for i, doc in enumerate(docs, start=1):
        if doc.parse_status == ParseStatus.parsed:
            continue
        session.commit()  # no read snapshot across the bookkeeping write below (WAL)
        book.detail("parse", f"reading document {i} of {len(docs)} ({doc.file_name})")
        run_ingest_job(session, settings, doc.id)
        session.refresh(doc)
        if doc.parse_status != ParseStatus.parsed:
            raise RuntimeError(f"{doc.file_name} could not be read: {doc.parse_error or 'parse failed'}")
        if book.cancelled():
            raise _cancelled()
    session.commit()
    pages = sum(d.page_count or 0 for d in docs)
    book.detail("parse", f"{len(docs)} documents read, {pages} pages")


def _cancelled():
    from saakshya.pipeline.extract_job import Cancelled

    return Cancelled()


PHASE_LABELS = {"rules": "reading tables with rules", "llm": "model call",
                "gap_hunt": "gap hunt", "build": "checking values"}  # fmt: skip


def _stage_extract(session: Session, settings: Settings, job, book, provider) -> None:
    from saakshya.pipeline.extract_job import run_extraction

    def progress(phase: str, done: int, total: int) -> None:
        label = PHASE_LABELS.get(phase, phase)
        book.detail("extract", f"{label} {done} of {total}" if phase in ("llm", "gap_hunt") else label)
        if book.cancelled():
            raise _cancelled()

    report = run_extraction(session, settings, job.case_slug, job.provider,
                            provider=provider, progress=progress)  # fmt: skip
    book.detail("extract", _extract_summary(report.counts_by_status))


def _extract_summary(counts: dict) -> str:
    """"4 usable, 30 to review, 147 missing" plus any other status that is not zero."""
    c = {str(k): v for k, v in counts.items()}
    parts = [f"{c.get('usable', 0)} usable", f"{c.get('review', 0)} to review", f"{c.get('missing', 0)} missing"]
    parts += [f"{v} {k.replace('_', ' ')}" for k, v in sorted(c.items())
              if k not in ("usable", "review", "missing") and v]  # fmt: skip
    return ", ".join(parts)


def _stage_analyse(session: Session, settings: Settings, job, book, provider) -> None:
    from saakshya.pipeline.analyse_job import run_analysis

    run = run_analysis(session, job.case_slug, bid=Decimal(job.bid), actor=job.created_by, settings=settings)
    conclusion = run.conclusion or "none"
    session.commit()
    book.detail("analyse", f"policy conclusion at ₹ {job.bid} crore: {conclusion}")


def _stage_render(session: Session, settings: Settings, job, book, provider) -> None:
    from saakshya.pipeline.render_job import render_outputs

    name = "none" if provider is not None else job.provider
    book.detail("render", "drafting the IC note narrative" if name != "none" else "writing outputs")
    ov = render_outputs(session, job.case_slug, provider_name=name, actor=job.created_by,
                        settings=settings)  # fmt: skip
    session.commit()
    book.detail("render", f"output v{ov.version}")


def _stage_score(session: Session, settings: Settings, job, book, provider) -> None:
    from saakshya.eval.scorecard import build_scorecard, discover_cases, write_scorecard

    slugs = discover_cases(settings, include_ungolded=True)
    card = build_scorecard(session, settings, slugs, determinism=False)
    write_scorecard(card, settings.storage_dir / "eval")
    items = card["cases"].get(job.case_slug, {}).get("items", [])
    n = {k: sum(1 for i in items if i.get("status") == k) for k in ("pass", "info", "fail")}
    book.detail("score", f"scorecard: {n['pass']} pass, {n['info']} info, {n['fail']} fail")


_STAGE_FNS = {
    "register": _stage_register,
    "parse": _stage_parse,
    "extract": _stage_extract,
    "analyse": _stage_analyse,
    "render": _stage_render,
    "score": _stage_score,
}


def job_to_dict(job: PipelineJob) -> dict:
    return {
        "job_id": job.id,
        "slug": job.case_slug,
        "provider": job.provider,
        "bid": job.bid,
        "status": job.status,
        "stages": json.loads(job.stages_json),
        "created_by": job.created_by,
        "created_at": iso_utc(job.created_at),
        "updated_at": iso_utc(job.updated_at),
    }


def latest_job_for(session: Session, slug: str) -> PipelineJob | None:
    return session.scalars(
        select(PipelineJob).where(PipelineJob.case_slug == slug).order_by(PipelineJob.id.desc())
    ).first()
