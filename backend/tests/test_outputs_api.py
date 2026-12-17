"""Output routes: list, regenerate, transitions (maker-checker), tier-aware downloads, note, diff."""

# ruff: noqa: F811
import json

from sqlalchemy import func, select

from saakshya.access import MASKED_TEXT
from saakshya.models import AuditEvent, OutputTransition, OutputVersion
from saakshya.pipeline.render_job import render_outputs
from saakshya.render.narrative import DETERMINISTIC_SECTIONS
from tests.conftest import login
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)
from tests.test_workspace_api import ws  # noqa: F401  (fixture)


def _counts(session):
    session.expire_all()
    return tuple(
        session.scalar(select(func.count()).select_from(m))
        for m in (OutputVersion, OutputTransition, AuditEvent)
    )


def _render_v1(ws, actor="vikram.reviewer"):
    client, session, _case, _ = ws
    cfg = client.app.state.settings
    render_outputs(session, "tonbo", provider_name="none", actor=actor, settings=cfg)
    return cfg.storage_dir / "outputs/tonbo/v1"


def test_regenerate_replay_miss_falls_back(ws):
    client, session, _case, _ = ws
    cfg = client.app.state.settings
    assert cfg.render_provider == "replay"
    assert not cfg.replay_dir.exists() or not any(cfg.replay_dir.rglob("*.json"))
    login(client, "vikram.reviewer")
    r = client.post("/cases/tonbo/regenerate", json={})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["version"] == 1 and body["analysis_id"]
    manifest = json.loads(
        (cfg.storage_dir / "outputs/tonbo/v1/manifest.json").read_text(encoding="utf-8")
    )
    statuses = {n: s["status"] for n, s in manifest["narratives"].items()
                if n not in DETERMINISTIC_SECTIONS}  # fmt: skip
    assert statuses and set(statuses.values()) == {"fallback"}
    ev = session.scalars(select(AuditEvent).where(AuditEvent.action == "output.rendered")).one()
    assert ev.actor == "vikram.reviewer"
    after = json.loads(ev.after_json)
    assert isinstance(after["seconds"], int | float) and after["seconds"] >= 0
    fin = session.scalars(
        select(AuditEvent).where(AuditEvent.action == "analysis.finished").order_by(AuditEvent.id.desc())
    ).first()
    assert json.loads(fin.after_json)["bid_amount"] == "10"  # the latest analysis' bid
    r = client.post("/cases/tonbo/regenerate", json={"bid_amount": "15"})
    assert r.status_code == 201 and r.json()["version"] == 2
    before = _counts(session)
    for bad in ({"bid_amount": "-3"}, {"bid_amount": 15}, {"bid": "15"}):
        assert client.post("/cases/tonbo/regenerate", json=bad).status_code == 422, bad
    assert client.post("/cases/nope/regenerate", json={}).status_code == 404
    assert _counts(session) == before


def test_viewer_cannot_regenerate_or_submit(ws):
    client, session, _case, _ = ws
    _render_v1(ws)
    login(client, "nina.viewer")
    before = _counts(session)
    assert client.post("/cases/tonbo/regenerate", json={}).status_code == 403
    r = client.post("/cases/tonbo/outputs/1/transitions", json={"action": "submit"})
    assert r.status_code == 403
    login(client, "asha.analyst")  # an analyst may submit, never approve or return
    for action in ("approve", "return"):
        r = client.post("/cases/tonbo/outputs/1/transitions",
                        json={"action": action, "reason": "x"})  # fmt: skip
        assert r.status_code == 403, action
    assert _counts(session) == before


