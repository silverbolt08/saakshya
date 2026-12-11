"""Materiality and the conflict engine: disagreement beyond rounding leaves no value."""

from pathlib import Path

import pytest
from sqlalchemy import select

from saakshya.analyse.materiality import (
    DEFAULT_MATERIALITY,
    Materiality,
    load_materiality,
    values_agree,
)
from saakshya.domain import DocType, Unit
from saakshya.models import Page
from tests.test_facts import FIN, QUOTE, REV, _add, _doc, _facts, db  # noqa: F401
from tests.test_gates_345 import PL, cand

ROOT = Path(__file__).resolve().parents[2]
M = DEFAULT_MATERIALITY


@pytest.mark.parametrize(("a", "b", "unit", "agree"), [
    ("852.18", "852.2", Unit.INR_crore, True),
    ("852.18", "852.09", Unit.INR_crore, False),
    ("57282100", "57282101", Unit.shares, False),
    ("57282100", "57282100", Unit.shares, True),
    ("Tower-II, 1st C Main", "Tower-II 1st C  Main", Unit.text, True),
    ("Tower-II", "Tower-III", Unit.text, False),
    ("2026-10-14", "2026-10-15", Unit.date, False),
])  # fmt: skip
def test_rounding_agreement(a, b, unit, agree):
    assert values_agree(a, b, unit, "x.y", M) is agree


def test_field_override_abs_and_rel():
    ab = Materiality(M.defaults, {"x.y": {"abs": "0.10"}})
    assert values_agree("852.18", "852.09", Unit.INR_crore, "x.y", ab)
    assert not values_agree("852.18", "852.09", Unit.INR_crore, "x.z", ab)
    rel = Materiality(M.defaults, {"x.y": {"rel_pct": "1"}})
    assert values_agree("100", "100.9", Unit.INR_crore, "x.y", rel)
    assert not values_agree("100", "101.1", Unit.INR_crore, "x.y", rel)


def test_config_loads():
    m = load_materiality(ROOT / "config" / "materiality.yaml")
    assert m.defaults["shares"] == "exact" and m.fields == {}


def _rival(
    session, case, rhp_text_old, new, doc_type=DocType.exchange_filing, rank=2, name="f.pdf"
):
    d = _doc(session, case, doc_type, name)
    d.hierarchy_rank = rank
    pg = session.scalars(select(Page).where(Page.document_id == d.id)).one()
    pg.text = PL.text.replace(rhp_text_old, new)
    pg.words_json = PL.words_json.replace(rhp_text_old, new)
    return d


def test_conflict_has_no_value(db):  # noqa: F811
    session, case, rhp, _ = db
    a = _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    d = _rival(session, case, "3,626.48", "3,625.57")
    b = _add(session, case, d, REV, "FY2026", "362.557", "Revenue from Operations 360.08 3,625.57")
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status == "CONFLICT" and f.value is None
    assert f.candidate_id is f.document_id is f.page_no is f.quote is None
    assert [(x.candidate_id, x.rank) for x in f.alternatives] == [(a.id, 1), (b.id, 2)]
    assert f.suggested_candidate_id == a.id


def test_suggestion_unranked_last_then_page_then_id(db):  # noqa: F811
    session, case, rhp, _ = db
    rhp.hierarchy_rank = None
    d = _rival(session, case, "3,626.48", "3,625.57")
    d.hierarchy_rank = 3
    _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    b = _add(session, case, d, REV, "FY2026", "362.557", "Revenue from Operations 360.08 3,625.57")
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status == "CONFLICT" and f.suggested_candidate_id == b.id


def test_same_document_two_pages_disagree_is_conflict(db):  # noqa: F811
    session, case, rhp, _ = db
    p2 = Page(document_id=rhp.id, page_no=12, width_pt=612, height_pt=792,
              text=PL.text.replace("3,626.48", "3,625.57"),
              words_json=PL.words_json.replace("3,626.48", "3,625.57"))  # fmt: skip
    session.add(p2)
    a = _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    b = cand(REV, "FY2026", "362.557", "million", quote="Revenue from Operations 360.08 3,625.57",
             extractor="llm:ollama:q", document_id=rhp.id, page_no=12)  # fmt: skip
    b.case_id, b.run_id = case.id, "run1"
    session.add(b)
    session.flush()
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status == "CONFLICT"
    assert {(x.candidate_id, x.page_no) for x in f.alternatives} == {(a.id, 1), (b.id, 12)}


