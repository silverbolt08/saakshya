"""Review routes: overrides and exception dismissal, with permissions and nothing-written refusals."""

from sqlalchemy import func, select

from saakshya.domain import DocType, IssueProfile, LifecycleStage
from saakshya.models import (
    AnalysisException,
    AuditEvent,
    Case,
    ExceptionDismissal,
    FieldOverride,
)
from tests.conftest import login
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)
from tests.test_facts import _doc
from tests.test_workspace_api import ws  # noqa: F401  (fixture)

REV = "financial.revenue_from_operations"
GOOD = {"field_id": REV, "period": "FY2026", "action": "correct", "reason": "row misread",
        "value": "369.939", "scale": "million", "page_no": 1,
        "quote": "Total Income 373.24 3,699.39"}  # fmt: skip


def _counts(session):
    session.expire_all()
    return tuple(
        session.scalar(select(func.count()).select_from(m))
        for m in (FieldOverride, ExceptionDismissal, AuditEvent)
    )


def _rhp(case):
    return next(d for d in case.documents if d.doc_type == DocType.rhp)


def test_analyst_cannot_override(ws):  # noqa: F811
    client, session, case, _ = ws
    login(client, "asha.analyst")
    before = _counts(session)
    r = client.post("/cases/tonbo/overrides", json={**GOOD, "document_id": _rhp(case).id})
    assert r.status_code == 403
    login(client, "nina.viewer")
    assert client.post("/cases/tonbo/overrides", json={**GOOD, "document_id": 1}).status_code == 403
    assert _counts(session) == before


def test_reviewer_override_201_and_actor(ws):  # noqa: F811
    client, session, case, _ = ws
    login(client, "vikram.reviewer")
    r = client.post("/cases/tonbo/overrides", json={**GOOD, "document_id": _rhp(case).id})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["actor"] == "vikram.reviewer" and body["action"] == "correct"
    assert body["value"] == "369.939" and isinstance(body["value"], str)
    assert body["citation"] == {"document_id": _rhp(case).id, "page_no": 1,
                                "quote": "Total Income 373.24 3,699.39"}  # fmt: skip
    assert body["created_at"].endswith("Z") or "+00:00" in body["created_at"]
    ev = session.scalars(select(AuditEvent).where(AuditEvent.action == "field.override")).one()
    assert ev.actor == "vikram.reviewer"
    r = client.post("/cases/tonbo/overrides", json={"field_id": REV, "period": "FY2026",
                                                     "action": "reject", "reason": "wrong"})  # fmt: skip
    assert r.status_code == 201 and r.json()["actor"] == "vikram.reviewer"
    login(client, "nina.viewer")
    listed = client.get("/cases/tonbo/overrides").json()
    assert [o["action"] for o in listed] == ["correct", "reject"]
    assert [o["id"] for o in client.get(f"/cases/tonbo/overrides?field_id={REV}").json()] == [
        o["id"] for o in listed]
    login(client, "meera.approver")  # approvers hold `review` too
    r = client.post("/cases/tonbo/overrides", json={"field_id": REV, "period": "FY2026",
                                                     "action": "reject", "reason": "again"})  # fmt: skip
    assert r.status_code == 201 and r.json()["actor"] == "meera.approver"


def test_bad_correction_422_nothing_written(ws):  # noqa: F811
    client, session, case, _ = ws
    other = Case(slug="other", issuer_name="O", issue_profile=IssueProfile.mainboard,
                 lifecycle_stage=LifecycleStage.post_anchor, as_of=case.as_of)  # fmt: skip
    session.add(other)
    session.flush()
    foreign = _doc(session, other, DocType.rhp, "other.pdf")  # same page text as Tonbo's RHP
    session.commit()
    login(client, "vikram.reviewer")
    rhp = _rhp(case).id
    before = _counts(session)
    bad = {
        "quote not on page": {**GOOD, "document_id": rhp, "quote": "Total Income 999.99"},
        "value not in quote": {**GOOD, "document_id": rhp, "value": "369.938"},
        "whitespace reason": {**GOOD, "document_id": rhp, "reason": "  \t "},
        "other case document": {**GOOD, "document_id": foreign.id},
        "unknown document": {**GOOD, "document_id": 99999},
        "no such page": {**GOOD, "document_id": rhp, "page_no": 77},
        "float value": {**GOOD, "document_id": rhp, "value": 369.939},
        "missing citation": {**GOOD, "document_id": None},
        "bad action": {**GOOD, "document_id": rhp, "action": "approve"},
        "unknown key": {**GOOD, "document_id": rhp, "extra": 1},
        "resolve an OK fact": {"field_id": REV, "period": "FY2026", "action": "resolve",
                               "reason": "r", "candidate_id": 1},
    }  # fmt: skip
    for name, body in bad.items():
        r = client.post("/cases/tonbo/overrides", json=body)
        assert r.status_code == 422, (name, r.status_code, r.text)
        assert _counts(session) == before, name
    for path, body in (("/cases/nope/overrides", {**GOOD, "document_id": rhp}),
                       ("/cases/tonbo/overrides", {**GOOD, "document_id": rhp,
                                                   "field_id": "financial.nope"}),
                       ("/cases/tonbo/overrides", {**GOOD, "document_id": rhp,
                                                   "period": "FY1999"})):  # fmt: skip
        assert client.post(path, json=body).status_code == 404, body
    assert _counts(session) == before


