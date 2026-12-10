"""Gates 1-2 wrappers (with two-engine OCR), gate-count confidence, choosing, field values."""

import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from saakshya.catalog import FieldCatalog, load_field_catalog
from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage, ParseStatus
from saakshya.models import Case, Document, FieldCandidate, FieldValue, Page
from saakshya.verify.gates_345 import GateResult, load_validators
from saakshya.verify.score import (
    Scored,
    build_field_values,
    choose,
    classify,
    evaluate,
    gate1,
    gate2,
)
from tests.test_gates_345 import PL, cand

ROOT = Path(__file__).resolve().parents[2]
CATALOG = load_field_catalog(
    ROOT / "config" / "field_catalog.yaml", ROOT / "config" / "rhp_sections.yaml"
)
VALIDATORS = load_validators(ROOT / "config" / "validators.yaml")
SIZE = CATALOG.get("issue.total_issue_size_at_upper")  # any INR_crore point-in-time field


def _scan(text_a, text_b, conf_b=0.9):
    return Page(document_id=1, page_no=1, width_pt=612, height_pt=792, text=text_a,
                words_json="[]", is_scanned=True, ocr_b_text=text_b, ocr_b_confidence=conf_b)  # fmt: skip


def _size(value, quote):
    return cand(SIZE.id, None, value, "crore", quote=quote)


# --- gates 1-2 ---------------------------------------------------------------------------


def test_gate1_and_gate2_on_a_text_page():
    c = cand("financial.revenue_from_operations", "FY2026", "362.648", "million",
             quote="Revenue from Operations 360.08 3,626.48")  # fmt: skip
    assert gate1(c, PL).result == "pass"
    assert gate2(c, PL, CATALOG.get(c.field_id)).result == "pass"
    c.quote = "Revenue from Operations 3,626.49"
    assert gate1(c, PL).result == "fail"
    assert gate2(c, PL, CATALOG.get(c.field_id)).result == "fail"


def test_gate1_fails_without_page_or_quote():
    c = _size("1", "q")
    assert gate1(c, None).result == "fail"
    c.quote = None
    assert gate1(c, PL).result == "fail"
    assert gate2(c, PL, SIZE).result == "fail"


def test_scanned_page_engines_disagree_fails_gate2_for_both_readings():
    # Review focus 3: Tesseract reads 852.18, RapidOCR reads 852.13.
    page = _scan("Single issuer limit 852.18 crore", "Single issuer limit 852.13 crore")
    a = _size("852.18", "Single issuer limit 852.18 crore")
    b = _size("852.13", "Single issuer limit 852.13 crore")
    assert gate2(a, page, SIZE).result == "fail"
    assert gate2(b, page, SIZE).result == "fail"
    agree = _scan("Single issuer limit 852.18 crore", "Single issuer limit 852.18 crore")
    assert gate2(a, agree, SIZE).result == "pass"


def test_scanned_page_without_engine_b_reading_is_not_a_disagreement():
    page = _scan("Single issuer limit 852.18 crore", "", conf_b=None)
    assert gate2(_size("852.18", "Single issuer limit 852.18 crore"), page, SIZE).result == "pass"


def test_engine_b_is_narrowed_to_the_quote_region():
    # B reads the quoted line differently; the same number elsewhere on B's page must not pass.
    page = _scan(
        "Single issuer limit 852.18 crore\nAnnual sector limit 300.00 crore",
        "Single issuer limit 852.13 crore\nAnnual sector limit 852.18 crore",
    )
    assert gate2(_size("852.18", "Single issuer limit 852.18 crore"), page, SIZE).result == "fail"


def test_whole_page_fallback_needs_the_same_count_in_both_engines():
    # a quote with no words cannot be located: both engines' whole pages are compared
    a = "limit 852.18\nother 852.18"
    c = _size("852.18", "852.18")
    assert gate2(c, _scan(a, "limit 852.18\nother 852.13"), SIZE).result == "fail"
    assert gate2(c, _scan(a, "limit 852.18\nother 852.18"), SIZE).result == "pass"


def test_tied_regions_must_all_hold_the_value():
    # two lines match the quote's words equally well; only one holds the value
    page = _scan(
        "Single issuer limit 852.18 crore\nSingle issuer limit 900.00 crore",
        "Single issuer limit 852.18 crore\nSingle issuer limit 900.00 crore",
    )
    assert gate2(_size("852.18", "Single issuer limit 852.18 crore"), page, SIZE).result == "fail"


# --- classify / evaluate / choose ----------------------------------------------------------


