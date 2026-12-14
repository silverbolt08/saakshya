from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from saakshya.analyse.exceptions import (
    BulkDismissError,
    ExceptionItem,
    build_exceptions,
    dismiss_exceptions,
)
from saakshya.analyse.facts import Fact
from saakshya.analyse.metrics import CrossCheck, MetricResult
from saakshya.analyse.policy import PolicyReport, RuleResult
from saakshya.audit import verify_chain
from saakshya.catalog import load_field_catalog
from saakshya.domain import IssueProfile, Unit
from saakshya.models import (
    AnalysisException,
    AnalysisRun,
    AuditEvent,
    Case,
    ExceptionDismissal,
)

ROOT = Path(__file__).resolve().parents[2]
CATALOG = load_field_catalog(ROOT / "config/field_catalog.yaml", ROOT / "config/rhp_sections.yaml")
CRITICAL = next(s.id for s in CATALOG.fields if s.mandatory == "critical")
NON_CRITICAL = next(
    s.id for s in CATALOG.fields if s.mandatory == "non_critical" and s.periods == "point_in_time"
)
PROFILE = IssueProfile.mainboard


def fact(fid, status, period=None, value="1", stale=False):
    return Fact(fid, period, status, None if status in ("MISSING", "CONFLICT", "INADMISSIBLE") else value,
                Unit.text, stale=stale)  # fmt: skip


def metric(status="OK", reason=None, cc=None, mid="m1"):
    return MetricResult(mid, "FY2026", status, Decimal(1), "1", Unit.INR_crore, "f", "x",
                        reason=reason, cross_check=cc)  # fmt: skip


def rule(status, rid="IP/EQ/4.3.1"):
    return RuleResult(rid, "t", status, None, "50", "<=", reasons=("why",))


def report(results=(), conclusion="CLEAR", interim=None):
    return PolicyReport(tuple(results), conclusion, True, (), interim)


def build(facts=(), metrics=(), rep=None, docs=()):
    return build_exceptions(list(facts), list(metrics), rep or report(), list(docs), CATALOG, PROFILE)


def one(items, **kw):
    hits = [i for i in items if all(getattr(i, k) == v for k, v in kw.items())]
    assert len(hits) == 1, (kw, items)
    return hits[0]


def check(item, category, severity, hard):
    assert (item.category, item.severity, item.hard_block) == (category, severity, hard)


def test_critical_field_missing():
    check(build([fact(CRITICAL, "MISSING")])[0], "missing_field", "high", True)


def test_non_critical_field_missing():
    check(build([fact(NON_CRITICAL, "MISSING")])[0], "missing_field", "low", False)


def test_fact_conflict():
    i = build([fact(NON_CRITICAL, "CONFLICT")])[0]
    check(i, "conflict", "high", True)
    assert (i.entity_type, i.entity_id) == ("field", NON_CRITICAL)


def test_stale_fact():
    check(build([fact(NON_CRITICAL, "OK", stale=True)])[0], "stale_data", "medium", False)


def test_inadmissible_document():
    i = build(docs=[(7, "retrieved after as_of")])[0]
    check(i, "stale_data", "low", False)
    assert (i.entity_type, i.entity_id) == ("document", "7")
    assert "retrieved after as_of" in i.message


def test_fact_inadmissible_critical():
    check(build([fact(CRITICAL, "INADMISSIBLE")])[0], "missing_field", "high", True)


def test_fact_inadmissible_non_critical_is_low_not_blocking():
    check(build([fact(NON_CRITICAL, "INADMISSIBLE")])[0], "missing_field", "low", False)


def test_metric_refused():
    check(build(metrics=[metric("REFUSED", "no growth on a stub")])[0],
          "unsupported_calculation", "medium", False)  # fmt: skip


def test_cross_check_mismatch():
    cc = CrossCheck("financial.roce", "12.1", "14.0", False, mismatch=True)
    i = build(metrics=[metric("REVIEW", "differs from prospectus financial.roce 14.0", cc)])[0]
    check(i, "low_confidence", "medium", False)
    assert (i.entity_type, i.entity_id, i.period) == ("metric", "m1", "FY2026")


def test_cross_check_flag_not_reason_text_decides():
    cc = CrossCheck("financial.roce", "12.1", "14.0", False, mismatch=True)
    assert len(build(metrics=[metric("REVIEW", "something else entirely", cc)])) == 1
    cc2 = CrossCheck("financial.roce", "12.1", "14.0", False)
    assert build(metrics=[metric("REVIEW", "differs from prospectus (text only)", cc2)]) == []


def test_metric_ok_cross_check_matches_no_exception():
    cc = CrossCheck("financial.roce", "14.0", "14.0", True)
    assert build(metrics=[metric("OK", None, cc)]) == []


