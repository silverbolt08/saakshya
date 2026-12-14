"""Output workflow: draft -> in_review -> changes_requested / approved, with server-side
maker-checker (an approver who made anything in the version cannot approve it)."""

# ruff: noqa: F811
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from saakshya.analyse.exceptions import dismiss_exceptions
from saakshya.audit import verify_chain
from saakshya.auth import CurrentUser
from saakshya.domain import Role
from saakshya.models import AnalysisException, AuditEvent, OutputTransition
from saakshya.pipeline.analyse_job import latest_analysis, run_analysis
from saakshya.pipeline.render_job import render_outputs
from saakshya.review import create_override
from saakshya.workflow import (
    MakerCheckerError,
    StateError,
    makers,
    output_state,
    transition,
)
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)
from tests.test_facts import REV

VIKRAM = CurrentUser("vikram.reviewer", "Vikram", Role.reviewer)
MEERA = CurrentUser("meera.approver", "Meera", Role.approver)
KABIR = CurrentUser("kabir.approver", "Kabir", Role.approver)
ASHA = CurrentUser("asha.analyst", "Asha", Role.analyst)


@pytest.fixture
def wf(analysed_db):
    """Tonbo-like DB analysed at bid 10 with v1 rendered by vikram.reviewer."""
    session, cfg, case = analysed_db
    run_analysis(session, "tonbo", bid=Decimal(10), settings=cfg)
    render_outputs(session, "tonbo", provider_name="none", actor="vikram.reviewer", settings=cfg)
    return session, cfg, case


def _regenerate(session, cfg, actor="vikram.reviewer"):
    run_analysis(session, "tonbo", bid=Decimal(10), settings=cfg)
    return render_outputs(session, "tonbo", provider_name="none", actor=actor, settings=cfg)


def _events(session, action):
    return list(session.scalars(select(AuditEvent).where(AuditEvent.action == action)))


def _count(session):
    session.expire_all()
    return (
        session.scalar(select(func.count()).select_from(OutputTransition)),
        session.scalar(select(func.count()).select_from(AuditEvent)),
    )


def test_happy_path(wf):
    session, _cfg, _ = wf
    t1 = transition(session, "tonbo", 1, "submit", user=VIKRAM, reason=None)
    session.commit()
    assert (t1.from_state, t1.to_state, t1.actor) == ("draft", "in_review", "vikram.reviewer")
    t2 = transition(session, "tonbo", 1, "approve", user=KABIR, reason="looks right")
    session.commit()
    assert output_state(session, t2.output_version_id) == "approved"
    assert session.scalar(select(func.count()).select_from(OutputTransition)) == 2
    assert len(_events(session, "output.submit")) == 1
    ev = _events(session, "output.approve")[0]
    assert ev.actor == "kabir.approver" and ev.reason == "looks right"
    assert '"in_review"' in ev.before_json and '"approved"' in ev.after_json
    assert verify_chain(session).ok


def test_return_needs_reason_then_resubmit(wf):
    session, _cfg, _ = wf
    transition(session, "tonbo", 1, "submit", user=VIKRAM, reason=None)
    session.commit()
    before = _count(session)
    for bad in (None, "", "   "):
        with pytest.raises(ValueError, match="reason"):
            transition(session, "tonbo", 1, "return", user=KABIR, reason=bad)
        session.rollback()
    assert _count(session) == before
    t = transition(session, "tonbo", 1, "return", user=KABIR, reason="check the bid line")
    session.commit()
    assert t.to_state == "changes_requested" and t.reason == "check the bid line"
    t = transition(session, "tonbo", 1, "submit", user=VIKRAM, reason=None)
    session.commit()
    assert (t.from_state, t.to_state) == ("changes_requested", "in_review")


def test_wrong_state_409(wf):
    session, _cfg, _ = wf
    before = _count(session)
    with pytest.raises(StateError, match="draft"):
        transition(session, "tonbo", 1, "approve", user=KABIR, reason=None)
    session.rollback()
    with pytest.raises(StateError):
        transition(session, "tonbo", 1, "return", user=KABIR, reason="x")
    session.rollback()
    assert _count(session) == before