def _results(*marks):
    names = {"p": "pass", "f": "fail", "n": "n/a"}
    return [GateResult(i, names[m], "") for i, m in enumerate(marks, 1)]


@pytest.mark.parametrize(
    ("marks", "status"),
    [
        ("ppppp", "usable"),
        ("ppnnn", "usable"),  # n/a counts as passed
        ("ppppf", "review"),
        ("ppfnn", "review"),
        ("ppffn", "exception"),
        ("ppfff", "exception"),
        ("fffff", "exception"),
    ],
)
def test_classify_boundaries(marks, status):
    assert classify(_results(*marks)) == status


def test_evaluate_runs_five_gates_in_order():
    spec = CATALOG.get("financial.revenue_from_operations")
    c = cand(spec.id, "FY2026", "362.648", "million",
             quote="Revenue from Operations 360.08 3,626.48")  # fmt: skip
    llm = cand(spec.id, "FY2026", "362.648", "million", quote="Revenue from Operations 3,626.48",
               extractor="llm:ollama:q")  # fmt: skip
    llm.page_no = 2  # agreement counts only from another extractor on another page
    res = evaluate(c, PL, spec, peers=[], others=[llm], validators=VALIDATORS)
    assert [r.gate for r in res] == [1, 2, 3, 4, 5]
    assert [r.result for r in res] == ["pass", "pass", "pass", "n/a", "pass"]


def _scored(marks, extractor="rule:x", rank=1, page_no=1):
    c = cand("financial.revenue_from_operations", "FY2026", "1", quote="q", extractor=extractor,
             page_no=page_no)  # fmt: skip
    return Scored(c, _results(*marks), rank)


def test_choose_most_gates_first_even_over_a_rule():
    rule = _scored("ppfpp")
    llm = _scored("ppppp", extractor="llm:o:q")
    assert choose([rule, llm]) is llm


def test_choose_rule_over_llm_at_equal_gates():
    llm = _scored("ppppf", extractor="llm:o:q", rank=1)
    rule = _scored("ppppf", extractor="rule:x", rank=3)
    assert choose([llm, rule]) is rule


def test_choose_more_authoritative_source_at_equal_gates_and_extractor():
    snap = _scored("ppppp", rank=5)
    rhp = _scored("ppppp", rank=1)
    unranked = _scored("ppppp", rank=None)
    assert choose([snap, unranked, rhp]) is rhp


def test_choose_never_picks_a_candidate_failing_gate_1_or_2():
    assert choose([_scored("fpnnn"), _scored("pfnnn")]) is None
    ok = _scored("ppfff")
    assert choose([_scored("fpppp"), ok]) is ok


# --- build_field_values ------------------------------------------------------------------


@pytest.fixture
def db(session):
    case = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
                lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14, 12))  # fmt: skip
    session.add(case)
    session.flush()
    doc = Document(case_id=case.id, doc_type=DocType.rhp, file_name="rhp.pdf", source_owner="x",
                   confidentiality=Confidentiality.public, sha256="0" * 64, storage_path="p",
                   parse_status=ParseStatus.parsed, hierarchy_rank=1)  # fmt: skip
    session.add(doc)
    session.flush()
    session.add(Page(document_id=doc.id, page_no=1, width_pt=612, height_pt=792, text=PL.text,
                     words_json=PL.words_json))  # fmt: skip
    session.commit()
    return session, case, doc


SMALL = FieldCatalog(fields=[CATALOG.get(f) for f in (
    "financial.revenue_from_operations", "financial.total_income", "financial.finance_costs",
    "financial.ebitda", "issue.issue_type",
)])  # fmt: skip


def _add(session, case, doc, field_id, period, value, quote, *, extractor="rule:restated_summary",
         run_id="run1", status="found", basis=None):  # fmt: skip
    c = cand(field_id, period, value, "million", quote=quote, extractor=extractor,
             document_id=doc.id)  # fmt: skip
    c.case_id, c.run_id, c.status, c.basis = case.id, run_id, status, basis
    if status != "found":
        c.value = None
    session.add(c)
    session.flush()
    return c


def _values(session, case, run_id="run1"):
    rows = session.scalars(
        select(FieldValue).where(FieldValue.case_id == case.id, FieldValue.run_id == run_id)
    )
    return {(v.field_id, v.period): v for v in rows}


