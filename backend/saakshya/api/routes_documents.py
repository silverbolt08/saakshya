import json
import mimetypes
import re
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saakshya.access import can_see, doc_tier
from saakshya.api.app import get_session
from saakshya.audit import append_event
from saakshya.auth import CurrentUser, require
from saakshya.db import iso_utc
from saakshya.domain import Confidentiality, DocType, ParseStatus
from saakshya.ingest.fetch import FetchError, fetch_pdf, load_allowlist
from saakshya.ingest.registry import DocumentMeta, register_document
from saakshya.models import Case, Document, Page, SectionSpan
from saakshya.pipeline.ingest_job import run_ingest_job
from saakshya.settings import Settings

router = APIRouter(tags=["documents"])


def document_out(d: Document) -> dict:
    return {
        "id": d.id,
        "case_id": d.case_id,
        "doc_type": d.doc_type.value,
        "file_name": d.file_name,
        "version_label": d.version_label,
        "doc_date": d.doc_date.isoformat() if d.doc_date else None,
        "source_owner": d.source_owner,
        "confidentiality": d.confidentiality.value,
        "sha256": d.sha256,
        "ingested_at": iso_utc(d.ingested_at),
        "retrieved_at": iso_utc(d.retrieved_at),
        "source_url": d.source_url,
        "parse_status": d.parse_status.value,
        "parse_error": d.parse_error,
        "hierarchy_rank": d.hierarchy_rank,
        "page_count": d.page_count,
        "is_synthetic": d.is_synthetic,
        "duplicate_of": d.duplicate_of,
    }


def _run_job(request: Request, document_id: int) -> None:
    with request.app.state.session_factory() as session:
        run_ingest_job(session, request.app.state.settings, document_id)


def _safe_suffix(name: str) -> str:
    suffix = Path(name).suffix.lower()
    return suffix if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix) else ".bin"


@router.post("/cases/{case_id}/documents", status_code=201)
def upload_document(
    case_id: int,
    request: Request,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    meta: str = Form(...),
    user: CurrentUser = Depends(require("run")),
    session: Session = Depends(get_session),
) -> dict:
    case = session.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    try:
        parsed = DocumentMeta.model_validate(json.loads(meta))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(422, f"Invalid meta: {exc}") from None
    settings: Settings = request.app.state.settings
    session.commit()  # end the read transaction: a snapshot held across slow I/O goes stale
    original_name = file.filename or "upload"
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp) / f"upload{_safe_suffix(original_name)}"
        with open(tmp_path, "wb") as out:
            while chunk := file.file.read(1024 * 1024):
                out.write(chunk)
        doc = register_document(session, settings, case, tmp_path, parsed, original_name,
                                actor=user.username)
        session.commit()
    if doc.duplicate_of is None:
        background.add_task(_run_job, request, doc.id)
    return document_out(doc)


# Types that are public by nature and may be fetched from the open web.
FETCHABLE_TYPES = {DocType.rhp, DocType.exchange_filing, DocType.price_band_ad, DocType.rating_rationale,
                   DocType.anchor_filing, DocType.market_snapshot}  # fmt: skip


class FetchIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    doc_type: DocType
    source_owner: str = Field(min_length=1, max_length=200)
    version_label: str | None = Field(default=None, max_length=100)
    doc_date: date | None = None


def _file_name(url: str) -> str:
    name = unquote(Path(urlsplit(url).path).name)
    name = re.sub(r"[^\w.\- ]+", "_", name).strip(" ._")[:120]
    if not name:
        return "document.pdf"
    return name if name.lower().endswith(".pdf") else f"{name}.pdf"


@router.post("/cases/{case_id}/documents/fetch", status_code=201)
def fetch_document(
    case_id: int,
    body: FetchIn,
    request: Request,
    background: BackgroundTasks,
    user: CurrentUser = Depends(require("run")),
    session: Session = Depends(get_session),
) -> dict:
    """Fetch a public PDF from an allowlisted host and register it like an upload.

    The fetch is recorded in the audit chain (requested URL, URL served, bytes, SHA-256, time).
    `retrieved_at` is set only for a market snapshot; a primary document is judged by its
    publication date, which is therefore required."""
    case = session.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    if body.doc_type not in FETCHABLE_TYPES:
        raise HTTPException(422, f"only a public document can be fetched by link, not {body.doc_type.value}")
    snapshot = body.doc_type == DocType.market_snapshot
    if not snapshot and body.doc_date is None:
        raise HTTPException(422, "give the publication date printed on the document")
    settings: Settings = request.app.state.settings
    session.commit()  # no read snapshot held across the network fetch
    kwargs = {}
    if getattr(request.app.state, "fetch_resolver", None) is not None:
        kwargs["resolver"] = request.app.state.fetch_resolver
    if getattr(request.app.state, "fetch_transport", None) is not None:
        kwargs["transport"] = request.app.state.fetch_transport
    with tempfile.TemporaryDirectory() as tmp:
        try:
            got = fetch_pdf(body.url, Path(tmp), allowlist=load_allowlist(settings.config_dir), **kwargs)
        except FetchError as exc:
            raise HTTPException(422, str(exc)) from None
        meta = DocumentMeta(
            doc_type=body.doc_type, source_owner=body.source_owner.strip(),
            confidentiality=Confidentiality.public, version_label=body.version_label,
            doc_date=body.doc_date, source_url=got.final_url,
            retrieved_at=got.fetched_at if snapshot else None,
        )  # fmt: skip
        doc = register_document(session, settings, case, got.path, meta, _file_name(got.final_url),
                                actor=user.username)  # fmt: skip
        append_event(session, case_id=case.id, actor=user.username, action="document.fetched",
                     entity_type="document", entity_id=doc.id,
                     after={"requested_url": got.requested_url, "final_url": got.final_url,
                            "bytes": got.size, "sha256": doc.sha256,
                            "fetched_at": got.fetched_at.isoformat()})  # fmt: skip
        session.commit()
    if doc.duplicate_of is None:
        background.add_task(_run_job, request, doc.id)
    return document_out(doc)


