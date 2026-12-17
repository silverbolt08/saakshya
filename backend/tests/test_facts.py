"""The fact layer: admissible-only re-choosing, gate 5 on admissible candidates, basis map."""

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select, text

from saakshya.analyse.admissibility import load_admissibility
from saakshya.analyse.facts import Fact, basis_map, resolve_facts
from saakshya.catalog import FieldCatalog, load_field_catalog
from saakshya.domain import (
    Confidentiality,
    DocType,
    IssueProfile,
    LifecycleStage,
    ParseStatus,
    Unit,
)  # fmt: skip
from saakshya.models import AnalysisRun, Case, Document, FactRow, Page
from tests.test_gates_345 import PL, cand

ROOT = Path(__file__).resolve().parents[2]
CATALOG = load_field_catalog(
    ROOT / "config" / "field_catalog.yaml", ROOT / "config" / "rhp_sections.yaml"
)
RULES = load_admissibility(ROOT / "config" / "admissibility.yaml")
REV = "financial.revenue_from_operations"
FIN = "financial.finance_costs"
SUB = "market.subscription_total"
SMALL = FieldCatalog(fields=[CATALOG.get(f) for f in (REV, FIN, SUB)])
QUOTE = "Revenue from Operations 360.08 3,626.48"


def _doc(session, case, doc_type, name, retrieved_at=None):
    d = Document(case_id=case.id, doc_type=doc_type, file_name=name, source_owner="x",
                 confidentiality=Confidentiality.public, sha256="0" * 64, storage_path="p",
                 parse_status=ParseStatus.parsed, hierarchy_rank=1 if doc_type == DocType.rhp
                 else 5, retrieved_at=retrieved_at)  # fmt: skip
    session.add(d)
    session.flush()
    session.add(Page(document_id=d.id, page_no=1, width_pt=612, height_pt=792, text=PL.text,
                     words_json=PL.words_json))  # fmt: skip
    return d


@pytest.fixture
def db(session):
    case = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
                lifecycle_stage=LifecycleStage.post_anchor,
                as_of=datetime(2026, 10, 14, 12, 30))  # fmt: skip
    session.add(case)
    session.flush()
    rhp = _doc(session, case, DocType.rhp, "rhp.pdf")
    snap = _doc(session, case, DocType.market_snapshot, "snap.pdf", datetime(2026, 10, 14, 23, 2))
    session.commit()
    return session, case, rhp, snap


def _add(session, case, doc, field_id, period, value, quote, *, extractor="rule:restated_summary",
         scale="million", basis=None):  # fmt: skip
    c = cand(field_id, period, value, scale, quote=quote, extractor=extractor,
             document_id=doc.id)  # fmt: skip
    c.case_id, c.run_id, c.basis = case.id, "run1", basis
    session.add(c)
    session.flush()
    return c


def _facts(session, case):
    session.commit()
    out = resolve_facts(session, case.id, "run1", SMALL, admissibility=RULES)
    return {(f.field_id, f.period): f for f in out}


def test_only_inadmissible_candidate_gives_inadmissible_fact(db):
    session, case, _rhp, snap = db
    _add(session, case, snap, REV, "FY2026", "362.648", QUOTE)
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status == "INADMISSIBLE" and f.value is None
    assert any("snap.pdf" in r and "retrieved after as_of" in r for r in f.reasons)
    assert _facts(session, case)[(REV, "FY2025")].status == "MISSING"


def test_inadmissible_candidate_does_not_confirm_gate5(db):
    session, case, rhp, snap = db
    rule = _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    _add(session, case, snap, REV, "FY2026", "362.648", QUOTE, extractor="llm:ollama:q")
    f = _facts(session, case)[(REV, "FY2026")]
    assert (f.status, f.candidate_id, f.gates_passed) == ("OK", rule.id, 5)
    from saakshya.verify.score import score_candidates

    groups = score_candidates(session, case.id, "run1", SMALL, document_ids={rhp.id})
    g5 = next(r for r in groups[(REV, "FY2026")][0].results if r.gate == 5)
    assert (g5.result, g5.detail) == ("n/a", "no other candidate")
    assert len(groups[(REV, "FY2026")]) == 1

    # converse: the snapshot is admissible (bidding stage, retrieved before as_of)
    case.lifecycle_stage = LifecycleStage.bidding
    snap.retrieved_at = datetime(2026, 10, 14, 10, 0)
    session.commit()
    groups = score_candidates(session, case.id, "run1", SMALL, document_ids={rhp.id, snap.id})
    best = next(s for s in groups[(REV, "FY2026")] if s.candidate.id == rule.id)
    g5 = next(r for r in best.results if r.gate == 5)
    assert g5.result == "pass" and f"document {snap.id}" in g5.detail


