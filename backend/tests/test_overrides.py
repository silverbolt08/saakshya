"""Reviewer overrides, comments and carried dismissals: append-only rows applied at analysis time."""

import json
from datetime import datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DatabaseError, IntegrityError

from saakshya.analyse.exceptions import dismiss_exceptions
from saakshya.audit import append_event, verify_chain
from saakshya.domain import Unit
from saakshya.models import (
    AnalysisException,
    AuditEvent,
    Comment,
    Document,
    ExceptionDismissal,
    FactRow,
    FieldCandidate,
    FieldOverride,
    MetricRow,
    Page,
)
from saakshya.pipeline.analyse_job import load_analysis, run_analysis
from saakshya.review import add_comment, carry_dismissals, create_override, effective_dismisser
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)
from tests.test_conflicts import _rival
from tests.test_facts import PL, REV, _add
from tests.test_gates_345 import cand

ISSUE = "issue.total_issue_size_at_upper"
ISSUE_QUOTE = "Total issue size at upper band 852.18 crore"
REVIEWER = "vikram.reviewer"


@pytest.fixture
def db(analysed_db):  # noqa: F811
    session, cfg, case = analysed_db
    rhp = next(d for d in case.documents if d.file_name == "rhp.pdf")
    session.add(Page(document_id=rhp.id, page_no=2, width_pt=612, height_pt=792,
                     text=f"THE OFFER\n{ISSUE_QUOTE} (assuming full subscription)"))  # fmt: skip
    session.commit()
    return session, cfg, case, rhp


def _count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def _row(session, analysis_id, field_id, period) -> FactRow:
    q = select(FactRow).where(FactRow.analysis_id == analysis_id, FactRow.field_id == field_id)
    q = q.where(FactRow.period.is_(None) if period is None else FactRow.period == period)
    return session.scalars(q).one()


def _override(session, cfg, **kw):
    kw.setdefault("actor", REVIEWER)
    kw.setdefault("reason", "checked against the RHP")
    o = create_override(session, "tonbo", settings=cfg, **kw)
    session.commit()
    return o


def _correct_rev(session, cfg, rhp, **kw):
    return _override(session, cfg, field_id=REV, period="FY2026", action="correct",
                     value="369.939", scale="million", document_id=rhp.id, page_no=1,
                     quote="Total Income 373.24 3,699.39", **kw)  # fmt: skip


def _finished_after(session, analysis_id) -> dict:
    ev = session.scalars(select(AuditEvent).where(AuditEvent.action == "analysis.finished",
                                                  AuditEvent.entity_id == analysis_id)).one()  # fmt: skip
    return json.loads(ev.after_json)


def test_correct_never_mutates_fact_rows(db):
    session, cfg, _case, rhp = db
    run1 = run_analysis(session, "tonbo", settings=cfg)
    old = _row(session, run1.id, REV, "FY2026")
    before = (old.id, old.status, old.value, old.quote, old.override_id, old.review_state)
    assert old.review_state == "extracted" and old.override_id is None
    o = _correct_rev(session, cfg, rhp)
    assert (o.action, o.value, o.unit, o.replaced_value, o.based_on_analysis_id) == (
        "correct", "369.939", Unit.INR_crore, old.value, run1.id)
    run2 = run_analysis(session, "tonbo", settings=cfg)
    session.expire_all()
    old = _row(session, run1.id, REV, "FY2026")
    assert (old.id, old.status, old.value, old.quote, old.override_id, old.review_state) == before
    new = _row(session, run2.id, REV, "FY2026")
    assert (new.status, new.value, new.review_state, new.override_id) == (
        "OK", "369.939", "corrected", o.id)
    assert (new.document_id, new.page_no, new.quote) == (rhp.id, 1, "Total Income 373.24 3,699.39")
    fact = next(f for f in load_analysis(session, run2.id).facts if f.field_id == REV
                and f.period == "FY2026")  # fmt: skip
    assert fact.quote == "Total Income 373.24 3,699.39" and fact.review_state == "corrected"
    assert any(r == f"correct by {REVIEWER}: checked against the RHP" for r in fact.reasons)
    assert _finished_after(session, run2.id)["overrides_applied"] == [o.id]
    assert _finished_after(session, run1.id)["overrides_applied"] == []
    for stmt in ("UPDATE field_overrides SET reason = 'x'", "DELETE FROM field_overrides"):
        with pytest.raises(DatabaseError, match="append-only"):
            session.execute(text(stmt))
        session.rollback()
    ev = session.scalars(select(AuditEvent).where(AuditEvent.action == "field.override")).one()
    assert ev.actor == REVIEWER and ev.reason == "checked against the RHP"
    assert '"citation"' in ev.after_json and '"status"' in ev.before_json
    assert verify_chain(session).ok


