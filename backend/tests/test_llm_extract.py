import json
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from saakshya.catalog import load_field_catalog
from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage, ParseStatus
from saakshya.extract.llm_extract import case_periods, extract_with_llm
from saakshya.index.page_index import PageRef
from saakshya.llm import Capabilities, FakeProvider, LLMError, ReplayMiss, ResidencyError
from saakshya.models import Case, Document, Page, SectionSpan

ROOT = Path(__file__).resolve().parents[2]
CATALOG = load_field_catalog(
    ROOT / "config" / "field_catalog.yaml", ROOT / "config" / "rhp_sections.yaml"
)
TOTAL = "issue.total_issue_shares"
OFS_SIZE = "issue.ofs_size"
OPEN = "issue.bid_open_date"
REV = "financial.revenue_from_operations"


@pytest.fixture
def case(session):
    c = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
             lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14, 12, 30))  # fmt: skip
    session.add(c)
    session.commit()
    return c


def _doc(session, case, texts, *, conf=Confidentiality.public, doc_type=DocType.rhp, spans=()):
    d = Document(
        case_id=case.id, doc_type=doc_type, file_name="rhp.pdf", source_owner="x",
        confidentiality=conf, sha256="0" * 64, storage_path="p", parse_status=ParseStatus.parsed,
    )  # fmt: skip
    session.add(d)
    session.flush()
    for i, t in enumerate(texts, 1):
        session.add(Page(document_id=d.id, page_no=i, width_pt=612, height_pt=792, text=t))
    for key, a, b in spans:
        session.add(SectionSpan(document_id=d.id, section_key=key, title_as_found=key,
                                start_page=a, end_page=b, method="toc"))  # fmt: skip
    session.commit()
    return d


def _item(fid, **kw):
    base = {"field_id": fid, "period": "none", "status": "found", "value_as_written": "",
            "scale": "none", "document_id": 1, "page": 1, "verbatim_quote": "", "row_label": ""}  # fmt: skip
    base.update(kw)
    return base


def _run(session, case, provider, fids, **kw):
    fields = [CATALOG.get(f) for f in fids]
    return extract_with_llm(session, case.id, provider, CATALOG, run_id="r1", fields=fields, **kw)


@pytest.fixture
def offer_doc(session, case):
    return _doc(
        session, case,
        [
            (
                "The Offer is of up to 12,174,046 Equity Shares aggregating Rs. 1,234.5 million. "
                "Bid/Offer Opens On Monday, October 12, 2026"
            ),
            "unrelated page about risk",
        ],
        spans=[("the_offer", 1, 1)],
    )


def test_case_periods_from_as_of(session, case):
    # Tonbo: as_of 14 Oct 2026. Q2 ended only two weeks earlier and is not yet in any RHP, so
    # the stub is the latest quarter that ended at least 45 days before as_of: Q1FY2027.
    assert case_periods(session, case.id) == ["Q1FY2027", "FY2026", "FY2025", "FY2024"]
    case.as_of = datetime(2027, 2, 1)  # Dec 31 is 32 days back; Sep 30 is the stub
    assert case_periods(session, case.id)[0] == "Q2FY2027"
    case.as_of = datetime(2026, 5, 20)  # no quarter of FY2027 has ended yet: no stub
    assert case_periods(session, case.id) == ["FY2026", "FY2025", "FY2024"]


@pytest.mark.parametrize(
    ("text", "stub"),
    [
        ("Restated Statement of Profit and Loss As At 30-06-2026 31-03-2026", "Q1FY2027"),
        ("for the period ended June 30, 2026 and March 31, 2026", "Q1FY2027"),
        ("for the period ended 30th September 2026", "Q2FY2027"),
        ("for the year ended March 31, 2026 only", "Q2FY2027"),  # no stub date printed: date rule
    ],
)
def test_case_periods_stub_is_the_quarter_the_rhp_prints(session, case, text, stub):
    # Govindah: as_of 10 Dec 2026, so Q1 and Q2 both ended 45+ days before; the RHP's restated
    # statements stop at June 30 (an RHP may carry results up to six months old).
    case.as_of = datetime(2026, 12, 10, 12, 30)
    _doc(session, case, ["cover", text, "after"], spans=[("restated_financial_information", 2, 2)])
    assert case_periods(session, case.id) == [stub, "FY2026", "FY2025", "FY2024"]