def test_review_value_passes_through(db):
    session, case, rhp, _snap = db
    # a lone LLM read: gates 1-4 pass, no independent agreement -> review? build it explicitly
    _add(session, case, rhp, FIN, "FY2026", "3.636", "Finance Costs 36.36",
         extractor="llm:ollama:q")  # fmt: skip
    f = _facts(session, case)[(FIN, "FY2026")]
    assert f.status == "REVIEW" and f.value == "3.636"
    assert f.suggested_candidate_id == f.candidate_id and f.gates_passed <= 4


def _fact(period, basis, source="column", value="1"):
    return Fact(REV, period, "OK", value, Unit.INR_crore, basis=basis,
                basis_source=source if basis else None)  # fmt: skip


def test_basis_map_fills_null_basis(db):
    from saakshya.analyse.facts import apply_basis_map

    facts = [_fact("FY2024", "standalone"), _fact("FY2026", "consolidated"),
             _fact("FY2026", None), _fact("FY2025", None)]  # fmt: skip
    assert basis_map(facts) == {"FY2024": "standalone", "FY2026": "consolidated"}
    out = apply_basis_map(facts)
    assert (out[2].basis, out[2].basis_source) == ("consolidated", "case_map")
    assert out[3].basis is None
    assert basis_map(out) == basis_map(facts)  # case_map fills never feed the map


def test_basis_map_period_conflict_not_filled():
    from saakshya.analyse.facts import apply_basis_map

    facts = [_fact("FY2026", "standalone"), _fact("FY2026", "consolidated"), _fact("FY2026", None)]
    assert basis_map(facts) == {}
    out = apply_basis_map(facts)
    assert out[2].basis is None
    assert "consolidated" in out[2].reasons[0] and "standalone" in out[2].reasons[0]


def test_basis_filled_in_resolve(db):
    session, case, rhp, _snap = db
    _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE, basis="consolidated")
    _add(session, case, rhp, FIN, "FY2026", "3.636", "Finance Costs 36.36")
    facts = _facts(session, case)
    assert facts[(REV, "FY2026")].basis_source == "column"
    fin = facts[(FIN, "FY2026")]
    assert (fin.basis, fin.basis_source) == ("consolidated", "case_map")


def test_changeable_fact_flags_stale(db):
    session, case, _rhp, snap = db
    case.lifecycle_stage = LifecycleStage.bidding
    snap.retrieved_at = datetime(2026, 10, 13, 6, 30)  # 30 h before as_of
    page = session.scalars(select(Page).where(Page.document_id == snap.id)).one()
    page.text, page.words_json = "Total subscription 25.4 times", "[]"
    _add(session, case, snap, SUB, None, "25.4", "Total subscription 25.4 times", scale="none")
    f = _facts(session, case)[(SUB, None)]
    assert f.status != "MISSING", f.reasons
    assert f.stale is True and any(r.startswith("stale") for r in f.reasons)
    assert f.status in {"OK", "REVIEW"}


def test_fact_rows_are_append_only(session):
    case = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
                lifecycle_stage=LifecycleStage.post_anchor,
                as_of=datetime(2026, 10, 14, 12, 30))  # fmt: skip
    session.add(case)
    session.flush()
    session.add(AnalysisRun(id="20261014T123000Z-analysis", case_id=case.id,
                            extraction_run_id="run1", lifecycle_stage=case.lifecycle_stage,
                            as_of=case.as_of, provisional=False))  # fmt: skip
    session.flush()
    session.add(FactRow(analysis_id="20261014T123000Z-analysis", field_id=REV, period="FY2026",
                        status="OK", value="1"))  # fmt: skip
    session.commit()
    assert session.scalars(select(FactRow)).one().value == "1"
    for stmt in ("UPDATE fact_rows SET value = '2'", "DELETE FROM fact_rows",
                 "UPDATE analysis_runs SET conclusion = 'x'", "DELETE FROM analysis_runs"):  # fmt: skip
        with pytest.raises(Exception, match="append-only"):
            session.execute(text(stmt))
        session.rollback()


def _rival_doc(session, case):
    """An exchange filing whose page reads FY2026 revenue as 3,700.00 (not 3,626.48)."""
    d = _doc(session, case, DocType.exchange_filing, "filing.pdf")
    pg = session.scalars(select(Page).where(Page.document_id == d.id)).one()
    pg.text = PL.text.replace("3,626.48", "3,700.00")
    pg.words_json = PL.words_json.replace("3,626.48", "3,700.00")
    return d