def test_correct_requires_quote_on_page(db):
    session, cfg, _case, rhp = db
    run_analysis(session, "tonbo", settings=cfg)
    events = _count(session, AuditEvent)
    with pytest.raises(ValueError, match="not on page"):
        create_override(session, "tonbo", field_id=REV, period="FY2026", action="correct",
                        actor=REVIEWER, reason="r", value="99.999", scale="million",
                        document_id=rhp.id, page_no=1,
                        quote="Revenue from Operations 999.99", settings=cfg)  # fmt: skip
    session.commit()
    assert _count(session, FieldOverride) == 0 and _count(session, AuditEvent) == events


def test_correct_requires_value_in_quote(db):
    session, cfg, _case, rhp = db
    run_analysis(session, "tonbo", settings=cfg)
    with pytest.raises(ValueError, match="not in the quote"):
        create_override(session, "tonbo", field_id=ISSUE, period=None, action="correct",
                        actor=REVIEWER, reason="r", value="852.19", scale="crore", document_id=rhp.id,
                        page_no=2, quote=ISSUE_QUOTE, settings=cfg)  # fmt: skip
    assert _count(session, FieldOverride) == 0
    o = _override(session, cfg, field_id=ISSUE, period=None, action="correct", value="852.18",
                  scale="crore", document_id=rhp.id, page_no=2, quote=ISSUE_QUOTE)  # fmt: skip
    assert o.period is None and o.replaced_status == "MISSING"


def test_correct_refuses_other_case_document_and_missing_page(db):
    from saakshya.domain import IssueProfile, LifecycleStage
    from saakshya.models import Case
    from tests.test_facts import _doc

    session, cfg, case, rhp = db
    run_analysis(session, "tonbo", settings=cfg)
    other = Case(slug="other", issuer_name="O", issue_profile=IssueProfile.mainboard,
                 lifecycle_stage=LifecycleStage.post_anchor, as_of=case.as_of)  # fmt: skip
    session.add(other)
    session.flush()
    foreign = _doc(session, other, rhp.doc_type, "other.pdf")
    session.commit()
    common = {"field_id": REV, "period": "FY2026", "action": "correct", "actor": REVIEWER, "reason": "r",
                  "value": "362.648", "scale": "million", "quote": "Revenue from Operations 360.08 3,626.48"}  # fmt: skip
    with pytest.raises(ValueError, match="not a document of case"):
        create_override(session, "tonbo", document_id=foreign.id, page_no=1, settings=cfg, **common)
    with pytest.raises(ValueError, match="no page 9"):
        create_override(session, "tonbo", document_id=rhp.id, page_no=9, settings=cfg, **common)
    with pytest.raises(ValueError, match="needs"):
        create_override(session, "tonbo", document_id=rhp.id, page_no=None, settings=cfg, **common)
    with pytest.raises(ValueError, match="decimal"):
        create_override(session, "tonbo", **{**common, "value": "1e3"}, document_id=rhp.id,
                        page_no=1, settings=cfg)  # fmt: skip
    assert _count(session, FieldOverride) == 0


def test_unknown_case_field_or_period_is_lookup_error(db):
    session, cfg, _case, _rhp = db
    run_analysis(session, "tonbo", settings=cfg)
    for slug, fid, period in (("nope", REV, "FY2026"), ("tonbo", "financial.nope", "FY2026"),
                              ("tonbo", REV, "FY1999")):  # fmt: skip
        with pytest.raises(LookupError):
            create_override(session, slug, field_id=fid, period=period, action="reject",
                            actor=REVIEWER, reason="r", settings=cfg)  # fmt: skip
    assert _count(session, FieldOverride) == 0