def test_build_field_values(db):
    session, case, doc = db
    rev, tot, fin = ("financial.revenue_from_operations", "financial.total_income",
                     "financial.finance_costs")  # fmt: skip
    rule26 = _add(session, case, doc, rev, "FY2026", "362.648",
                  "Revenue from Operations 360.08 3,626.48")  # fmt: skip
    _add(session, case, doc, rev, "FY2026", "362.648", "Revenue from Operations 360.08 3,626.48",
         extractor="llm:ollama:q")  # fmt: skip
    rule25 = _add(session, case, doc, rev, "FY2025", "469.08",
                  "Revenue from Operations 360.08 3,626.48 4,690.80")  # fmt: skip
    # a wrong LLM read (the FY2026 number labelled FY2025) must not downgrade the rule read
    _add(session, case, doc, rev, "FY2025", "362.648", "Revenue from Operations 360.08 3,626.48",
         extractor="llm:ollama:q")  # fmt: skip
    # FY2024: the chosen rule read states no basis; another read says standalone
    _add(session, case, doc, rev, "FY2024", "428.189",
         "Revenue from Operations 360.08 3,626.48 4,690.80 4,281.89")  # fmt: skip
    _add(session, case, doc, rev, "FY2024", "428.189",
         "Revenue from Operations 360.08 3,626.48 4,690.80 4,281.89", extractor="llm:ollama:q",
         basis="standalone")  # fmt: skip
    # only a wrong-column LLM read: review at best, never usable
    _add(session, case, doc, fin, "FY2026", "3.636", "Finance Costs 36.36",
         extractor="llm:ollama:q")  # fmt: skip
    # quote not on the page: fails gate 1, so the field is missing
    _add(session, case, doc, tot, "FY2026", "369.939", "Total Income 3,699.39 (restated)",
         extractor="llm:ollama:q")  # fmt: skip
    # not_found / error rows and other runs are ignored
    _add(session, case, doc, "financial.ebitda", "FY2026", None, None, status="not_found")
    _add(session, case, doc, "financial.ebitda", None, None, None, status="error")
    _add(session, case, doc, "financial.ebitda", "FY2025", "1", "q", run_id="other")
    session.commit()

    out = build_field_values(session, case.id, "run1", SMALL, validators=VALIDATORS)
    session.commit()
    vals = _values(session, case)
    assert len(out) == len(vals) == 4 * 4 + 1  # 4 annual fields x 4 periods + issue_type
    assert {p for (_, p) in vals} == {"Q1FY2027", "FY2026", "FY2025", "FY2024", None}

    v = vals[(rev, "FY2026")]
    assert (v.status, v.value, v.candidate_id, v.gates_passed) == (
        "usable",
        "362.648",
        rule26.id,
        5,
    )
    gates = json.loads(v.gates_json)
    assert [g["gate"] for g in gates] == [1, 2, 3, 4, 5]
    # the LLM read agrees from the same page: consistent, not independent
    assert gates[4]["result"] == "n/a" and "same page" in gates[4]["detail"]
    v = vals[(rev, "FY2025")]
    assert (v.status, v.value, v.candidate_id) == ("usable", "469.08", rule25.id)
    v = vals[(rev, "FY2024")]
    assert v.status == "usable" and v.basis == "standalone"
    v = vals[(fin, "FY2026")]
    assert v.status in ("review", "exception") and v.value == "3.636"
    for key in [(tot, "FY2026"), ("financial.ebitda", "FY2026"), ("financial.ebitda", "FY2025"),
                ("issue.issue_type", None), (rev, "Q1FY2027")]:  # fmt: skip
        v = vals[key]
        assert (v.status, v.value, v.candidate_id, v.gates_passed) == ("missing", None, None, 0), (
            key
        )
        assert v.unit == CATALOG.get(key[0]).unit


def test_build_field_values_twice_for_one_run_replaces_the_rows(db):
    session, case, doc = db
    _add(session, case, doc, "financial.revenue_from_operations", "FY2026", "362.648",
         "Revenue from Operations 360.08 3,626.48")  # fmt: skip
    session.commit()
    build_field_values(session, case.id, "run1", SMALL, validators=VALIDATORS)
    session.commit()
    build_field_values(session, case.id, "run1", SMALL, validators=VALIDATORS)
    session.commit()
    assert len(_values(session, case)) == 17


def test_build_field_values_only_for_the_case_profile(db):
    session, case, _ = db
    sme_only = CATALOG.get("issue.sme_market_maker")
    cat = FieldCatalog(fields=[sme_only, CATALOG.get("issue.issue_type")])
    out = build_field_values(session, case.id, "run1", cat, validators=VALIDATORS)
    assert {v.field_id for v in out} == {"issue.issue_type"}