def test_case_periods_ignores_a_later_date_in_a_notes_paragraph(session, case):
    case.as_of = datetime(2026, 12, 10, 12, 30)
    notes = ("Subsequent events: on September 30, 2026 the Company allotted bonus shares. "
             "Statement of profit and loss for the period ended June 30, 2026")  # fmt: skip
    _doc(session, case, ["auditor's report covering the restated statements", notes],
         spans=[("restated_financial_information", 1, 2)])  # fmt: skip
    assert case_periods(session, case.id)[0] == "Q1FY2027"


def test_case_periods_reads_only_the_restated_section(session, case):
    case.as_of = datetime(2026, 12, 10, 12, 30)
    _doc(session, case, ["litigation as on September 30, 2026", "As at June 30, 2026"],
         spans=[("restated_financial_information", 2, 2)])  # fmt: skip
    assert case_periods(session, case.id)[0] == "Q1FY2027"


def test_found_item_becomes_canonical_candidate(session, case, offer_doc):
    fake = FakeProvider([{"items": [
        _item(TOTAL, document_id=offer_doc.id, page=1, value_as_written="12,174,046",
              verbatim_quote="The Offer is of up to 12,174,046 Equity Shares",
              row_label="Offer size"),
        _item(OFS_SIZE, document_id=offer_doc.id, page=1, value_as_written="1,234.5",
              scale="million", verbatim_quote="aggregating Rs. 1,234.5 million"),
        _item(OPEN, document_id=offer_doc.id, page=1, value_as_written="Monday, October 12, 2026",
              verbatim_quote="Bid/Offer Opens On Monday, October 12, 2026"),
    ]}])  # fmt: skip
    out = _run(session, case, fake, [TOTAL, OFS_SIZE, OPEN])
    by = {c.field_id: c for c in out}
    assert by[TOTAL].value == "12174046" and by[TOTAL].status == "found"
    assert by[TOTAL].period is None and by[TOTAL].page_no == 1
    assert by[TOTAL].document_id == offer_doc.id
    assert by[TOTAL].extractor == "llm:fake:fake" and by[TOTAL].run_id == "r1"
    assert by[TOTAL].quote.startswith("The Offer is of up to") and by[TOTAL].basis is None
    assert Decimal(by[OFS_SIZE].value) == Decimal("123.45") and by[OFS_SIZE].scale == "million"
    assert by[OPEN].value == "2026-10-12"
    assert all(c.id is None for c in out)  # unsaved: the caller saves


def test_not_found_and_omitted_items(session, case, offer_doc):
    fake = FakeProvider([{"items": [_item(TOTAL, status="not_found")]}])
    out = _run(session, case, fake, [TOTAL, OFS_SIZE])
    by = {c.field_id: c for c in out}
    assert by[TOTAL].status == "not_found" and by[TOTAL].value is None
    assert by[TOTAL].document_id == offer_doc.id  # falls back to the group's first document
    assert by[OFS_SIZE].status == "not_found" and "no answer" in by[OFS_SIZE].error


def test_cited_page_not_sent_is_an_error(session, case, offer_doc):
    fake = FakeProvider([{"items": [
        _item(TOTAL, document_id=offer_doc.id, page=9999, value_as_written="12,174,046",
              verbatim_quote="12,174,046 Equity Shares")]}])  # fmt: skip
    (c,) = _run(session, case, fake, [TOTAL])
    assert c.status == "error" and c.value is None and c.page_no is None
    assert c.document_id == offer_doc.id and "cited page not among pages sent" in c.error


def test_page_of_a_routed_but_unsent_page_is_an_error(session, case, offer_doc):
    fake = FakeProvider([{"items": [
        _item(TOTAL, document_id=offer_doc.id, page=2, value_as_written="5",
              verbatim_quote="5 shares")]}])  # page 2 exists but is outside the_offer
    (c,) = _run(session, case, fake, [TOTAL])
    assert c.status == "error" and c.page_no is None


def test_cited_document_not_sent_is_an_error_not_a_fallback(session, case, offer_doc):
    fake = FakeProvider([{"items": [
        _item(TOTAL, document_id=99, page=1, value_as_written="5", verbatim_quote="5 shares")]}])
    (c,) = _run(session, case, fake, [TOTAL])
    assert c.status == "error" and c.value is None and c.document_id == offer_doc.id
    assert "99" in c.error and "not among documents sent" in c.error


@pytest.mark.parametrize("written", ["twelve", "12,174,046 and 13", "", "n/a"])
def test_unparseable_value_is_an_error_candidate(session, case, offer_doc, written):
    fake = FakeProvider([{"items": [
        _item(TOTAL, document_id=offer_doc.id, value_as_written=written, verbatim_quote="q")]}])
    (c,) = _run(session, case, fake, [TOTAL])
    assert c.status == "error" and c.value is None and c.error


