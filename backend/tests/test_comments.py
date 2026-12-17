"""Comment routes: who may comment, listing by entity, and DCM-only bodies hidden from viewers."""

from sqlalchemy import func, select

from saakshya.access import MASKED_TEXT
from saakshya.models import AuditEvent, Comment
from tests.conftest import login
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)
from tests.test_workspace_api import ws  # noqa: F401  (fixture)

REV = "financial.revenue_from_operations"


def _counts(session):
    session.expire_all()
    return tuple(session.scalar(select(func.count()).select_from(m)) for m in (Comment, AuditEvent))


def test_viewer_cannot_comment(ws):  # noqa: F811
    client, session, _case, _ = ws
    login(client, "nina.viewer")
    before = _counts(session)
    r = client.post("/cases/tonbo/comments",
                    json={"entity_type": "field", "entity_id": REV, "body": "hello"})  # fmt: skip
    assert r.status_code == 403 and _counts(session) == before


def test_analyst_comments_and_lists_by_entity(ws):  # noqa: F811
    client, session, _case, _ = ws
    login(client, "asha.analyst")
    r = client.post("/cases/tonbo/comments", json={"entity_type": "field", "entity_id": REV,
                                                    "period": "FY2026", "body": " check p.1 "})  # fmt: skip
    assert r.status_code == 201, r.text
    c = r.json()
    assert (c["actor"], c["body"], c["period"]) == ("asha.analyst", "check p.1", "FY2026")
    client.post("/cases/tonbo/comments", json={"entity_type": "metric", "entity_id": "pe_ratio",
                                                "body": "other"})  # fmt: skip
    got = client.get(f"/cases/tonbo/comments?entity_type=field&entity_id={REV}").json()
    assert [x["id"] for x in got] == [c["id"]]
    assert len(client.get("/cases/tonbo/comments").json()) == 2
    before = _counts(session)
    for body in ({"entity_type": "field", "entity_id": REV, "body": "  "},
                 {"entity_type": "case", "entity_id": REV, "body": "x"},
                 {"entity_type": "field", "entity_id": " ", "body": "x"}):  # fmt: skip
        assert client.post("/cases/tonbo/comments", json=body).status_code == 422, body
    assert client.post("/cases/nope/comments",
                       json={"entity_type": "field", "entity_id": REV, "body": "x"}).status_code == 404  # fmt: skip
    assert _counts(session) == before


def test_viewer_sees_no_dcm_comment_body(ws):  # noqa: F811
    client, _session, _case, _ = ws
    login(client, "vikram.reviewer")
    secret = "existing 38 + bid 10 = 48 against the limit"
    for etype, eid in (("rule", "IP/EQ/4.3.1"), ("exception", "1"), ("output", "1"),
                       ("note_section", "compliance_status")):  # fmt: skip
        assert client.post("/cases/tonbo/comments",
                           json={"entity_type": etype, "entity_id": eid, "body": secret}).status_code == 201  # fmt: skip
    client.post("/cases/tonbo/comments", json={"entity_type": "field", "entity_id": REV,
                                                "body": "visible note"})  # fmt: skip
    assert all(c["body"] == secret for c in client.get("/cases/tonbo/comments").json()[:4])
    login(client, "nina.viewer")
    bodies = [c["body"] for c in client.get("/cases/tonbo/comments").json()]
    assert bodies == [MASKED_TEXT] * 4 + ["visible note"]
    events = client.get("/cases/tonbo/audit?limit=1000").json()
    added = [e for e in events if e["action"] == "comment.added"]
    assert [e["reason"] for e in added] == [MASKED_TEXT] * 4 + ["visible note"]
