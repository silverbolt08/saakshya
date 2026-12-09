import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import select

from pramaan.db import utc_now
from pramaan.domain import Confidentiality, DocType, IssueProfile, LifecycleStage
from pramaan.ingest.registry import DocumentMeta, register_document
from pramaan.models import AuditEvent, Case, SectionSpan
from pramaan.parse.pdf import parse_document
from pramaan.parse.sections import build_section_map, detect_printed_page_numbers
from tests.fixtures.pdfs import make_rhp_like_pdf, make_text_pdf

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture(autouse=True)
def configs(settings):
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    for name in ("source_hierarchy.yaml", "rhp_sections.yaml"):
        shutil.copy(REPO_CONFIG / name, settings.config_dir)


@pytest.fixture
def case(session):
    c = Case(
        slug="tonbo",
        issuer_name="Tonbo",
        issue_profile=IssueProfile.mainboard,
        lifecycle_stage=LifecycleStage.pre_anchor,
        as_of=utc_now(),
    )
    session.add(c)
    session.commit()
    return c


def _parsed_doc(session, settings, case, path):
    meta = DocumentMeta(
        doc_type=DocType.rhp, source_owner="Issuer", confidentiality=Confidentiality.public
    )
    doc = register_document(session, settings, case, path, meta)
    session.commit()
    parse_document(session, settings, doc)
    return doc


def _spans(session, doc):
    rows = session.scalars(
        select(SectionSpan).where(SectionSpan.document_id == doc.id).order_by(SectionSpan.start_page)
    ).all()
    return {s.section_key: s for s in rows}


def test_printed_page_offset(session, settings, case, tmp_path):
    doc = _parsed_doc(session, settings, case, make_rhp_like_pdf(tmp_path / "rhp.pdf"))
    printed = detect_printed_page_numbers(doc.pages)
    assert printed[3] == 1
    assert printed[14] == 12
    assert 1 not in printed and 2 not in printed
    result = build_section_map(session, settings, doc)
    assert result.offset == 2
    assert doc.pages[2].printed_page_no == 1


def test_toc_sections_mapped(session, settings, case, tmp_path):
    doc = _parsed_doc(session, settings, case, make_rhp_like_pdf(tmp_path / "rhp.pdf"))
    result = build_section_map(session, settings, doc)
    assert result.method == "toc"
    spans = _spans(session, doc)
    assert spans["capital_structure"].start_page == 9
    assert spans["risk_factors"].start_page == 5
    assert spans["risk_factors"].end_page == spans["the_offer"].start_page - 1
    assert result.spans[-1].end_page == 14
    assert "material_contracts" in result.missing_keys


def test_header_scan_fallback_and_missing(session, settings, case, tmp_path):
    path = make_rhp_like_pdf(tmp_path / "rhp.pdf", with_toc=False)
    doc = _parsed_doc(session, settings, case, path)
    result = build_section_map(session, settings, doc)
    assert result.method == "header_scan"
    spans = _spans(session, doc)
    assert "risk_factors" in spans
    assert spans["risk_factors"].start_page == 5
    assert "material_contracts" in result.missing_keys
    assert "material_contracts" not in spans


def test_whitespace_toc_and_section_group_header(session, settings, case, tmp_path):
    toc = (
        "CONTENTS\nSECTION I – GENERAL\n"
        "RISK FACTORS   3\nTHE OFFER 5\nCAPITAL STRUCTURE   7\n"
        "OUR BUSINESS 9\nOUR MANAGEMENT 11"
    )
    pages = ["COVER", "COVER", toc] + ["Body"] * 11
    footers = [None, None] + [str(i) for i in range(1, 13)]
    path = make_text_pdf(tmp_path / "ws.pdf", pages, footers=footers)
    doc = _parsed_doc(session, settings, case, path)
    result = build_section_map(session, settings, doc)
    assert result.method == "toc"
    spans = _spans(session, doc)
    assert spans["capital_structure"].start_page == 9
    assert "general_information" not in spans


def test_rebuild_is_idempotent_and_audited(session, settings, case, tmp_path):
    doc = _parsed_doc(session, settings, case, make_rhp_like_pdf(tmp_path / "rhp.pdf"))
    first = build_section_map(session, settings, doc)
    build_section_map(session, settings, doc)
    rows = session.scalars(select(SectionSpan).where(SectionSpan.document_id == doc.id)).all()
    assert len(rows) == len(first.spans)
    events = session.scalars(
        select(AuditEvent).where(AuditEvent.action == "section_map_built")
    ).all()
    assert len(events) == 2
    assert json.loads(events[0].after_json)["method"] == "toc"