def test_transitions_api_and_maker_checker(ws):
    client, session, _case, _ = ws
    _render_v1(ws)
    login(client, "meera.approver")
    r = client.post("/cases/tonbo/outputs/1/transitions", json={"action": "approve"})
    assert r.status_code == 409 and "draft" in r.json()["detail"]
    r = client.post("/cases/tonbo/outputs/1/transitions", json={"action": "submit"})
    assert r.status_code == 201, r.text
    assert r.json()["to_state"] == "in_review" and r.json()["actor"] == "meera.approver"
    before = _counts(session)
    r = client.post("/cases/tonbo/outputs/1/transitions", json={"action": "approve"})
    assert r.status_code == 409 and "submit" in r.json()["detail"]
    r = client.post("/cases/tonbo/outputs/1/transitions", json={"action": "return", "reason": " "})
    assert r.status_code == 422
    assert _counts(session) == before
    login(client, "vikram.reviewer")  # the renderer is a reviewer: no approve permission
    assert client.post("/cases/tonbo/outputs/1/transitions",
                       json={"action": "approve"}).status_code == 403  # fmt: skip
    login(client, "kabir.approver")
    r = client.post("/cases/tonbo/outputs/1/transitions", json={"action": "approve", "reason": "ok"})
    assert r.status_code == 201 and r.json()["to_state"] == "approved"
    hist = client.get("/cases/tonbo/outputs/1/transitions").json()
    assert [(t["action"], t["actor"]) for t in hist] == [
        ("submit", "meera.approver"), ("approve", "kabir.approver")]
    assert hist[0]["created_at"].endswith("Z") or "+00:00" in hist[0]["created_at"]
    login(client, "nina.viewer")
    listed = client.get("/cases/tonbo/outputs").json()
    assert listed[0]["version"] == 1 and listed[0]["state"] == "approved"
    cases = client.get("/cases").json()
    assert cases[0]["latest_state"] == "approved"
    assert client.get("/cases/tonbo/outputs/7/transitions").status_code == 404
    bad = client.post("/cases/tonbo/outputs/1/transitions", json={"action": "publish"})
    assert bad.status_code in (403, 422)


def test_file_download_by_tier(ws):
    client, _session, _case, _ = ws
    _render_v1(ws)
    login(client, "nina.viewer")
    listed = client.get("/cases/tonbo/outputs").json()[0]
    assert "IPO_Working_v1.xlsx" in listed["files"]
    viewer = client.get("/cases/tonbo/outputs/1/files/IC_Note_v1.json")
    assert viewer.status_code == 200
    assert b"752.00" not in viewer.content and b"48.00" not in viewer.content
    assert MASKED_TEXT.encode() in viewer.content
    login(client, "vikram.reviewer")
    full = client.get("/cases/tonbo/outputs/1/files/IC_Note_v1.json")
    assert full.status_code == 200 and b"752.00" in full.content
    assert MASKED_TEXT.encode() not in full.content
    masked = client.get("/cases/tonbo/outputs/1/files/IC_Note_v1.json?tier=internal")
    assert masked.content == viewer.content
    xlsx = client.get("/cases/tonbo/outputs/1/files/IPO_Working_v1.xlsx")
    assert xlsx.status_code == 200 and xlsx.headers["content-type"].startswith(
        "application/vnd.openxmlformats")
    for name in ("../../saakshya.db", "..%2F..%2Ftest.db", "manifest_x.json", "internal",
                 "internal%2FExceptions_v1.json"):  # fmt: skip
        assert client.get(f"/cases/tonbo/outputs/1/files/{name}").status_code == 404, name
    assert client.get("/cases/tonbo/outputs/9/files/Exceptions_v1.json").status_code == 404
    login(client, "nina.viewer")
    r = client.get("/cases/tonbo/outputs/1/files/IC_Note_v1.json?tier=dcm_only")
    assert r.status_code == 403


def test_note_endpoint_by_tier(ws):
    client, _session, _case, _ = ws
    _render_v1(ws)
    login(client, "nina.viewer")
    note = client.get("/cases/tonbo/outputs/1/note").json()
    assert MASKED_TEXT in json.dumps(note, ensure_ascii=False)
    login(client, "asha.analyst")
    full = client.get("/cases/tonbo/outputs/1/note").json()
    assert MASKED_TEXT not in json.dumps(full, ensure_ascii=False)
    assert client.get("/cases/tonbo/outputs/4/note").status_code == 404


def test_diff_endpoint(ws):
    client, _session, _case, _ = ws
    login(client, "vikram.reviewer")
    assert client.post("/cases/tonbo/regenerate", json={}).status_code == 201
    assert client.post("/cases/tonbo/regenerate", json={"bid_amount": "15"}).status_code == 201
    d = client.get("/cases/tonbo/diff?from=1&to=2").json()
    assert d["bid"] == {"before": "10", "after": "15"}
    login(client, "nina.viewer")
    d = client.get("/cases/tonbo/diff?from=1&to=2").json()
    assert d["bid"] == {"before": MASKED_TEXT, "after": MASKED_TEXT}
    assert client.get("/cases/tonbo/diff?from=1&to=5").status_code == 404