def test_invalid_json_retried_once_then_errors(session, case, offer_doc):
    calls = []

    def boom(system, prompt, schema):
        calls.append(1)
        raise LLMError("model returned non-JSON output")

    out = _run(session, case, FakeProvider(boom), [TOTAL, OFS_SIZE])
    assert len(calls) == 2
    assert {c.field_id for c in out} == {TOTAL, OFS_SIZE}
    assert all(c.status == "error" and "non-JSON" in c.error for c in out)


def test_wrong_shape_retried_then_second_answer_used(session, case, offer_doc):
    fake = FakeProvider([{"nope": 1}, {"items": [_item(TOTAL, status="not_found")]}])
    (c,) = _run(session, case, fake, [TOTAL])
    assert len(fake.calls) == 2 and c.status == "not_found"


def test_replay_miss_is_not_swallowed(session, case, offer_doc):
    def miss(system, prompt, schema):
        raise ReplayMiss("no recording")

    with pytest.raises(ReplayMiss):
        _run(session, case, FakeProvider(miss), [TOTAL])


def test_confidential_document_with_non_local_provider_raises(session, case):
    _doc(session, case, ["The Offer is of up to 5 Equity Shares"],
         conf=Confidentiality.confidential, spans=[("the_offer", 1, 1)])  # fmt: skip
    fake = FakeProvider([{"items": []}], local=False)
    with pytest.raises(ResidencyError):
        _run(session, case, fake, [TOTAL])
    assert fake.calls == []
    ok = FakeProvider([{"items": []}], local=True)  # a local model may read it
    _run(session, case, ok, [TOTAL])
    assert len(ok.calls) == 1


def test_prompt_has_page_markers_and_fits_budget(session, case):
    pages = [f"Page {i} filler " + "word " * 300 for i in range(1, 9)]
    pages[5] += " The Offer is of up to 12,174,046 Equity Shares total issue shares"
    d = _doc(session, case, pages, spans=[("the_offer", 1, 8)])
    fake = FakeProvider([{"items": []}])
    fake.capabilities = Capabilities(local=True, max_input_tokens=1200, json_schema=True)
    _run(session, case, fake, [TOTAL])
    system, prompt, schema = fake.calls[0]
    assert len(system) + len(prompt) + len(json.dumps(schema)) <= 1200 * 2.5
    assert f"[DOCUMENT {d.id} PAGE 6]" in prompt  # the BM25-relevant page survived trimming
    assert "[DOCUMENT" in prompt and prompt.count("[DOCUMENT") < 8
    assert prompt.index("PAGE 6]") > 0
    nos = [int(n) for n in re.findall(r"\[DOCUMENT \d+ PAGE (\d+)\]", prompt)]
    assert nos == sorted(nos)


def test_all_routed_pages_sent_when_within_budget(session, case, offer_doc):
    fake = FakeProvider([{"items": []}])
    _run(session, case, fake, [TOTAL])
    prompt = fake.calls[0][1]
    assert f"[DOCUMENT {offer_doc.id} PAGE 1]" in prompt
    assert "unrelated page" not in prompt  # page 2 is outside the_offer


def test_schema_enums_and_periods(session, case, offer_doc):
    fake = FakeProvider([{"items": []}])
    _run(session, case, fake, [TOTAL, OFS_SIZE])
    schema = fake.calls[0][2]
    item = schema["properties"]["items"]["items"]["properties"]
    assert set(item["field_id"]["enum"]) == {TOTAL, OFS_SIZE}
    assert item["period"]["enum"] == ["none"]
    assert item["scale"]["enum"] == ["none", "thousand", "lakh", "million", "crore"]
    assert item["status"]["enum"] == ["found", "not_found"]
    d = _doc(session, case, ["Revenue"], spans=[("restated_financial_information", 1, 1)])
    fake2 = FakeProvider([{"items": []}])
    _run(session, case, fake2, [REV])
    enum = fake2.calls[0][2]["properties"]["items"]["items"]["properties"]["period"]["enum"]
    assert set(enum) == {"none", "Q1FY2027", "FY2026", "FY2025", "FY2024"} and d.id


def test_annual_field_requests_every_period_and_rejects_bad_period(session, case):
    d = _doc(session, case, ["Revenue from operations 1,000 2,000"],
             spans=[("restated_financial_information", 1, 1)])  # fmt: skip
    fake = FakeProvider([{"items": [
        _item(REV, period="FY2026", document_id=d.id, value_as_written="2,000",
              verbatim_quote="Revenue from operations 1,000 2,000", scale="million"),
        _item(REV, period="FY1999", document_id=d.id, value_as_written="5", scale="million",
              verbatim_quote="5"),
    ]}])  # fmt: skip
    out = _run(session, case, fake, [REV])
    by = {c.period: c for c in out}
    assert set(by) == {"Q1FY2027", "FY2026", "FY2025", "FY2024", None}
    assert by["FY2026"].status == "found" and by["FY2026"].value == "200"
    assert by["FY2025"].status == "not_found"
    assert by[None].status == "error" and "FY1999" in by[None].error


