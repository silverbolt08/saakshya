import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import select

from saakshya.audit import append_event
from saakshya.db import utc_now
from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage
from saakshya.ingest.registry import DocumentMeta, register_document
from saakshya.models import AuditEvent, Case, SectionSpan
from saakshya.parse.pdf import parse_document
from saakshya.parse.sections import build_section_map, detect_printed_page_numbers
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
    for page_no, title in {5: "RISK FACTORS", 7: "THE OFFER", 9: "CAPITAL STRUCTURE",
                           11: "OUR BUSINESS", 13: "OUR MANAGEMENT"}.items():
        pages[page_no - 1] = title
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


def _custom_doc(session, settings, case, tmp_path, pages):
    footers = [None, None] + [str(i) for i in range(1, len(pages) - 1)]
    path = make_text_pdf(tmp_path / "c.pdf", pages, footers=footers)
    return _parsed_doc(session, settings, case, path)


def _headed(n, headings):
    pages = ["COVER", "COVER"] + ["Body"] * (n - 2)
    for page_no, title in headings.items():
        pages[page_no - 1] = title
    return pages


def test_multipage_toc_with_disclaimer_page(session, settings, case, tmp_path):
    pages = _headed(
        18,
        {7: "RISK FACTORS", 9: "THE OFFER", 11: "CAPITAL STRUCTURE", 13: "OUR BUSINESS",
         15: "OUR MANAGEMENT", 17: "DIVIDEND POLICY"},
    )
    pages[2] = "Please refer to the table of contents on the next page."
    pages[3] = "CONTENTS\nRISK FACTORS ........ 5\nTHE OFFER ........ 7\nCAPITAL STRUCTURE ........ 9"
    pages[4] = "OUR BUSINESS ........ 11\nOUR MANAGEMENT ........ 13\nDIVIDEND POLICY ........ 15"
    footers = [None, None] + [str(i) for i in range(1, 17)]
    path = make_text_pdf(tmp_path / "m.pdf", pages, footers=footers)
    doc = _parsed_doc(session, settings, case, path)
    result = build_section_map(session, settings, doc)
    assert result.method == "toc"
    spans = _spans(session, doc)
    assert spans["dividend_policy"].start_page == 17
    assert spans["risk_factors"].start_page == 7
    assert all(s.method == "toc" for s in spans.values())


def test_group_header_with_page_number_is_not_a_key(session, settings, case, tmp_path):
    toc = (
        "CONTENTS\nRISK FACTORS ........ 3\nTHE OFFER ........ 5\nCAPITAL STRUCTURE ........ 7\n"
        "SECTION V \u2013 FINANCIAL INFORMATION ...... 7\n"
        "RESTATED FINANCIAL INFORMATION ...... 9\nOUR MANAGEMENT ........ 11"
    )
    pages = _headed(
        14,
        {5: "RISK FACTORS", 7: "THE OFFER", 9: "CAPITAL STRUCTURE", 11: "RESTATED FINANCIAL INFORMATION",
         13: "OUR MANAGEMENT"},
    )
    pages[2] = toc
    doc = _custom_doc(session, settings, case, tmp_path, pages)
    result = build_section_map(session, settings, doc)
    assert result.method == "toc"
    assert _spans(session, doc)["restated_financial_information"].start_page == 11


def test_wrapped_toc_title_is_joined(session, settings, case, tmp_path):
    toc = (
        "CONTENTS\nRISK FACTORS ........ 3\nTHE OFFER ........ 5\nCAPITAL STRUCTURE ........ 7\n"
        "MANAGEMENT'S DISCUSSION\nAND ANALYSIS ........ 9\nOUR MANAGEMENT ........ 11"
    )
    pages = _headed(
        14,
        {5: "RISK FACTORS", 7: "THE OFFER", 9: "CAPITAL STRUCTURE", 11: "MANAGEMENT'S DISCUSSION AND ANALYSIS",
         13: "OUR MANAGEMENT"},
    )
    pages[2] = toc
    doc = _custom_doc(session, settings, case, tmp_path, pages)
    build_section_map(session, settings, doc)
    assert _spans(session, doc)["mdna"].start_page == 11


