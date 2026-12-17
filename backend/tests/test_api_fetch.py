"""POST /cases/{id}/documents/fetch: a public PDF fetched by link, registered like an upload.
No real network: the app's fetch resolver and transport are replaced."""

import shutil
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from saakshya.audit import verify_chain
from saakshya.models import AuditEvent
from tests.conftest import login
from tests.fixtures.pdfs import make_text_pdf

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"
CASE = {"slug": "tonbo", "issuer_name": "Tonbo Imaging", "issue_profile": "mainboard",
        "lifecycle_stage": "pre_anchor", "as_of": "2026-09-30T05:30:00+05:30"}  # fmt: skip
URL = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/ad.pdf"


@pytest.fixture(autouse=True)
def config_files(settings):
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    for name in ("source_hierarchy.yaml", "rhp_sections.yaml", "users.yaml", "fetch_allowlist.yaml"):
        shutil.copy(REPO_CONFIG / name, settings.config_dir)


@pytest.fixture
def pdf_bytes(tmp_path):
    return make_text_pdf(tmp_path / "ad.pdf", ["Price band of Rs 485 to Rs 515 per equity share."]).read_bytes()


@pytest.fixture
def client(api_client, pdf_bytes):
    def handler(request):
        if str(request.url) == "https://www.bseindia.com/go":
            return httpx.Response(302, headers={"location": URL})
        if str(request.url) == URL:
            return httpx.Response(200, content=pdf_bytes)
        return httpx.Response(404)
    api_client.app.state.fetch_resolver = lambda host: ["93.184.216.34"]
    api_client.app.state.fetch_transport = httpx.MockTransport(handler)
    login(api_client, "asha.analyst")
    return api_client


def _case(client) -> int:
    r = client.post("/cases", json=CASE)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _fetch(client, cid, **over):
    body = {"url": URL, "doc_type": "price_band_ad", "source_owner": "BSE",
            "doc_date": "2026-09-25", "version_label": None, **over}  # fmt: skip
    return client.post(f"/cases/{cid}/documents/fetch", json=body)


def test_fetch_registers_and_parses_a_public_pdf(client):
    cid = _case(client)
    r = _fetch(client, cid, url="https://www.bseindia.com/go")
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["source_url"] == URL  # the address actually served, after the redirect
    assert doc["confidentiality"] == "public"
    assert doc["retrieved_at"] is None  # a primary document is judged by its date
    assert doc["doc_date"] == "2026-09-25"
    assert doc["file_name"] == "ad.pdf"
    docs = client.get(f"/cases/{cid}/documents").json()
    assert docs[0]["parse_status"] == "parsed"
    with client.app.state.session_factory() as s:
        ev = s.scalars(select(AuditEvent).where(AuditEvent.action == "document.fetched")).one()
        assert URL in ev.after_json and "https://www.bseindia.com/go" in ev.after_json
        assert doc["sha256"] in ev.after_json
        assert verify_chain(s).ok


def test_a_snapshot_gets_its_fetch_time(client):
    cid = _case(client)
    r = _fetch(client, cid, doc_type="market_snapshot", doc_date=None)
    assert r.status_code == 201, r.text
    assert r.json()["retrieved_at"] is not None


@pytest.mark.parametrize("over,why", [
    ({"url": "https://example.com/a.pdf"}, "not on the allowlist"),
    ({"url": "https://www.bseindia.com/missing.pdf"}, "404"),
    ({"doc_type": "investment_policy"}, "public document"),
    ({"doc_type": "rhp", "doc_date": None}, "publication date"),
])  # fmt: skip
def test_refusals_register_nothing(client, over, why):
    cid = _case(client)
    r = _fetch(client, cid, **over)
    assert r.status_code == 422
    assert why in r.json()["detail"]
    assert client.get(f"/cases/{cid}/documents").json() == []


def test_viewer_cannot_fetch(client):
    cid = _case(client)
    login(client, "nina.viewer")
    assert _fetch(client, cid).status_code == 403


def test_unknown_case(client):
    assert _fetch(client, 999).status_code == 404