def test_blank_reason_refused(db):
    session, cfg, case, _rhp = db
    run = run_analysis(session, "tonbo", settings=cfg)
    with pytest.raises(ValueError, match="reason"):
        create_override(session, "tonbo", field_id=REV, period="FY2026", action="reject",
                        actor=REVIEWER, reason="   ", settings=cfg)  # fmt: skip
    session.add(FieldOverride(case_id=case.id, field_id=REV, period="FY2026", action="reject",
                              reason="   ", actor=REVIEWER, based_on_analysis_id=run.id))  # fmt: skip
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    assert _count(session, FieldOverride) == 0


def _conflict(session, case, rhp):
    a = session.scalars(select(FieldCandidate).where(FieldCandidate.field_id == REV)).one()
    d = _rival(session, case, "3,626.48", "3,625.57")
    b = _add(session, case, d, REV, "FY2026", "362.557", "Revenue from Operations 360.08 3,625.57")
    session.commit()
    return a, b, d


def _blocked_by_revenue(session, analysis_id) -> set:
    rows = session.scalars(select(MetricRow).where(MetricRow.analysis_id == analysis_id))
    return {(m.metric_id, m.period) for m in rows
            if m.status == "BLOCKED" and "conflict in" in (m.reason or "")}  # fmt: skip


def test_resolve_picks_alternative(db):
    # Tonbo-like CONFLICT (RHP vs exchange filing beyond materiality) on a field metrics use
    session, cfg, case, rhp = db
    _a, b, filing = _conflict(session, case, rhp)
    run1 = run_analysis(session, "tonbo", settings=cfg)
    assert _row(session, run1.id, REV, "FY2026").status == "CONFLICT"
    blocked = _blocked_by_revenue(session, run1.id)
    assert blocked
    o = _override(session, cfg, field_id=REV, period="FY2026", action="resolve",
                  candidate_id=b.id, reason="exchange filing is the later document")  # fmt: skip
    assert (o.chosen_candidate_id, o.value, o.document_id, o.replaced_status) == (
        b.id, "362.557", filing.id, "CONFLICT")
    run2 = run_analysis(session, "tonbo", settings=cfg)
    new = _row(session, run2.id, REV, "FY2026")
    assert (new.status, new.value, new.document_id, new.page_no, new.review_state) == (
        "OK", "362.557", filing.id, 1, "conflict_resolved")
    assert new.candidate_id == b.id and new.quote == b.quote and new.override_id == o.id
    after = {(m.metric_id, m.period): m.status
             for m in session.scalars(select(MetricRow).where(MetricRow.analysis_id == run2.id))}  # fmt: skip
    assert all(after[k] != "BLOCKED" for k in blocked), after
    conflicts = session.scalars(select(AnalysisException).where(
        AnalysisException.analysis_id == run2.id, AnalysisException.category == "conflict")).all()  # fmt: skip
    assert not conflicts


def test_resolve_with_own_value_and_citation(db):
    session, cfg, case, rhp = db
    _conflict(session, case, rhp)
    run_analysis(session, "tonbo", settings=cfg)
    o = _override(session, cfg, field_id=REV, period="FY2026", action="resolve",
                  value="362.648", scale="million", document_id=rhp.id, page_no=1,
                  quote="Revenue from Operations 360.08 3,626.48")  # fmt: skip
    run2 = run_analysis(session, "tonbo", settings=cfg)
    new = _row(session, run2.id, REV, "FY2026")
    assert (new.status, new.value, new.review_state, new.override_id) == (
        "OK", "362.648", "conflict_resolved", o.id)


def test_resolve_requires_conflict(db):
    session, cfg, _case, _rhp = db
    run = run_analysis(session, "tonbo", settings=cfg)
    assert _row(session, run.id, REV, "FY2026").status in ("OK", "REVIEW")
    cid = session.scalars(select(FieldCandidate.id)).first()
    with pytest.raises(ValueError, match="CONFLICT"):
        create_override(session, "tonbo", field_id=REV, period="FY2026", action="resolve",
                        actor=REVIEWER, reason="r", candidate_id=cid, settings=cfg)  # fmt: skip
    assert _count(session, FieldOverride) == 0