def test_candidate_from_a_missing_page_is_not_chosen(db):
    session, case, doc = db
    c = _add(session, case, doc, "financial.revenue_from_operations", "FY2026", "362.648",
             "Revenue from Operations 360.08 3,626.48")  # fmt: skip
    c2 = FieldCandidate(**{k: getattr(c, k) for k in (
        "case_id", "field_id", "period", "value", "unit", "scale", "document_id", "quote",
        "extractor", "status", "run_id")}, page_no=99)  # fmt: skip
    session.add(c2)
    session.commit()
    vals = {(v.field_id, v.period): v for v in build_field_values(session, case.id, "run1", SMALL,
                                                                    validators=VALIDATORS)}  # fmt: skip
    assert vals[("financial.revenue_from_operations", "FY2026")].candidate_id == c.id


# --- real data ---------------------------------------------------------------------------

_DB = ROOT / "storage" / "saakshya.db"


def test_real_tonbo_no_usable_value_differs_from_gold(tmp_path):
    """Rules + the Task 6 LLM recordings (replay only, no network) on a copy of the seeded DB:
    no value marked usable may differ from the gold set, and none may exist where the gold set
    says missing / not applicable."""
    import shutil
    from collections import Counter
    from decimal import Decimal

    from saakshya.db import Base, make_engine, make_session_factory
    from saakshya.extract.llm_extract import _chunks, _group_key, case_periods, extract_with_llm
    from saakshya.extract.rules import RULE_EXTRACTORS
    from saakshya.groundtruth import load_ground_truth, same_text_value
    from saakshya.llm import ReplayMiss
    from saakshya.llm.router import make_provider
    from saakshya.settings import Settings

    if not _DB.is_file():
        pytest.skip("storage/ not seeded")
    copy = tmp_path / "tonbo.db"
    shutil.copyfile(_DB, copy)
    engine = make_engine(f"sqlite:///{copy.as_posix()}")
    Base.metadata.create_all(engine)  # additive: the candidate and value tables
    s = make_session_factory(engine)()
    try:
        case = s.scalar(select(Case).where(Case.slug == "tonbo"))
        if case is None:
            pytest.skip("tonbo not seeded")
        run_id = "test-real"
        cands = []
        for d in s.scalars(select(Document).where(Document.case_id == case.id)):
            for fn in RULE_EXTRACTORS.values():
                cands += fn(s, case.id, d, catalog=CATALOG, run_id=run_id)
        # The Task 6 recording: THE OFFER group + the restated annual fields, chunk by chunk
        # (a chunk whose call failed while recording has no fixture and is skipped).
        provider = make_provider(Settings(_env_file=None, gemini_api_key=None), "replay")
        specs = [
            f for f in CATALOG.for_profile(case.issue_profile)
            if _group_key(f) == "the_offer"
            or (_group_key(f) == "restated_financial_information" and f.periods == "annual_3_plus_stub")
        ]  # fmt: skip
        groups: dict[str, list] = {}
        for f in specs:
            groups.setdefault(_group_key(f), []).append(f)
        periods = case_periods(s, case.id)
        n_llm = 0
        for members in groups.values():
            for chunk in _chunks(members, periods):
                try:
                    got = extract_with_llm(
                        s, case.id, provider, CATALOG, run_id=run_id, fields=chunk
                    )
                except ReplayMiss:
                    continue
                n_llm += sum(c.status == "found" for c in got)
                cands += got
        s.add_all(cands)
        s.commit()
        values = build_field_values(s, case.id, run_id, CATALOG)
        s.commit()
        gold = {
            (e.field_id, e.period): e
            for e in load_ground_truth(ROOT / "data" / "cases" / "tonbo" / "ground_truth.yaml").entries
        }  # fmt: skip
        wrong_usable, against_status = [], []
        for v in values:
            if v.status != "usable":
                continue
            g = gold.get((v.field_id, v.period))
            if g is None:
                continue
            if g.expected_status != "found":
                against_status.append((v.field_id, v.period, v.value))
                continue
            if v.unit.value == "text":
                same = same_text_value(v.value, g.value)
            elif v.unit.value == "date":
                same = v.value == g.value
            else:
                same = Decimal(v.value) == Decimal(g.value)
            if not same:
                wrong_usable.append((v.field_id, v.period, v.value, g.value))
        counts = Counter(v.status for v in values)
        print(f"\nLLM found candidates replayed: {n_llm}; field values: {dict(counts)}")
        assert n_llm >= 50  # the recordings were replayed, not skipped
        assert wrong_usable == []
        assert against_status == []
        assert counts["usable"] >= 90
    finally:
        s.close()
        engine.dispose()
