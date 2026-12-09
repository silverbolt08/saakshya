import logging
from pathlib import Path

from sqlalchemy.orm import Session

from pramaan.audit import append_event
from pramaan.domain import DocType, ParseStatus
from pramaan.models import Document
from pramaan.parse.ocr import ocr_image
from pramaan.parse.pdf import parse_document
from pramaan.parse.sections import build_section_map
from pramaan.settings import Settings

logger = logging.getLogger(__name__)


def _record_failure(session: Session, document_id: int, action: str, exc: Exception) -> None:
    session.rollback()
    doc = session.get(Document, document_id)
    if doc is None:
        return
    error = f"{type(exc).__name__}: {exc}"[:500]
    doc.parse_status = ParseStatus.failed
    doc.parse_error = error
    append_event(
        session,
        case_id=doc.case_id,
        actor="system",
        action=action,
        entity_type="document",
        entity_id=str(doc.id),
        after={"error": error},
    )
    session.commit()


def run_ingest_job(session: Session, settings: Settings, document_id: int) -> None:
    doc = session.get(Document, document_id)
    if doc is None or doc.duplicate_of is not None:
        return
    doc.parse_status = ParseStatus.parsing
    append_event(
        session,
        case_id=doc.case_id,
        actor="system",
        action="parse_started",
        entity_type="document",
        entity_id=str(doc.id),
        after={"status": "parsing"},
    )
    if Path(doc.storage_path).suffix.lower() != ".pdf":
        doc.parse_status = ParseStatus.parsed
        doc.page_count = None
        append_event(
            session,
            case_id=doc.case_id,
            actor="system",
            action="parse_skipped_non_pdf",
            entity_type="document",
            entity_id=str(doc.id),
            after={"suffix": Path(doc.storage_path).suffix.lower()},
        )
        session.commit()
        return
    session.commit()  # parse_document requires a clean session
    step = "parse_failed"
    try:
        parse_document(session, settings, doc, ocr=ocr_image)
        if doc.parse_status == ParseStatus.parsed and doc.doc_type == DocType.rhp:
            step = "section_map_failed"
            build_section_map(session, settings, doc)
    except Exception as exc:
        logger.exception("Ingest job failed for document %s (%s)", document_id, step)
        _record_failure(session, document_id, step, exc)
