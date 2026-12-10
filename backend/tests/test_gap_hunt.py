"""Gap hunt: a mandatory field still missing after the first pass is searched for across the
whole index and asked about alone; nothing is ever inferred."""

import re
from datetime import datetime

import pytest

from saakshya.domain import IssueProfile, LifecycleStage
from saakshya.extract.gap_hunt import hunt_gaps
from saakshya.index.page_index import PageIndex
from saakshya.llm import FakeProvider
from saakshya.models import Case
from tests.test_llm_extract import CATALOG, TOTAL, _doc, _item

QUOTE = "The Offer is of up to 12,174,046 Equity Shares"


@pytest.fixture
def case(session):
    c = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
             lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14, 12, 30))  # fmt: skip
    session.add(c)
    session.commit()
    return c


def _pages_sent(prompt: str) -> list[tuple[int, int]]:
    return [(int(d), int(p)) for d, p in re.findall(r"\[DOCUMENT (\d+) PAGE (\d+)", prompt)]


def _answer_from_pages(doc_id):
    """A fake model that answers only from what it was sent: found if the quote is there."""

    def answer(system, prompt, schema):
        for d, p in _pages_sent(prompt):
            block = prompt.split(f"[DOCUMENT {d} PAGE {p}", 1)[1].split("[DOCUMENT ", 1)[0]
            if d == doc_id and QUOTE in block:
                return {"items": [_item(TOTAL, document_id=d, page=p, value_as_written="12,174,046",
                                        verbatim_quote=QUOTE)]}  # fmt: skip
        return {"items": [_item(TOTAL, status="not_found")]}

    return answer


def test_gap_hunt_finds_a_field_on_a_page_outside_its_target_sections(session, case):
    doc = _doc(session, case, [
        "THE OFFER\nThe following table summarises the Offer details.",
        "Risk factors about the market.",
        f"Capital structure. {QUOTE} of face value Rs. 1 each.",
    ], spans=[("the_offer", 1, 1), ("introduction", 1, 1)])  # fmt: skip
    fake = FakeProvider(_answer_from_pages(doc.id))
    index = PageIndex.build(session, case.id)
    out = hunt_gaps(session, case.id, fake, CATALOG, index, "r1", [(TOTAL, None)])
    assert len(fake.calls) == 1
    assert (doc.id, 3) in _pages_sent(fake.calls[0][1])
    found = [c for c in out if c.status == "found"]
    assert len(found) == 1
    c = found[0]
    assert (c.field_id, c.value, c.page_no, c.quote) == (TOTAL, "12174046", 3, QUOTE)
    assert c.extractor == "llm:fake:fake+gap" and c.run_id == "r1"


def test_gap_hunt_never_produces_a_value_for_a_field_absent_from_every_page(session, case):
    doc = _doc(session, case, ["THE OFFER\nDetails to follow.", "Risk factors."],
               spans=[("the_offer", 1, 1)])  # fmt: skip
    fake = FakeProvider(_answer_from_pages(doc.id))
    out = hunt_gaps(session, case.id, fake, CATALOG, PageIndex.build(session, case.id), "r1",
                    [(TOTAL, None)])  # fmt: skip
    assert all(c.status != "found" and c.value is None for c in out)
    assert {c.field_id for c in out} <= {TOTAL}


def test_gap_hunt_skips_non_critical_fields(session, case):
    _doc(session, case, [QUOTE], spans=[("the_offer", 1, 1)])
    non_critical = next(s for s in CATALOG.fields if s.mandatory == "non_critical")
    fake = FakeProvider([])
    out = hunt_gaps(session, case.id, fake, CATALOG, PageIndex.build(session, case.id), "r1",
                    [(non_critical.id, None)])  # fmt: skip
    assert out == [] and fake.calls == []


def test_gap_hunt_asks_only_for_the_missing_periods(session, case):
    rev = "financial.revenue_from_operations"
    _doc(session, case, ["Revenue from Operations 3,626.48 (Rs. in million)"])
    seen = []

    def answer(system, prompt, schema):
        seen.append(schema["properties"]["items"]["items"]["properties"]["period"]["enum"])
        return {"items": []}

    out = hunt_gaps(session, case.id, FakeProvider(answer), CATALOG,
                    PageIndex.build(session, case.id), "r1", [(rev, "FY2025")])  # fmt: skip
    assert seen == [["none", "FY2025"]]
    assert [(c.field_id, c.period, c.status) for c in out] == [(rev, "FY2025", "not_found")]