def test_resolve_rejects_foreign_candidate(db):
    session, cfg, case, rhp = db
    _conflict(session, case, rhp)
    other = _add(session, case, rhp, "financial.finance_costs", "FY2026", "10.616",
                 "Finance Costs 36.36 106.16")  # fmt: skip
    session.commit()
    run_analysis(session, "tonbo", settings=cfg)
    with pytest.raises(ValueError, match="not an alternative"):
        create_override(session, "tonbo", field_id=REV, period="FY2026", action="resolve",
                        actor=REVIEWER, reason="r", candidate_id=other.id, settings=cfg)  # fmt: skip
    assert _count(session, FieldOverride) == 0


def test_verify_marks_verified_and_goes_stale_when_value_changes(db):
    session, cfg, case, rhp = db
    run1 = run_analysis(session, "tonbo", settings=cfg)
    o = _override(session, cfg, field_id=REV, period="FY2026", action="verify")
    assert o.replaced_value == _row(session, run1.id, REV, "FY2026").value
    run2 = run_analysis(session, "tonbo", settings=cfg)
    new = _row(session, run2.id, REV, "FY2026")
    assert (new.status, new.review_state, new.override_id) == ("OK", "verified", o.id)
    # a later extraction reads a different value: the verification no longer applies
    session.add(Page(document_id=rhp.id, page_no=3, width_pt=612, height_pt=792,
                     text=PL.text.replace("3,626.48", "3,700.00"),
                     words_json=PL.words_json.replace("3,626.48", "3,700.00")))  # fmt: skip
    c = cand(REV, "FY2026", "370.0", "million", quote="Revenue from Operations 360.08 3,700.00",
             document_id=rhp.id, page_no=3)  # fmt: skip
    c.case_id, c.run_id = case.id, "run2"
    session.add(c)
    append_event(session, case_id=case.id, actor="system", action="extraction.run_finished",
                 entity_type="extraction_run", entity_id="run2", after={})  # fmt: skip
    session.commit()
    run3 = run_analysis(session, "tonbo", settings=cfg)
    stale = _row(session, run3.id, REV, "FY2026")
    assert stale.value == "370.0" and stale.status == "REVIEW"
    assert stale.override_id is None and stale.review_state == "extracted"
    assert any(f"override {o.id}" in r and "not applied" in r for r in json.loads(stale.reasons_json))
    assert _finished_after(session, run3.id)["overrides_applied"] == []


def test_verify_requires_ok_or_review(db):
    session, cfg, _case, _rhp = db
    run_analysis(session, "tonbo", settings=cfg)
    with pytest.raises(ValueError, match="OK or REVIEW"):
        create_override(session, "tonbo", field_id=ISSUE, period=None, action="verify",
                        actor=REVIEWER, reason="r", settings=cfg)  # fmt: skip


def test_reject_makes_missing_and_raises_exception(db):
    session, cfg, _case, _rhp = db
    run_analysis(session, "tonbo", settings=cfg)
    o = _override(session, cfg, field_id=REV, period="FY2026", action="reject",
                  reason="wrong statement")  # fmt: skip
    run2 = run_analysis(session, "tonbo", settings=cfg)
    new = _row(session, run2.id, REV, "FY2026")
    assert (new.status, new.value, new.quote, new.review_state, new.override_id) == (
        "MISSING", None, None, "rejected", o.id)
    exc = session.scalars(select(AnalysisException).where(
        AnalysisException.analysis_id == run2.id, AnalysisException.entity_id == REV,
        AnalysisException.period == "FY2026")).one()  # fmt: skip
    assert exc.category == "missing_field" and exc.hard_block
    assert f"reject by {REVIEWER}: wrong statement" in exc.message


def test_latest_override_wins(db):
    session, cfg, _case, rhp = db
    run_analysis(session, "tonbo", settings=cfg)
    _correct_rev(session, cfg, rhp)
    second = _override(session, cfg, field_id=REV, period="FY2026", action="correct",
                       value="7.291", scale="million", document_id=rhp.id, page_no=1,
                       quote="Other Income 13.16 72.91")  # fmt: skip
    run2 = run_analysis(session, "tonbo", settings=cfg)
    new = _row(session, run2.id, REV, "FY2026")
    assert (new.value, new.override_id) == ("7.291", second.id)
    third = _override(session, cfg, field_id=REV, period="FY2026", action="reject")
    run3 = run_analysis(session, "tonbo", settings=cfg)
    assert _row(session, run3.id, REV, "FY2026").override_id == third.id