def test_fact_review():
    check(build([fact(NON_CRITICAL, "REVIEW")])[0], "low_confidence", "medium", False)


def test_rule_fail():
    check(build(rep=report([rule("FAIL")], "BREACH"))[0], "policy_breach", "high", True)


def test_rule_manual_review():
    items = build(rep=report([rule("MANUAL_REVIEW")]))
    check(one(items, entity_type="rule", entity_id="IP/EQ/4.3.1"), "policy_breach", "medium", False)


def test_conclusion_blocked():
    items = build(rep=report([], "BLOCKED"))
    check(one(items, entity_id="conclusion"), "policy_breach", "high", True)


def test_interim_loss_flag():
    items = build(rep=report([], "CLEAR", interim="Q1FY2027: -17.74 crore"))
    i = one(items, entity_id="interim_loss")
    # a disclosure flag for the reviewer, not a breach
    check(i, "low_confidence", "medium", False)
    assert "Q1FY2027" in i.message


def test_clean_inputs_no_exceptions():
    assert build([fact(NON_CRITICAL, "OK")], [metric()], report([rule("PASS")])) == []


# --- dismissal ---------------------------------------------------------------------------------


@pytest.fixture
def exc_ids(session):
    case = Case(slug="c", issuer_name="C", issue_profile=PROFILE,
                lifecycle_stage="post_anchor", as_of=datetime(2026, 10, 14))  # fmt: skip
    session.add(case)
    session.flush()
    session.add(AnalysisRun(id="a1", case_id=case.id, extraction_run_id="r",
                            lifecycle_stage="post_anchor", as_of=datetime(2026, 10, 14)))  # fmt: skip
    session.flush()
    rows = {}
    for name, hard in (("soft", False), ("soft2", False), ("hard", True)):
        e = AnalysisException(analysis_id="a1", category="c", severity="low", hard_block=hard,
                              entity_type="field", entity_id=name, message="m")  # fmt: skip
        session.add(e)
        session.flush()
        rows[name] = e.id
    session.commit()
    return rows


def events(session):
    return session.query(AuditEvent).filter_by(action="exception.dismissed").count()


def test_bulk_dismiss_with_hard_block_dismisses_nothing(session, exc_ids):
    with pytest.raises(BulkDismissError):
        dismiss_exceptions(session, [exc_ids["soft"], exc_ids["hard"]], actor="u", reason="ok")
    assert session.query(ExceptionDismissal).count() == 0
    assert events(session) == 0


def test_single_hard_block_needs_reason(session, exc_ids):
    with pytest.raises(ValueError):
        dismiss_exceptions(session, [exc_ids["hard"]], actor="u", reason="  ")
    assert session.query(ExceptionDismissal).count() == 0
    rows = dismiss_exceptions(session, [exc_ids["hard"]], actor="u", reason="IC accepts")
    session.commit()
    assert len(rows) == 1 and rows[0].reason == "IC accepts"
    assert events(session) == 1
    assert verify_chain(session).ok


def test_bulk_dismiss_soft_only(session, exc_ids):
    rows = dismiss_exceptions(session, [exc_ids["soft"], exc_ids["soft2"]], actor="u", reason="")
    session.commit()
    assert len(rows) == 2
    assert events(session) == 2


def test_cannot_dismiss_twice(session, exc_ids):
    dismiss_exceptions(session, [exc_ids["soft"]], actor="u", reason="x")
    session.commit()
    with pytest.raises(ValueError, match="already dismissed"):
        dismiss_exceptions(session, [exc_ids["soft"]], actor="u", reason="x")
    assert session.query(ExceptionDismissal).count() == 1


def test_unknown_or_empty_ids(session, exc_ids):
    with pytest.raises(ValueError):
        dismiss_exceptions(session, [9999], actor="u", reason="x")
    with pytest.raises(ValueError):
        dismiss_exceptions(session, [], actor="u", reason="x")
    with pytest.raises(ValueError, match="duplicate"):
        dismiss_exceptions(session, [exc_ids["soft"]] * 2, actor="u", reason="x")


def test_item_is_frozen():
    i = ExceptionItem("conflict", "high", True, "field", "x", None, "m")
    with pytest.raises(AttributeError):
        i.category = "y"  # type: ignore[misc]


def test_not_applicable_is_not_an_exception():
    f = Fact(CRITICAL, None, "NOT_APPLICABLE", None, Unit.text,
             reasons=("not applicable to ofs_only",))  # fmt: skip
    assert build(facts=[f]) == []


def test_value_found_for_not_applicable_field_surfaces_as_exception():
    f = Fact(CRITICAL, None, "REVIEW", "5", Unit.text,
             reasons=("value found for a field not applicable to ofs_only",))  # fmt: skip
    it = one(build(facts=[f]), category="low_confidence", entity_id=CRITICAL)
    assert "not applicable to ofs_only" in it.message