@router.get("/cases/{case_id}/documents")
def list_documents(
    case_id: int,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> list[dict]:
    """Every document; one the caller's clearance does not cover is marked `masked` and
    leaves out its source URL and hash."""
    if session.get(Case, case_id) is None:
        raise HTTPException(404, "Case not found")
    scanned = dict(
        session.execute(
            select(Page.document_id, func.count())
            .join(Document, Document.id == Page.document_id)
            .where(Document.case_id == case_id, Page.is_scanned.is_(True))
            .group_by(Page.document_id)
        ).all()
    )
    out = []
    for d in session.scalars(select(Document).where(Document.case_id == case_id).order_by(Document.id)):
        item = {**document_out(d), "scanned_page_count": scanned.get(d.id, 0)}
        hidden = not can_see(user.clearance, doc_tier(d))
        if hidden:
            item.pop("source_url")
            item.pop("sha256")
        out.append({**item, "masked": hidden})
    return out


def _doc_or_404(session: Session, doc_id: int, user: CurrentUser | None = None) -> Document:
    doc = session.get(Document, doc_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    if user is not None and not can_see(user.clearance, doc_tier(doc)):
        raise HTTPException(403, "document is DCM-only")
    return doc


@router.post("/documents/{doc_id}/reparse", status_code=202)
def reparse_document(
    doc_id: int,
    request: Request,
    background: BackgroundTasks,
    user: CurrentUser = Depends(require("run")),
    session: Session = Depends(get_session),
) -> dict:
    doc = _doc_or_404(session, doc_id)
    if doc.parse_status == ParseStatus.parsing:
        raise HTTPException(409, "Document is currently being parsed")
    if doc.duplicate_of is not None:
        raise HTTPException(409, f"Document is a duplicate of {doc.duplicate_of}; reparse that one")
    append_event(
        session,
        case_id=doc.case_id,
        actor=user.username,
        action="reparse_requested",
        entity_type="document",
        entity_id=str(doc.id),
        before={"status": doc.parse_status.value},
    )
    session.commit()
    background.add_task(_run_job, request, doc.id)
    return document_out(doc)


@router.get("/documents/{doc_id}/sections")
def get_sections(
    doc_id: int,
    request: Request,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> dict:
    _doc_or_404(session, doc_id, user)
    spans = session.scalars(
        select(SectionSpan).where(SectionSpan.document_id == doc_id).order_by(SectionSpan.start_page)
    ).all()
    settings: Settings = request.app.state.settings
    with open(settings.config_dir / "rhp_sections.yaml", encoding="utf-8") as f:
        all_keys = [e["key"] for e in yaml.safe_load(f)]
    found = {s.section_key for s in spans}
    return {
        "spans": [
            {
                "section_key": s.section_key,
                "title_as_found": s.title_as_found,
                "start_page": s.start_page,
                "end_page": s.end_page,
                "method": s.method,
            }
            for s in spans
        ],
        "missing_keys": [k for k in all_keys if k not in found],
    }


def _page_or_404(session: Session, doc_id: int, page_no: int, user: CurrentUser) -> Page:
    _doc_or_404(session, doc_id, user)
    page = session.scalars(
        select(Page).where(Page.document_id == doc_id, Page.page_no == page_no)
    ).first()
    if page is None:
        raise HTTPException(404, "Page not found")
    return page


@router.get("/documents/{doc_id}/pages/{page_no}")
def get_page(
    doc_id: int,
    page_no: int,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> dict:
    page = _page_or_404(session, doc_id, page_no, user)
    return {
        "page_no": page.page_no,
        "printed_page_no": page.printed_page_no,
        "text": page.text,
        "words": json.loads(page.words_json),
        "is_scanned": page.is_scanned,
        "ocr_confidence": page.ocr_confidence,
    }


@router.get("/documents/{doc_id}/pages/{page_no}/image")
def get_page_image(
    doc_id: int,
    page_no: int,
    request: Request,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
):
    page = _page_or_404(session, doc_id, page_no, user)
    settings: Settings = request.app.state.settings
    if not page.image_path or not settings.storage_abs(page.image_path).is_file():
        raise HTTPException(404, "Page image not found")
    return FileResponse(settings.storage_abs(page.image_path), media_type="image/png")


@router.get("/documents/{doc_id}/file")
def get_file(
    doc_id: int,
    request: Request,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
):
    doc = _doc_or_404(session, doc_id, user)
    path = request.app.state.settings.storage_abs(doc.storage_path)
    if not path.is_file():
        raise HTTPException(404, "Original file missing")
    return FileResponse(
        path, media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    )