def _soft_doc_exception(session, analysis_id) -> AnalysisException:
    return session.scalars(select(AnalysisException).where(
        AnalysisException.analysis_id == analysis_id, AnalysisException.entity_type == "document",
        AnalysisException.hard_block.is_(False))).one()  # fmt: skip


def _dismissal(session, exception_id):
    return session.scalars(
        select(ExceptionDismissal).where(ExceptionDismissal.exception_id == exception_id)
    ).first()


def test_carry_dismissals(db):
    session, cfg, _case, _rhp = db
    run1 = run_analysis(session, "tonbo", settings=cfg)
    e1 = _soft_doc_exception(session, run1.id)
    [d1] = dismiss_exceptions(session, [e1.id], actor=REVIEWER, reason="snapshot not needed")
    session.commit()
    run2 = run_analysis(session, "tonbo", settings=cfg)
    e2 = _soft_doc_exception(session, run2.id)
    d2 = _dismissal(session, e2.id)
    assert d2.actor == "system" and d2.carried_from == d1.id
    assert d2.reason == f"carried from exception {e1.id}: snapshot not needed"
    assert effective_dismisser(session, d2) == REVIEWER
    run3 = run_analysis(session, "tonbo", settings=cfg)
    e3 = _soft_doc_exception(session, run3.id)
    d3 = _dismissal(session, e3.id)
    assert d3.carried_from == d1.id and d3.reason == f"carried from exception {e2.id}: snapshot not needed"
    assert effective_dismisser(session, d3) == REVIEWER
    carried = session.scalars(select(AuditEvent).where(AuditEvent.action == "exception.dismissed",
                                                       AuditEvent.actor == "system")).all()  # fmt: skip
    assert len(carried) == 2
    assert carry_dismissals(session, run3.id) == 0  # already dismissed: nothing more to carry
    # a different message (the snapshot's retrieval time changed): not carried
    snap = session.scalars(select(Document).where(Document.file_name == "snap.pdf")).one()
    snap.retrieved_at = datetime(2026, 10, 15, 9, 0)
    session.commit()
    run4 = run_analysis(session, "tonbo", settings=cfg)
    e4 = _soft_doc_exception(session, run4.id)
    assert e4.message != e3.message and _dismissal(session, e4.id) is None
    assert verify_chain(session).ok


def test_comment_append_only_and_audited(db):
    session, _cfg, case, _rhp = db
    c = add_comment(session, "tonbo", entity_type="field", entity_id=REV, period="FY2026",
                    body="  Check the restated table  ", actor="asha.analyst")  # fmt: skip
    session.commit()
    assert (c.body, c.actor, c.case_id) == ("Check the restated table", "asha.analyst", case.id)
    ev = session.scalars(select(AuditEvent).where(AuditEvent.action == "comment.added")).one()
    assert ev.actor == "asha.analyst" and ev.entity_id == str(c.id)
    for stmt in ("UPDATE comments SET body = 'x'", "DELETE FROM comments"):
        with pytest.raises(DatabaseError, match="append-only"):
            session.execute(text(stmt))
        session.rollback()
    events = _count(session, AuditEvent)
    with pytest.raises(ValueError, match="body"):
        add_comment(session, "tonbo", entity_type="field", entity_id=REV, period=None,
                    body=" \n ", actor="asha.analyst")  # fmt: skip
    with pytest.raises(ValueError, match="entity_type"):
        add_comment(session, "tonbo", entity_type="case", entity_id="x", period=None,
                    body="hi", actor="asha.analyst")  # fmt: skip
    with pytest.raises(LookupError):
        add_comment(session, "nope", entity_type="field", entity_id=REV, period=None,
                    body="hi", actor="asha.analyst")  # fmt: skip
    session.add(Comment(case_id=case.id, entity_type="field", entity_id=REV, body="   ",
                        actor="x"))  # fmt: skip
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    assert _count(session, Comment) == 1 and _count(session, AuditEvent) == events
