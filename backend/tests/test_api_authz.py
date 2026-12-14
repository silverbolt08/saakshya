import re

import jwt
import pytest

from saakshya.db import make_session_factory
from saakshya.models import AuditEvent, User
from tests.conftest import login

CASE = {
    "slug": "acme",
    "issuer_name": "Acme Fictional Ltd",
    "issue_profile": "mainboard",
    "lifecycle_stage": "pre_anchor",
    "as_of": "2026-09-30T05:30:00+05:30",
}
OPEN = {"/health", "/auth/login", "/docs", "/openapi.json", "/redoc", "/docs/oauth2-redirect"}


def _events(client) -> int:
    with make_session_factory(client.app.state.engine)() as s:
        return s.query(AuditEvent).count()


def test_health_and_login_open(api_client):
    assert api_client.get("/health").json() == {"ok": True}
    r = api_client.post("/auth/login", json={"username": "asha.analyst", "password": "asha-demo-pass"})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["access_token"]
    assert body["user"] == {
        "username": "asha.analyst",
        "display_name": "Asha Rao (Analyst)",
        "role": "analyst",
        "clearance": "dcm_only",
    }
    login(api_client, "asha.analyst")
    assert api_client.get("/auth/me").json() == body["user"]


def test_viewer_clearance_is_internal(api_client):
    login(api_client, "nina.viewer")
    assert api_client.get("/auth/me").json()["clearance"] == "internal"


def test_login_failure_same_body(api_client):
    bad = [("nobody", "x"), ("asha.analyst", "wrong")]
    for username, password in bad:
        r = api_client.post("/auth/login", json={"username": username, "password": password})
        assert r.status_code == 401 and r.json() == {"detail": "invalid credentials"}


def test_every_route_requires_auth(api_client):
    """Walks the OpenAPI paths, so it also guards every route added later."""
    checked = 0
    for path, methods in api_client.app.openapi()["paths"].items():
        if path in OPEN:
            continue
        url = re.sub(r"\{[^}]+\}", "1", path)
        for method in methods:
            r = api_client.request(method.upper(), url)
            assert r.status_code == 401, f"{method.upper()} {path} -> {r.status_code}"
            checked += 1
    assert checked >= 8


def test_bad_tokens_get_401_and_write_nothing(api_client, settings):
    before = _events(api_client)
    forged = jwt.encode({"sub": "meera.approver", "role": "approver", "exp": 9999999999},
                        "another-secret-of-at-least-32-bytes!!", algorithm="HS256")  # fmt: skip
    unsigned = jwt.encode({"sub": "meera.approver", "role": "approver", "exp": 9999999999},
                          None, algorithm="none")  # fmt: skip
    for token in (forged, unsigned, "garbage"):
        r = api_client.post("/cases", json=CASE, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401
    assert _events(api_client) == before


def test_viewer_cannot_write(api_client):
    login(api_client, "nina.viewer")
    before = _events(api_client)
    assert api_client.post("/cases", json=CASE).status_code == 403
    r = api_client.post("/cases/tonbo/what-if", json={"bid_amount": "10"})
    assert r.status_code == 403
    assert r.json() == {"detail": "role viewer lacks permission run"}
    assert api_client.post("/documents/1/reparse").status_code == 403
    assert _events(api_client) == before


def test_analyst_can_create_case(api_client):
    login(api_client, "asha.analyst")
    r = api_client.post("/cases", json=CASE)
    assert r.status_code == 201
    with make_session_factory(api_client.app.state.engine)() as s:
        ev = s.query(AuditEvent).filter_by(action="create_case").one()
        assert ev.actor == "asha.analyst"
    login(api_client, "nina.viewer")
    assert api_client.get(f"/cases/{r.json()['id']}").status_code == 200  # viewers read


def test_inactive_user_token_rejected(api_client):
    login(api_client, "asha.analyst")
    assert api_client.get("/auth/me").status_code == 200
    with make_session_factory(api_client.app.state.engine)() as s:
        s.query(User).filter_by(username="asha.analyst").one().active = False
        s.commit()
    assert api_client.get("/auth/me").status_code == 401
    r = api_client.post("/auth/login", json={"username": "asha.analyst", "password": "asha-demo-pass"})
    assert r.status_code == 401 and r.json() == {"detail": "invalid credentials"}


@pytest.mark.parametrize("header", ["", "Bearer", "Basic abc", "bearer "])
def test_malformed_authorization_header(api_client, header):
    assert api_client.get("/auth/me", headers={"Authorization": header}).status_code == 401
