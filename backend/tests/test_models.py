from datetime import datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from saakshya.domain import (
    Confidentiality,
    DocType,
    IssueProfile,
    LifecycleStage,
    ParseStatus,
    Unit,
)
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


def _candidate(case, doc, **kw):
    from saakshya.models import FieldCandidate

    base = {
        "case_id": case.id, "field_id": "financial.total_income", "period": "FY2026", "value": "369.939",
        "unit": Unit.INR_crore, "scale": "million", "document_id": doc.id, "page_no": 334,
        "quote": "Total Income 373.24 3,699.39", "row_label": "Total Income",
        "extractor": "rule:restated_summary", "status": "found", "run_id": "r1",
    }  # fmt: skip
    return FieldCandidate(**(base | kw))


def test_field_candidate_roundtrip_and_status_check(session):
    case, doc = _case_doc(session)
    session.add(_candidate(case, doc))
    session.add(_candidate(case, doc, value=None, page_no=None, quote=None, status="not_found"))
    session.commit()
    assert session.execute(text("SELECT count(*) FROM field_candidates")).scalar() == 2
    session.add(_candidate(case, doc, status="maybe"))
    with pytest.raises(IntegrityError):
        session.commit()


def test_field_candidates_are_append_only(session):
    case, doc = _case_doc(session)
    session.add(_candidate(case, doc))
    session.commit()
    with pytest.raises(Exception, match="append-only"):
        session.execute(text("UPDATE field_candidates SET value = '1'"))
    session.rollback()
    with pytest.raises(Exception, match="append-only"):
        session.execute(text("DELETE FROM field_candidates"))
    session.rollback()


def test_field_value_unique_per_run_including_null_period(session):
    from saakshya.models import FieldValue

    case, _ = _case_doc(session)
    gates = '[{"gate": 1, "result": "pass", "detail": ""}]'

    def fv(period, run="r1"):
        return FieldValue(
            case_id=case.id, field_id="issue.face_value", period=period, run_id=run,
            status="missing", gates_json=gates, gates_passed=0,
        )  # fmt: skip

    session.add_all([fv(None), fv(None, "r2"), fv("FY2026")])
    session.commit()
    session.add(fv(None))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    session.add(fv("FY2026"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    bad = fv("FY2025")
    bad.status = "great"
    session.add(bad)
    with pytest.raises(IntegrityError):
        session.commit()


def test_basis_is_stored_on_candidates_and_values(session):
    from saakshya.models import FieldCandidate, FieldValue

    case, doc = _case_doc(session)
    session.add(_candidate(case, doc, period="FY2024", basis="standalone"))
    session.add(_candidate(case, doc, period="FY2025"))
    session.add(FieldValue(case_id=case.id, field_id="financial.total_income", period="FY2024",
                           run_id="r1", status="usable", value="431.896", basis="standalone",
                           gates_json="[]", gates_passed=5))  # fmt: skip
    session.commit()
    got = {c.period: c.basis for c in session.scalars(select(FieldCandidate))}
    assert got == {"FY2024": "standalone", "FY2025": None}
    assert session.scalars(select(FieldValue)).one().basis == "standalone"
