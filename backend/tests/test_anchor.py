"""Quote re-anchoring: an LLM read whose quote is not on the page (a reordered table row, say)
is re-anchored to the single page line that names the field and holds the value."""

from datetime import datetime

import pytest

from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage, ParseStatus
from saakshya.extract.anchor import reanchor
from saakshya.models import Case, Document, Page
from saakshya.verify.gates_345 import gate3
from saakshya.verify.score import gate1, gate2
from tests.test_gates_345 import CATALOG, PL, _lines, _page, cand

REV = CATALOG.get("financial.revenue_from_operations")
LLM = "llm:fake:fake"


@pytest.fixture
def doc(session):
    case = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
                lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14, 12))  # fmt: skip
    session.add(case)
    session.flush()
    d = Document(case_id=case.id, doc_type=DocType.rhp, file_name="rhp.pdf", source_owner="x",
                 confidentiality=Confidentiality.public, sha256="0" * 64, storage_path="p",
                 parse_status=ParseStatus.parsed, hierarchy_rank=1)  # fmt: skip
    session.add(d)
    session.flush()
    return d


def _store(session, doc, page: Page, page_no: int) -> Page:
    p = Page(document_id=doc.id, page_no=page_no, width_pt=612, height_pt=792, text=page.text,
             words_json=page.words_json)  # fmt: skip
    session.add(p)
    session.flush()
    return p


def _llm(doc, period, value, quote, page_no=1, row_label=None):
    c = cand(REV.id, period, value, "million", quote=quote, extractor=LLM,
             document_id=doc.id, page_no=page_no, row_label=row_label)  # fmt: skip
    c.case_id = doc.case_id
    return c


def test_reordered_row_quote_is_reanchored_to_the_single_matching_line(session, doc):
    page = _store(session, doc, PL, 1)
    c = _llm(doc, "FY2026", "362.648", "Revenue from Operations 3,626.48 360.08")
    assert gate1(c, page).result == "fail"
    (new,) = reanchor(session, [c], CATALOG)
    assert new is not c and c.quote == "Revenue from Operations 3,626.48 360.08"  # untouched
    assert new.quote == "Revenue from Operations 360.08 3,626.48 4,690.80 4,281.89"
    assert (new.value, new.period, new.scale, new.page_no, new.document_id) == (
        "362.648", "FY2026", "million", 1, doc.id,
    )  # fmt: skip
    assert new.extractor == LLM + "+anchored" and new.status == "found" and new.error is None
    assert new.run_id == c.run_id and new.case_id == c.case_id and new.unit == c.unit
    assert gate1(new, page).result == "pass"
    assert gate2(new, page, REV).result == "pass"
    assert gate3(new, page, REV).result == "pass"


def test_two_matching_lines_give_no_new_candidate(session, doc):
    _store(session, doc, _page(_lines([
        "Revenue from Operations 3,626.48 (Rs. in million)",
        "Revenue from Operations 3,626.48 (Rs. in million) restated",
    ])), 1)  # fmt: skip
    c = _llm(doc, "FY2026", "362.648", "Revenue from Operations 3,626.48 restated")
    assert reanchor(session, [c], CATALOG) == []


def test_value_not_on_the_page_gives_no_new_candidate(session, doc):
    _store(session, doc, PL, 1)
    c = _llm(doc, "FY2026", "362.649", "Revenue from Operations 3,626.49 360.08")
    assert reanchor(session, [c], CATALOG) == []


def test_line_without_the_field_label_is_not_used(session, doc):
    _store(session, doc, PL, 1)
    c = _llm(doc, "FY2026", "7.291", "Revenue 72.91 13.16")  # Other Income's number
    assert reanchor(session, [c], CATALOG) == []


def test_anchored_candidate_still_fails_gate3_in_the_wrong_period_column(session, doc):
    page = _store(session, doc, PL, 1)
    c = _llm(doc, "FY2025", "362.648", "Revenue from Operations 3,626.48 360.08")
    (new,) = reanchor(session, [c], CATALOG)
    assert gate1(new, page).result == "pass"
    r = gate3(new, page, REV)
    assert r.result == "fail", r.detail


def test_only_found_llm_candidates_failing_gate1_are_reanchored(session, doc):
    page = _store(session, doc, PL, 1)
    on_page = _llm(doc, "FY2026", "362.648", "Revenue from Operations 360.08 3,626.48")
    assert gate1(on_page, page).result == "pass"
    rule = _llm(doc, "FY2026", "362.648", "Revenue from Operations 3,626.48 360.08")
    rule.extractor = "rule:restated_summary"
    missing_page = _llm(doc, "FY2026", "362.648", "Revenue from Operations 3,626.48 360.08",
                        page_no=7)  # fmt: skip
    not_found = _llm(doc, "FY2026", "362.648", "Revenue from Operations 3,626.48 360.08")
    not_found.status, not_found.value = "not_found", None
    assert reanchor(session, [on_page, rule, missing_page, not_found], CATALOG) == []


def test_row_label_can_name_the_line(session, doc):
    _store(
        session, doc, _page(_lines(["Income from sale of products 3,626.48 (Rs. in million)"])), 1
    )
    c = _llm(doc, "FY2026", "362.648", "Income from sale of products 3,626.48",
             row_label="Income from sale of products")  # fmt: skip
    c.quote = "sale of products Income 3,626.48"
    (new,) = reanchor(session, [c], CATALOG)
    assert new.quote == "Income from sale of products 3,626.48 (Rs. in million)"


def test_anchored_candidate_keeps_a_row_label_only_if_it_is_on_the_line(session, doc):
    _store(session, doc, PL, 1)
    c = _llm(doc, "FY2026", "362.648", "Revenue from Operations 3,626.48 360.08",
             row_label="Post-Offer")  # fmt: skip
    (new,) = reanchor(session, [c], CATALOG)
    assert new.row_label is None
    c.row_label = "Revenue from Operations"
    (new,) = reanchor(session, [c], CATALOG)
    assert new.row_label == "Revenue from Operations"
