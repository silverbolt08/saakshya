import contextlib
import logging
import threading
import time
from pathlib import Path

from sqlalchemy.orm import Session

from saakshya.audit import append_event
from saakshya.domain import DocType, ParseStatus
from saakshya.models import Document
from saakshya.parse.ocr import ocr_image
from saakshya.parse.ocr_rapid import rapid_ocr_image
from saakshya.parse.pdf import parse_document
from saakshya.parse.sections import build_section_map
from saakshya.settings import Settings

logger = logging.getLogger(__name__)

# One ingest job at a time per process: SQLite has a single writer, and parse/OCR is
# CPU-bound anyway, so serialising jobs costs nothing and avoids lock contention.
_JOB_LOCK = threading.Lock()
_RECORD_ATTEMPTS = 3
_RECORD_BACKOFF_S = 0.2


def _record_failure(session: Session, document_id: int, action: str, exc: Exception) -> None:
    """Best-effort: mark the document failed and audit it; retries, then logs. Never raises."""
    error = f"{type(exc).__name__}: {exc}"[:500]
    for attempt in range(1, _RECORD_ATTEMPTS + 1):
        try:
            session.rollback()
            doc = session.get(Document, document_id)
            if doc is None:
                return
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
            return
        except Exception:
            try:
                session.rollback()
            except Exception:  # the session may already be unusable
                logger.debug("rollback failed while recording %s", action, exc_info=True)
            if attempt == _RECORD_ATTEMPTS:
                logger.exception(
                    "Ingest job: could not record %s for document %s", action, document_id
                )
                return
            time.sleep(_RECORD_BACKOFF_S * attempt)


def run_ingest_job(session: Session, settings: Settings, document_id: int) -> None:
    """Parse one document (and section-map an RHP). Never raises; one job at a time."""
    with _JOB_LOCK:
        try:
            _run(session, settings, document_id)
        except Exception as exc:
            logger.exception("Ingest job failed for document %s", document_id)
            _record_failure(session, document_id, "parse_failed", exc)


def _run(session: Session, settings: Settings, document_id: int) -> None:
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
    try:
        parse_document(session, settings, doc, ocr=ocr_image, ocr_b=rapid_ocr_image)
    except Exception as exc:
        logger.exception("Ingest job failed for document %s (parse)", document_id)
        _record_failure(session, document_id, "parse_failed", exc)
        return
    if doc.parse_status == ParseStatus.parsed and doc.doc_type == DocType.rhp:
        try:
            build_section_map(session, settings, doc)
        except Exception as exc:
            # The pages are good; a section-map bug must not fail the document.
            logger.exception("Section map failed for document %s", document_id)
            _record_section_map_failure(session, document_id, exc)


def _record_section_map_failure(session: Session, document_id: int, exc: Exception) -> None:
    """Audit a section-map failure (status stays parsed; spans absent). Never raises."""
    try:
        session.rollback()
        append_event(
            session,
            case_id=session.get(Document, document_id).case_id,
            actor="system",
            action="section_map_failed",
            entity_type="document",
            entity_id=str(document_id),
            reason=f"{type(exc).__name__}: {exc}"[:500],
        )
        session.commit()
    except Exception:
        logger.exception("Could not record section_map_failed for document %s", document_id)
        with contextlib.suppress(Exception):
            session.rollback()