def test_material_gate5_disagreement_is_conflict_without_value(db):
    session, case, rhp, _snap = db
    rule = _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    rival = _rival_doc(session, case)
    _add(session, case, rival, REV, "FY2026", "370.0", "Revenue from Operations 360.08 3,700.00",
         extractor="llm:ollama:q")  # fmt: skip
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status == "CONFLICT" and f.value is None and f.candidate_id is None
    assert len(f.alternatives) == 2 and f.suggested_candidate_id == rule.id


def _basis_fact(session, case, rhp, *tags):
    for i, tag in enumerate(tags):
        _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE, basis=tag,
             extractor="rule:restated_summary" if i == 0 else f"llm:ollama:q{i}")  # fmt: skip
    return _facts(session, case)[(REV, "FY2026")]


def test_basis_chosen_tag_wins(db):
    session, case, rhp, _snap = db
    f = _basis_fact(session, case, rhp, "consolidated")
    assert (f.basis, f.basis_source) == ("consolidated", "column")
    assert "mixed basis among candidates" not in f.reasons


def test_basis_standalone_tag_elsewhere_in_group_applies(db):
    session, case, rhp, _snap = db
    f = _basis_fact(session, case, rhp, None, "standalone")
    assert (f.basis, f.basis_source) == ("standalone", "column")


def test_basis_no_tags_is_none(db):
    session, case, rhp, _snap = db
    f = _basis_fact(session, case, rhp, None)
    assert (f.basis, f.basis_source) == (None, None)


def test_basis_chosen_consolidated_beats_standalone_but_is_flagged(db):
    session, case, rhp, _snap = db
    f = _basis_fact(session, case, rhp, "consolidated", "standalone")
    assert (f.basis, f.basis_source) == ("consolidated", "column")
    assert "mixed basis among candidates" in f.reasons


def test_standalone_chosen_beside_consolidated_is_review(db):
    session, case, rhp, _snap = db
    sa = _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE, basis="standalone")
    co = _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE, basis="consolidated",
              extractor="llm:ollama:q")  # fmt: skip
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.candidate_id == sa.id and f.value == "362.648"
    assert f.status == "REVIEW" and f.suggested_candidate_id == sa.id
    assert "mixed basis: standalone chosen beside consolidated" in f.reasons
    assert [a.candidate_id for a in f.alternatives] == [co.id]


def test_standalone_beside_untagged_stays_ok(db):
    session, case, rhp, _snap = db
    _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE, basis="standalone")
    _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE, extractor="llm:ollama:q")
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status == "OK" and f.basis == "standalone"


def test_standalone_only_stays_ok(db):
    session, case, rhp, _snap = db
    _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE, basis="standalone")
    _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE, basis="standalone",
         extractor="llm:ollama:q")  # fmt: skip
    f = _facts(session, case)[(REV, "FY2026")]
    assert f.status == "OK" and f.basis == "standalone" and not f.alternatives


CAPEX = "objects.capex_amount"


def test_ofs_fields_not_applicable(db):
    session, case, _rhp, _snap = db
    session.commit()
    cat = FieldCatalog(fields=[CATALOG.get(CAPEX)])
    ofs = resolve_facts(session, case.id, "run1", cat, admissibility=RULES,
                        offer_structure="ofs_only")  # fmt: skip
    assert [(f.status, f.value, f.reasons) for f in ofs] == [
        ("NOT_APPLICABLE", None, ("not applicable to ofs_only",))
    ]
    both = resolve_facts(session, case.id, "run1", cat, admissibility=RULES,
                         offer_structure="fresh_and_ofs")  # fmt: skip
    assert [f.status for f in both] == ["MISSING"]
    none = resolve_facts(session, case.id, "run1", cat, admissibility=RULES)
    assert [f.status for f in none] == ["MISSING"]


def test_value_found_for_not_applicable_field_is_review(db):
    session, case, rhp, _snap = db
    fresh = "issue.fresh_issue_size"
    cat = FieldCatalog(fields=[CATALOG.get(fresh)])
    _add(session, case, rhp, fresh, None, "362.648", QUOTE)
    session.commit()
    f = resolve_facts(session, case.id, "run1", cat, admissibility=RULES,
                      offer_structure="ofs_only")[0]  # fmt: skip
    assert f.status == "REVIEW" and f.value == "362.648"
    assert f.reasons[0] == "value found for a field not applicable to ofs_only"
    # with the right structure the same candidate is judged normally
    g = resolve_facts(session, case.id, "run1", cat, admissibility=RULES,
                      offer_structure="fresh_and_ofs")[0]  # fmt: skip
    assert g.status != "NOT_APPLICABLE" and g.reasons[:1] != f.reasons[:1]
