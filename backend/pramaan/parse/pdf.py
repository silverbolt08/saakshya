import json
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import pymupdf
from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.orm import Session

from pramaan.audit import append_event
from pramaan.domain import ParseStatus
from pramaan.models import Document, Page
from pramaan.settings import Settings

RENDER_DPI = 150
SCANNED_TEXT_THRESHOLD = 40


class WordBox(BaseModel):
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


class OcrLike(Protocol):
    """Shape of Task 6's OcrResult: words are in image-pixel coordinates."""

    text: str
    words: list[WordBox]
    mean_confidence: float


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
    ocr: Callable[[Path], OcrLike] | None = None,
) -> list[Page]:
    """Parse a PDF into Page rows; never raises.

    Must be called with a clean session (no pending uncommitted work): this function
    commits on success, and rolls back then commits on failure.
    """
    document.parse_status = ParseStatus.parsing
    document.parse_error = None
    try:
        pages = _parse(session, settings, document, ocr)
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


def _parse(
    session: Session,
    settings: Settings,
    document: Document,
    ocr: Callable[[Path], OcrLike] | None,
) -> list[Page]:
    img_dir = settings.storage_dir / "pages" / str(document.id)
    img_dir.mkdir(parents=True, exist_ok=True)
    session.execute(delete(Page).where(Page.document_id == document.id))

    pages: list[Page] = []
    with pymupdf.open(document.storage_path) as pdf:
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
            is_scanned = len(text.strip()) < SCANNED_TEXT_THRESHOLD
            confidence: float | None = None
            if is_scanned and ocr is not None:
                result = ocr(image_path)
                text = result.text
                words = _scale_words(result.words, 72 / RENDER_DPI)
                confidence = result.mean_confidence
            row = Page(
                document_id=document.id,
                page_no=page_no,
                width_pt=float(src.rect.width),
                height_pt=float(src.rect.height),
                text=text,
                words_json=json.dumps([w.model_dump() for w in words]),
                is_scanned=is_scanned,
                ocr_confidence=confidence,
                image_path=str(image_path),
            )
            session.add(row)
            pages.append(row)
        document.page_count = pdf.page_count
    document.parse_status = ParseStatus.parsed
    session.flush()
    return pages