def test_bad_toc_entry_dropped_and_filled_by_header_scan(session, settings, case, tmp_path):
    toc = (
        "CONTENTS\nRISK FACTORS ........ 3\nTHE OFFER ........ 5\nCAPITAL STRUCTURE ........ 7\n"
        "OUR BUSINESS ........ 40\nOUR MANAGEMENT ........ 11\nDIVIDEND POLICY ........ 12\n"
        "INDUSTRY OVERVIEW ........ 13"
    )
    pages = _headed(
        16,
        {5: "RISK FACTORS", 7: "THE OFFER", 9: "CAPITAL STRUCTURE", 11: "OUR BUSINESS",
         13: "OUR MANAGEMENT", 15: "INDUSTRY OVERVIEW"},
    )
    pages[2] = toc
    doc = _custom_doc(session, settings, case, tmp_path, pages)
    result = build_section_map(session, settings, doc)
    spans = _spans(session, doc)
    assert result.method == "toc"
    assert spans["our_business"].start_page == 11
    assert spans["our_business"].method == "header_scan"
    assert spans["capital_structure"].method == "toc"
    assert "dividend_policy" in result.missing_keys and "dividend_policy" not in spans


def test_section_map_queries_pages_not_a_stale_relationship(session, settings, case, tmp_path):
    meta = DocumentMeta(
        doc_type=DocType.rhp, source_owner="Issuer", confidentiality=Confidentiality.public
    )
    doc = register_document(session, settings, case, make_rhp_like_pdf(tmp_path / "rhp.pdf"), meta)
    session.commit()
    assert doc.pages == []  # relationship loaded (empty) before parsing
    parse_document(session, settings, doc)
    result = build_section_map(session, settings, doc)
    assert result.offset == 2
    assert result.spans


def test_toc_line_with_replacement_char_apostrophe_maps_to_mdna():
    from saakshya.parse.sections import _norm, _toc_match

    line = "MANAGEMENT�S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS ..... 405"
    key, _title, printed = _toc_match(line, {
        _norm("MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS"): "mdna"
    })
    assert key == "mdna" and printed == 405
    assert _norm("MANAGEMENT’S") == _norm("MANAGEMENT'S") == "MANAGEMENT'S"


def test_section_map_does_not_hold_a_read_snapshot_while_computing(
    settings, engine, case, tmp_path, monkeypatch
):
    from saakshya.db import make_session_factory
    from saakshya.parse import sections as sections_mod

    factory = make_session_factory(engine)
    with factory() as s:
        meta = DocumentMeta(
            doc_type=DocType.rhp, source_owner="Issuer", confidentiality=Confidentiality.public
        )
        doc = register_document(
            s, settings, s.get(Case, case.id), make_rhp_like_pdf(tmp_path / "rhp.pdf"), meta
        )
        s.commit()
        doc_id = doc.id
    with factory() as s:
        parse_document(s, settings, s.get(type(doc), doc_id))

    real = sections_mod._toc_starts

    def toc_with_concurrent_writer(*args, **kwargs):
        with factory() as other:  # another connection commits while the map is computing
            append_event(
                other, case_id=case.id, actor="x", action="noise", entity_type="x", entity_id="1"
            )
            other.commit()
        return real(*args, **kwargs)

    monkeypatch.setattr(sections_mod, "_toc_starts", toc_with_concurrent_writer)
    with factory() as s:
        result = build_section_map(s, settings, s.get(type(doc), doc_id))  # must not raise 517
    assert result.spans


def test_heading_wrapped_over_two_lines_is_recognised():
    from types import SimpleNamespace

    from saakshya.parse.sections import _heading_keys, _norm

    alias = {_norm("MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS"): "mdna"}
    page = SimpleNamespace(
        text="405 \nMANAGEMENT�S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF \n"
        "OPERATIONS \nThe following discussion is intended"
    )
    assert "mdna" in _heading_keys(page, alias, 5)
