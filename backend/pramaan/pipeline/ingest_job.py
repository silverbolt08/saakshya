from sqlalchemy.orm import Session

from pramaan.audit import append_event
from pramaan.domain import DocType, ParseStatus
from pramaan.models import Document
from pramaan.parse.ocr import ocr_image
from pramaan.parse.pdf import parse_document
from pramaan.parse.sections import build_section_map
from pramaan.settings import Settings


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
    session.commit()  # parse_document requires a clean session
    parse_document(session, settings, doc, ocr=ocr_image)
    if doc.parse_status == ParseStatus.parsed and doc.doc_type == DocType.rhp:
        build_section_map(session, settings, doc)
