from datetime import datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage, ParseStatus
from saakshya.models import Case, Document, Page


def _case_doc(session):
    case = Case(
        slug="tonbo",
        issuer_name="Tonbo Imaging",
        issue_profile=IssueProfile.mainboard,
        lifecycle_stage=LifecycleStage.post_anchor,
        as_of=datetime(2026, 9, 30),
    )
    session.add(case)
    session.flush()
    doc = Document(
        case_id=case.id,
        doc_type=DocType.rhp,
        file_name="rhp.pdf",
        source_owner="issuer",
        confidentiality=Confidentiality.public,
        sha256="a" * 64,
        storage_path="storage/originals/x.pdf",
        hierarchy_rank=1,
    )
    session.add(doc)
    session.flush()
    return case, doc


def test_case_document_page_roundtrip(session):
    _, doc = _case_doc(session)
    session.add(Page(document_id=doc.id, page_no=1, width_pt=595.0, height_pt=842.0))
    session.commit()
    session.expire_all()

    got = session.scalars(select(Document)).one()
    assert got.case.slug == "tonbo"
    assert got.pages[0].page_no == 1
    assert got.parse_status == ParseStatus.pending


def test_page_unique_per_document(session):
    _, doc = _case_doc(session)
    session.add(Page(document_id=doc.id, page_no=1, width_pt=1.0, height_pt=1.0))
    session.commit()
    session.add(Page(document_id=doc.id, page_no=1, width_pt=1.0, height_pt=1.0))
    with pytest.raises(IntegrityError):
        session.commit()


def test_sqlite_pragmas(engine):
    with engine.connect() as c:
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"