def test_maker_cannot_approve_override_author(wf):
    session, cfg, _ = wf
    create_override(session, "tonbo", field_id=REV, period="FY2026", action="verify",
                    actor="meera.approver", reason="checked against p.1", settings=cfg)  # fmt: skip
    session.commit()
    v2 = _regenerate(session, cfg)
    assert v2.version == 2
    assert "meera.approver" in makers(session, v2)
    transition(session, "tonbo", 2, "submit", user=VIKRAM, reason=None)
    session.commit()
    before = _count(session)
    with pytest.raises(MakerCheckerError, match="override"):
        transition(session, "tonbo", 2, "approve", user=MEERA, reason=None)
    session.rollback()
    assert _count(session) == before
    t = transition(session, "tonbo", 2, "approve", user=KABIR, reason=None)
    session.commit()
    assert t.to_state == "approved"


def test_carried_dismissal_counts_its_human_dismisser(wf):
    session, cfg, _ = wf
    aid = latest_analysis(session, "tonbo").id
    exc = session.scalars(
        select(AnalysisException).where(AnalysisException.analysis_id == aid)
    ).first()
    dismiss_exceptions(session, [exc.id], actor="meera.approver", reason="accepted for the demo")
    session.commit()
    v2 = _regenerate(session, cfg)  # the dismissal is carried by `system`
    assert "meera.approver" in makers(session, v2) and "system" not in makers(session, v2)
    transition(session, "tonbo", 2, "submit", user=VIKRAM, reason=None)
    session.commit()
    with pytest.raises(MakerCheckerError, match="dismiss"):
        transition(session, "tonbo", 2, "approve", user=MEERA, reason=None)
    session.rollback()


def test_renderer_cannot_approve(wf):
    session, cfg, _ = wf
    _regenerate(session, cfg, actor="kabir.approver")
    transition(session, "tonbo", 2, "submit", user=ASHA, reason=None)
    session.commit()
    with pytest.raises(MakerCheckerError, match="render"):
        transition(session, "tonbo", 2, "approve", user=KABIR, reason=None)
    session.rollback()


def test_submitter_cannot_approve(wf):
    session, _cfg, _ = wf
    transition(session, "tonbo", 1, "submit", user=MEERA, reason=None)
    session.commit()
    before = _count(session)
    with pytest.raises(MakerCheckerError, match="submit"):
        transition(session, "tonbo", 1, "approve", user=MEERA, reason=None)
    session.rollback()
    assert _count(session) == before


def test_superseded_version_refused(wf):
    session, cfg, _ = wf
    transition(session, "tonbo", 1, "submit", user=VIKRAM, reason=None)
    session.commit()
    _regenerate(session, cfg)
    with pytest.raises(StateError, match="superseded by v2"):
        transition(session, "tonbo", 1, "approve", user=KABIR, reason=None)
    session.rollback()


def test_permission_checked_in_workflow(wf):
    session, _cfg, _ = wf
    transition(session, "tonbo", 1, "submit", user=ASHA, reason=None)
    session.commit()
    with pytest.raises(PermissionError):
        transition(session, "tonbo", 1, "approve", user=VIKRAM, reason=None)
    session.rollback()


def test_unknown_version_or_action(wf):
    session, _cfg, _ = wf
    with pytest.raises(LookupError):
        transition(session, "tonbo", 9, "submit", user=VIKRAM, reason=None)
    with pytest.raises(LookupError):
        transition(session, "nope", 1, "submit", user=VIKRAM, reason=None)
    with pytest.raises(ValueError, match="action"):
        transition(session, "tonbo", 1, "publish", user=VIKRAM, reason=None)


def test_transition_rows_append_only(wf):
    session, _cfg, _ = wf
    t = transition(session, "tonbo", 1, "submit", user=VIKRAM, reason=None)
    session.commit()
    t.reason = "edited"
    with pytest.raises(Exception, match="append-only"):
        session.commit()
    session.rollback()
    session.delete(t)
    with pytest.raises(Exception, match="append-only"):
        session.commit()
    session.rollback()
