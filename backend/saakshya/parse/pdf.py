import json
import logging
import unicodedata
from collections.abc import Callable
from pathlib import Path

import pymupdf
from sqlalchemy import delete
from sqlalchemy.orm import Session

from saakshya.audit import append_event
from saakshya.domain import ParseStatus
from saakshya.models import Document, Page
from saakshya.parse.ocr import OcrResult
from saakshya.parse.types import WordBox
from saakshya.settings import Settings

logger = logging.getLogger(__name__)

RENDER_DPI = 150
SCANNED_TEXT_THRESHOLD = 40


def _native_words(page: "pymupdf.Page") -> list[WordBox]:
    return [
        WordBox(text=w[4], x0=w[0], y0=w[1], x1=w[2], y1=w[3])
        for w in page.get_text("words")
    ]


def _scale_words(words: list[WordBox], factor: float) -> list[WordBox]:
    return [
        WordBox(text=w.text, x0=w.x0 * factor, y0=w.y0 * factor, x1=w.x1 * factor, y1=w.y1 * factor)
        for w in words
    ]


def parse_document(
    session: Session,
    settings: Settings,
    document: Document,
    ocr: Callable[[Path], OcrResult] | None = None,
    ocr_b: Callable[[Path], OcrResult] | None = None,
) -> list[Page]:
    """Parse a PDF into Page rows; never raises for parse failures.

    Must be called with a clean session (no pending uncommitted work). Rendering and OCR
    run with no open transaction (so the SQLite write lock is never held while a slow
    page is OCR'd); the results are then written in one short transaction and committed.
    On failure the session is rolled back and the failure is recorded and committed.
    """
    doc_id, storage_path = document.id, document.storage_path
    session.commit()  # end any read transaction before the slow, DB-free extraction
    try:
        pages, page_count = _extract(settings, doc_id, storage_path, ocr, ocr_b)
        session.execute(delete(Page).where(Page.document_id == doc_id))
        session.add_all(pages)
        document.page_count = page_count
        document.parse_status = ParseStatus.parsed
        document.parse_error = None
        session.flush()
    except Exception as exc:  # noqa: BLE001 - parse failures are recorded, never raised
        session.rollback()
        document.parse_status = ParseStatus.failed
        document.parse_error = str(exc) or type(exc).__name__
        append_event(
            session,
            case_id=document.case_id,
            actor="system",
            action="parse_failed",
            entity_type="document",
            entity_id=str(document.id),
            after={"error": document.parse_error},
        )
        session.commit()
        return []
    append_event(
        session,
        case_id=document.case_id,
        actor="system",
        action="parse_completed",
        entity_type="document",
        entity_id=str(document.id),
        after={"status": "parsed", "page_count": len(pages)},
    )
    session.commit()
    return pages


def looks_scanned(text: str) -> bool:
    """True when a page's text layer cannot be read: too short, or mostly control and
    private-use characters (glyph codes with no character map, as in some newspaper ads)."""
    if len(text.strip()) < SCANNED_TEXT_THRESHOLD:
        return True
    chars = [c for c in text if not c.isspace()]
    junk = sum(1 for c in chars if unicodedata.category(c) in ("Cc", "Co", "Cn"))
    return junk / len(chars) > 0.3


def _extract(
    settings: Settings,
    doc_id: int,
    storage_path: str,
    ocr: Callable[[Path], OcrResult] | None,
    ocr_b: Callable[[Path], OcrResult] | None = None,
) -> tuple[list[Page], int]:
    """Render, read and OCR every page into transient Page rows. No database access."""
    img_dir = settings.storage_dir / "pages" / str(doc_id)
    img_dir.mkdir(parents=True, exist_ok=True)

    pages: list[Page] = []
    with pymupdf.open(settings.storage_abs(storage_path)) as pdf:
        if pdf.needs_pass:
            raise ValueError("PDF is password-protected")
        if pdf.page_count == 0:
            raise ValueError("PDF has no pages")
        for idx in range(pdf.page_count):
            page_no = idx + 1
            src = pdf[idx]
            text = src.get_text("text")
            words = _native_words(src)
            image_path = img_dir / f"{page_no}.png"
            src.get_pixmap(dpi=RENDER_DPI).save(str(image_path))
            is_scanned = looks_scanned(text)
            confidence: float | None = None
            text_b, confidence_b = "", None
            if is_scanned and ocr is not None:
                result = ocr(image_path)
                text = result.text
                words = _scale_words(result.words, 72 / RENDER_DPI)
                confidence = result.mean_confidence
                if ocr_b is not None:
                    try:
                        result_b = ocr_b(image_path)
                        text_b, confidence_b = result_b.text, result_b.mean_confidence
                    except Exception:  # engine B is advisory; never fail the document
                        logger.warning(
                            "OCR engine B failed on document %s page %s",
                            doc_id, page_no, exc_info=True,
                        )
            pages.append(
                Page(
                    document_id=doc_id,
                    page_no=page_no,
                    width_pt=float(src.rect.width),
                    height_pt=float(src.rect.height),
                    text=text,
                    words_json=json.dumps([w.model_dump() for w in words]),
                    is_scanned=is_scanned,
                    ocr_confidence=confidence,
                    ocr_b_text=text_b,
                    ocr_b_confidence=confidence_b,
                    image_path=settings.storage_rel(image_path),
                )
            )
        page_count = pdf.page_count
    return pages, page_count