def test_per_share_and_percent_are_never_scaled(session, case, offer_doc):
    eps = "financial.eps_basic"
    d = offer_doc
    fake = FakeProvider([{"items": [
        _item(eps, period="FY2026", document_id=d.id, value_as_written="3.25", scale="crore",
              verbatim_quote="EPS 3.25")]}])  # fmt: skip
    out = _run(session, case, fake, [eps], pages_override={"restated_financial_information": [PageRef(d.id, 1)]})  # fmt: skip
    by = {c.period: c for c in out}
    assert by["FY2026"].value == "3.25" and by["FY2026"].scale == "none"


def test_pages_override_replaces_routing(session, case, offer_doc):
    fake = FakeProvider([{"items": []}])
    _run(session, case, fake, [TOTAL], pages_override={"the_offer": [PageRef(offer_doc.id, 2)]})
    prompt = fake.calls[0][1]
    assert "PAGE 2]" in prompt and "PAGE 1]" not in prompt


def test_empty_routing_falls_back_to_search(session, case):
    d = _doc(session, case, ["nothing here", "The Offer total issue shares 12,174,046"])
    fake = FakeProvider([{"items": []}])
    _run(session, case, fake, [TOTAL])  # no section spans at all
    assert f"[DOCUMENT {d.id} PAGE 2]" in fake.calls[0][1]


def test_large_groups_are_split_into_calls(session, case):
    d = _doc(session, case, ["Revenue from operations total income"],
             spans=[("restated_financial_information", 1, 1)])  # fmt: skip
    fake = FakeProvider(lambda s, p, sc: {"items": []})
    fids = [s.id for s in CATALOG.fields if s.periods == "annual_3_plus_stub"
            and s.target_sections[:1] == ["restated_financial_information"]]  # fmt: skip
    out = _run(session, case, fake, fids)
    assert len(fake.calls) > 1
    assert len(out) == len(fids) * 4 and {c.document_id for c in out} == {d.id}


BAD = [["x"], {"a": 1}, 7, True]


@pytest.mark.parametrize("key", ["field_id", "period", "status", "value_as_written", "scale",
                                 "document_id", "page", "verbatim_quote", "row_label"])  # fmt: skip
@pytest.mark.parametrize("bad", BAD)
def test_malformed_item_values_never_crash(session, case, offer_doc, key, bad):
    item = _item(TOTAL, document_id=offer_doc.id, page=1, value_as_written="12,174,046",
                 verbatim_quote="12,174,046 Equity Shares")  # fmt: skip
    item[key] = bad
    out = _run(session, case, FakeProvider([{"items": [item]}]), [TOTAL])
    assert [c.field_id for c in out] == [TOTAL]  # one row for the one requested (field, period)
    assert out[0].status in ("error", "not_found")
    assert out[0].value is None or out[0].status == "found"


def test_unusable_items_are_skipped(session, case, offer_doc):
    out = _run(session, case, FakeProvider([{"items": [{"field_id": ["a"]}, {}, {"field_id": 3}]}]),
               [TOTAL])  # fmt: skip
    assert [c.status for c in out] == ["not_found"]


def test_status_must_be_exactly_found(session, case, offer_doc):
    for status in ("Found", "ok", ""):
        fake = FakeProvider([{"items": [_item(TOTAL, status=status, document_id=offer_doc.id,
                              page=1, value_as_written="5", verbatim_quote="5 shares")]}])  # fmt: skip
        (c,) = _run(session, case, fake, [TOTAL])
        assert c.status == "error" and c.value is None


def test_trimmed_pages_are_recorded_on_not_found(session, case):
    pages = [f"Page {i} filler " + "word " * 300 for i in range(1, 9)]
    pages[5] += " total issue shares 12,174,046"
    _doc(session, case, pages, spans=[("the_offer", 1, 8)])
    fake = FakeProvider([{"items": [_item(TOTAL, status="not_found")]}])
    fake.capabilities = Capabilities(local=True, max_input_tokens=1200, json_schema=True)
    out = _run(session, case, fake, [TOTAL, OFS_SIZE])
    assert len(out) == 2 and all(c.status == "not_found" for c in out)
    for c in out:
        assert re.search(r"\d of 8 routed pages sent; value may be on an unsent page", c.error)
    assert "no answer" in next(c for c in out if c.field_id == OFS_SIZE).error