def test_agreeing_sources_are_not_conflict(db):  # noqa: F811
    session, case, rhp, _ = db
    a = _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    d = _rival(session, case, "3,626.48", "3,626.5")
    _add(session, case, d, REV, "FY2026", "362.65", "Revenue from Operations 360.08 3,626.5")
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status != "CONFLICT" and f.value == "362.648" and f.candidate_id == a.id


def test_candidate_failing_gate3_is_not_a_conflict_source(db):  # noqa: F811
    session, case, rhp, _ = db
    a = _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    # right number for the page but the wrong row (Total Income): gate 3 fails
    _add(session, case, rhp, REV, "FY2026", "369.939", "Total Income 373.24 3,699.39",
         extractor="llm:ollama:q")  # fmt: skip
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status != "CONFLICT" and f.candidate_id == a.id


def test_inadmissible_document_is_not_a_conflict_source(db):  # noqa: F811
    session, case, rhp, snap = db
    _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    pg = session.scalars(select(Page).where(Page.document_id == snap.id)).one()
    pg.text = PL.text.replace("3,626.48", "3,625.57")
    pg.words_json = PL.words_json.replace("3,626.48", "3,625.57")
    _add(session, case, snap, REV, "FY2026", "362.557", "Revenue from Operations 360.08 3,625.57")
    assert _facts(session, case)[(REV, "FY2026")].status != "CONFLICT"


def test_rounding_difference_keeps_phase2_classification(db):  # noqa: F811
    session, case, rhp, _ = db
    a = _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    d = _rival(session, case, "3,626.48", "3,626.5")
    _add(session, case, d, REV, "FY2026", "362.65", "Revenue from Operations 360.08 3,626.5",
         extractor="llm:ollama:q")  # fmt: skip
    f = _facts(session, case)[(REV, "FY2026")]
    # the values agree under rounding, so no conflict; gate 5 still wants exact agreement
    assert f.status == "REVIEW" and f.value == "362.648" and f.candidate_id == a.id
    assert any(r.startswith("gate 5") for r in f.reasons)


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 0, 2), (1, 2, 0)])
def test_conflict_is_pairwise_and_order_independent(order):
    vals = ["852.1", "852.15", "852.2"]  # 852.1~852.15 and 852.15~852.2 agree; 852.1/852.2 differ
    assert values_agree("852.1", "852.15", Unit.INR_crore, "x.y", M)
    assert values_agree("852.15", "852.2", Unit.INR_crore, "x.y", M)
    assert not values_agree("852.1", "852.2", Unit.INR_crore, "x.y", M)
    from saakshya.analyse.facts import _any_pair_disagrees

    assert _any_pair_disagrees([vals[i] for i in order], Unit.INR_crore, "x.y", M)


def test_pairwise_conflict_in_resolve(db):  # noqa: F811
    session, case, rhp, _ = db
    _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    for i, (v, t) in enumerate([("362.65", "3,626.5"), ("362.7", "3,627")]):
        d = _rival(session, case, "3,626.48", t, name=f"f{i}.pdf", rank=2 + i)
        _add(session, case, d, REV, "FY2026", v, f"Revenue from Operations 360.08 {t}")
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status == "CONFLICT" and len(f.alternatives) == 3


@pytest.mark.parametrize(("a", "b", "agree"), [
    ("1.2E+2", "125", False),
    ("1.2E+2", "120", True),
    ("852", "852.18", False),
    ("852", "852.004", False),
    ("852.004", "852", False),
    ("852", "852", True),
    ("-852.18", "-852.2", True),
    ("-852.18", "-852.09", False),
])  # fmt: skip
def test_precision_normalised_and_integers_fail_closed(a, b, agree):
    assert values_agree(a, b, Unit.INR_crore, "x.y", M) is agree


def test_rel_pct_uses_larger_magnitude():
    rel = Materiality(M.defaults, {"x.y": {"rel_pct": "1"}})
    assert values_agree("100", "100.99", Unit.INR_crore, "x.y", rel)  # 0.99 <= 1% of 100.99
    assert not values_agree("100", "101.02", Unit.INR_crore, "x.y", rel)