def _exceptions(session, hard):
    session.expire_all()
    return list(session.scalars(
        select(AnalysisException).where(AnalysisException.hard_block.is_(hard))
        .order_by(AnalysisException.id)
    ))  # fmt: skip


def test_dismiss_bulk_with_hard_block_409(ws):  # noqa: F811
    client, session, _case, _ = ws
    login(client, "vikram.reviewer")
    hard, soft = _exceptions(session, True)[0], _exceptions(session, False)[0]
    before = _counts(session)
    r = client.post("/cases/tonbo/exceptions/dismiss",
                    json={"exception_ids": [hard.id, soft.id], "reason": "bulk"})  # fmt: skip
    assert r.status_code == 409
    assert _counts(session) == before
    login(client, "asha.analyst")
    r = client.post("/cases/tonbo/exceptions/dismiss",
                    json={"exception_ids": [soft.id], "reason": "x"})  # fmt: skip
    assert r.status_code == 403 and _counts(session) == before


def test_dismiss_single_hard_block_needs_reason_422(ws):  # noqa: F811
    client, session, _case, _ = ws
    login(client, "vikram.reviewer")
    hard = _exceptions(session, True)[0]
    before = _counts(session)
    for body in ({"exception_ids": [hard.id], "reason": "   "},
                 {"exception_ids": [], "reason": "x"},
                 {"exception_ids": [hard.id, hard.id], "reason": "x"}):  # fmt: skip
        r = client.post("/cases/tonbo/exceptions/dismiss", json=body)
        assert r.status_code == 422, (body, r.text)
    assert _counts(session) == before
    r = client.post("/cases/tonbo/exceptions/dismiss",
                    json={"exception_ids": [hard.id], "reason": "accepted for the prototype"})  # fmt: skip
    assert r.status_code == 201, r.text
    [d] = r.json()
    assert (d["exception_id"], d["actor"], d["reason"]) == (
        hard.id, "vikram.reviewer", "accepted for the prototype")
    r = client.post("/cases/tonbo/exceptions/dismiss",
                    json={"exception_ids": [hard.id], "reason": "again"})  # fmt: skip
    assert r.status_code == 422  # already dismissed


def test_dismiss_foreign_or_unknown_exception_404(ws):  # noqa: F811
    from saakshya.models import AnalysisRun

    client, session, case, _ = ws
    other = Case(slug="other", issuer_name="O", issue_profile=IssueProfile.mainboard,
                 lifecycle_stage=LifecycleStage.post_anchor, as_of=case.as_of)  # fmt: skip
    session.add(other)
    session.flush()
    session.add(AnalysisRun(id="x-analysis", case_id=other.id, extraction_run_id="r",
                            lifecycle_stage=other.lifecycle_stage, as_of=other.as_of))  # fmt: skip
    session.flush()
    foreign = AnalysisException(analysis_id="x-analysis", category="stale_data", severity="low",
                                hard_block=False, entity_type="document", entity_id="1",
                                period=None, message="m")  # fmt: skip
    session.add(foreign)
    session.commit()
    login(client, "vikram.reviewer")
    soft = _exceptions(session, False)[0]
    before = _counts(session)
    for ids in ([foreign.id], [soft.id, foreign.id], [99999]):
        r = client.post("/cases/tonbo/exceptions/dismiss", json={"exception_ids": ids, "reason": "x"})
        assert r.status_code == 404, (ids, r.text)
    assert client.post("/cases/other/exceptions/dismiss",
                       json={"exception_ids": [soft.id], "reason": "x"}).status_code == 404  # fmt: skip
    assert _counts(session) == before
    r = client.post("/cases/tonbo/exceptions/dismiss", json={"exception_ids": [soft.id], "reason": ""})
    assert r.status_code == 201 and r.json()[0]["exception_id"] == soft.id