def test_no_trim_note_when_everything_was_sent(session, case, offer_doc):
    fake = FakeProvider([{"items": [_item(TOTAL, status="not_found")]}])
    (c,) = _run(session, case, fake, [TOTAL])
    assert c.error is None


def test_no_routed_pages_still_yields_rows(session, case):
    d = _doc(session, case, ["blank"])  # a document, but no page mentions any query word
    fake = FakeProvider([{"items": []}])
    out = _run(session, case, fake, [TOTAL, REV])
    assert fake.calls == []
    assert {c.field_id for c in out} == {TOTAL, REV} and len(out) == 1 + 4
    assert all(c.status == "error" and c.document_id == d.id and "no pages" in c.error
               for c in out)  # fmt: skip


def test_fallback_document_is_parsed_and_not_a_duplicate(session, case):
    bad = _doc(session, case, ["blank"])
    bad.parse_status = ParseStatus.failed
    dup = _doc(session, case, ["blank"])
    dup.duplicate_of = bad.id
    good = _doc(session, case, ["blank"])
    session.commit()
    out = _run(session, case, FakeProvider([{"items": []}]), [TOTAL])
    assert out and {c.document_id for c in out} == {good.id}


def test_no_document_at_all_returns_nothing(session, case):
    assert _run(session, case, FakeProvider([]), [TOTAL]) == []


def test_marker_carries_confident_table_unit(session, case):
    d = _doc(session, case, ["(\u20b9 in million)\nRevenue from operations 1,000", "No unit here 5"],
             spans=[("restated_financial_information", 1, 2)])  # fmt: skip
    fake = FakeProvider([{"items": []}])
    _run(session, case, fake, [REV])
    prompt, system = fake.calls[0][1], fake.calls[0][0]
    assert f"[DOCUMENT {d.id} PAGE 1 | table unit: million]" in prompt
    assert f"[DOCUMENT {d.id} PAGE 2]" in prompt
    assert "overrides" in system and "per-share" in system


def test_items_per_call_is_six():
    from saakshya.extract.llm_extract import MAX_ITEMS_PER_CALL

    assert MAX_ITEMS_PER_CALL == 6


def test_replay_miss_can_become_error_candidates_and_the_run_continues(session, case, offer_doc):
    calls = []

    def miss_first(system, prompt, schema):
        calls.append(1)
        if len(calls) == 1:
            raise ReplayMiss("no recording")
        return {"items": [_item(REV, period="FY2026", status="not_found")]}

    _doc(session, case, ["Revenue from Operations 3,626.48"],
         spans=[("restated_financial_information", 1, 1)])  # fmt: skip
    out = _run(session, case, FakeProvider(miss_first), [TOTAL, REV], on_replay_miss="error")
    assert len(calls) == 2  # two groups: the_offer, then the restated financials
    total = [c for c in out if c.field_id == TOTAL]
    assert len(total) == 1 and total[0].status == "error" and total[0].error == "no recording"
    assert total[0].document_id == offer_doc.id
    assert {c.status for c in out if c.field_id == REV} == {"not_found"}


def test_prompt_numbers_documents_within_the_case(session, case):
    """A second case's documents have database ids that depend on what was seeded before it;
    the prompt numbers them 1, 2, ... within the case so recorded answers stay valid, and the
    model's document number maps back to the real id."""
    other = Case(slug="o", issuer_name="O", issue_profile=IssueProfile.mainboard,
                 lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14, 12, 30))  # fmt: skip
    session.add(other)
    session.commit()
    _doc(session, other, ["filler"])
    _doc(session, other, ["filler"])
    d = _doc(session, case, ["The Offer is of up to 12,174,046 Equity Shares"],
             spans=[("the_offer", 1, 1)])  # fmt: skip
    assert d.id == 3
    seen = []

    def answer(system, prompt, schema):
        seen.append(prompt)
        return {"items": [_item(TOTAL, document_id=1, page=1, value_as_written="12,174,046",
                                verbatim_quote="The Offer is of up to 12,174,046 Equity Shares")]}  # fmt: skip

    out = _run(session, case, FakeProvider(answer), [TOTAL])
    assert "[DOCUMENT 1 PAGE 1]" in seen[0] and "[DOCUMENT 3 " not in seen[0]
    got = next(c for c in out if c.field_id == TOTAL)
    assert got.status == "found" and got.document_id == d.id and got.page_no == 1
