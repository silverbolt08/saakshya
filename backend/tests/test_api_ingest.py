import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from saakshya.api.app import create_app
from saakshya.audit import verify_chain
from saakshya.db import make_session_factory
from saakshya.models import AuditEvent
from tests.conftest import login
from tests.fixtures.pdfs import make_text_pdf

CASE = {
    "slug": "tonbo",
    "issuer_name": "Tonbo Imaging",
    "issue_profile": "mainboard",
    "lifecycle_stage": "pre_anchor",
    "as_of": "2026-09-30T05:30:00+05:30",
}
META = {"doc_type": "rhp", "source_owner": "issuer", "confidentiality": "public"}


REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture(autouse=True)
def config_files(settings):
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    for name in ("source_hierarchy.yaml", "rhp_sections.yaml", "users.yaml"):
        shutil.copy(REPO_CONFIG / name, settings.config_dir)


@pytest.fixture
def client(api_client):
    login(api_client, "asha.analyst")
    return api_client


def _case(client) -> int:
    r = client.post("/cases", json=CASE)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _upload(client, case_id, path, meta=None, name=None):
    with open(path, "rb") as f:
        return client.post(
            f"/cases/{case_id}/documents",
            files={"file": (name or path.name, f, "application/pdf")},
            data={"meta": json.dumps(meta or META)},
        )


def test_upload_parse_and_read_page(client, tmp_path):
    cid = _case(client)
    pdf = make_text_pdf(tmp_path / "rhp.pdf", ["Hello Saakshya page one text for the RHP."])
    r = _upload(client, cid, pdf, name="आरएचपी file.pdf")
    assert r.status_code == 201
    assert r.json()["file_name"] == "आरएचपी file.pdf"
    docs = client.get(f"/cases/{cid}/documents").json()
    assert docs[0]["parse_status"] == "parsed"
    assert docs[0]["page_count"] == 1
    assert docs[0]["hierarchy_rank"] == 1
    did = docs[0]["id"]
    page = client.get(f"/documents/{did}/pages/1").json()
    assert "Hello Saakshya" in page["text"]
    assert page["words"]
    img = client.get(f"/documents/{did}/pages/1/image")
    assert img.headers["content-type"] == "image/png"
    f = client.get(f"/documents/{did}/file")
    assert f.headers["content-type"] == "application/pdf"
    assert f.content.startswith(b"%PDF")
    sec = client.get(f"/documents/{did}/sections").json()
    assert "missing_keys" in sec and "spans" in sec
    assert client.get(f"/documents/{did}/pages/9").status_code == 404
    assert client.get("/documents/999/file").status_code == 404


def test_snapshot_without_timestamp_is_422(client, tmp_path):
    cid = _case(client)
    pdf = make_text_pdf(tmp_path / "s.pdf", ["snap"])
    meta = {**META, "doc_type": "market_snapshot"}
    assert _upload(client, cid, pdf, meta).status_code == 422
    r = client.post(
        f"/cases/{cid}/documents",
        files={"file": ("s.pdf", pdf.read_bytes(), "application/pdf")},
        data={"meta": "not json"},
    )
    assert r.status_code == 422


def test_failed_document_does_not_break_case(client, tmp_path):
    cid = _case(client)
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a pdf at all")
    good = make_text_pdf(tmp_path / "good.pdf", ["A valid page with enough text to parse."])
    assert _upload(client, cid, bad).status_code == 201
    assert _upload(client, cid, good).status_code == 201
    r = client.get(f"/cases/{cid}")
    assert r.status_code == 200
    assert r.json()["document_counts"] == {"failed": 1, "parsed": 1}


def test_duplicate_upload_not_reparsed_and_audit_ok(client, settings, tmp_path):
    cid = _case(client)
    pdf = make_text_pdf(tmp_path / "a.pdf", ["Same content on the only page."])
    _upload(client, cid, pdf, name="a.pdf")
    r = _upload(client, cid, pdf, name="b.pdf")
    assert r.json()["duplicate_of"] is not None
    assert client.get(f"/cases/{cid}").json()["document_counts"] == {"parsed": 2}
    sf = make_session_factory(client.app.state.engine)
    with sf() as s:
        actions = [e.action for e in s.query(AuditEvent).order_by(AuditEvent.id)]
        assert "create_case" in actions
        assert verify_chain(s).ok


def test_duplicate_slug_409_and_unknown_case_404(client):
    _case(client)
    assert client.post("/cases", json=CASE).status_code == 409
    assert client.get("/cases/999").status_code == 404


def test_section_map_failure_keeps_document_parsed(client, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("section boom")

    monkeypatch.setattr("saakshya.pipeline.ingest_job.build_section_map", boom)
    cid = _case(client)
    pdf = make_text_pdf(tmp_path / "rhp.pdf", ["Some RHP page text that is long enough."])
    assert _upload(client, cid, pdf).status_code == 201
    doc = client.get(f"/cases/{cid}/documents").json()[0]
    assert doc["parse_status"] == "parsed"
    assert doc["parse_error"] is None
    assert client.get(f"/documents/{doc['id']}/pages/1").status_code == 200
    assert client.get(f"/documents/{doc['id']}/sections").json()["spans"] == []
    sf = make_session_factory(client.app.state.engine)
    with sf() as s:
        ev = s.query(AuditEvent).filter_by(action="section_map_failed").all()
        assert len(ev) == 1 and "section boom" in ev[0].reason
        assert verify_chain(s).ok


def test_unexpected_parse_error_does_not_leave_parsing(client, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("parse boom")

    monkeypatch.setattr("saakshya.pipeline.ingest_job.parse_document", boom)
    cid = _case(client)
    pdf = make_text_pdf(tmp_path / "x.pdf", ["Text text text text text text text."])
    _upload(client, cid, pdf)
    doc = client.get(f"/cases/{cid}/documents").json()[0]
    assert doc["parse_status"] == "failed"


def test_datetimes_serialised_as_utc_with_offset(client, tmp_path):
    r = client.post("/cases", json=CASE)
    body = r.json()
    assert body["as_of"] == "2026-09-30T00:00:00+00:00"
    assert body["created_at"].endswith("+00:00")
    assert client.get(f"/cases/{body['id']}").json()["as_of"].endswith("+00:00")
    pdf = make_text_pdf(tmp_path / "s.pdf", ["snapshot page"])
    meta = {
        **META,
        "doc_type": "market_snapshot",
        "retrieved_at": "2026-10-14T18:00:00+05:30",
        "source_url": "https://example.com/s",
    }
    doc = _upload(client, body["id"], pdf, meta).json()
    assert doc["ingested_at"].endswith("+00:00")
    assert doc["retrieved_at"] == "2026-10-14T12:30:00+00:00"


def test_naive_datetimes_rejected_at_the_api(client, tmp_path):
    r = client.post("/cases", json={**CASE, "as_of": "2026-09-30T00:00:00"})
    assert r.status_code == 422 and "timezone" in r.text
    cid = _case(client)
    pdf = make_text_pdf(tmp_path / "s.pdf", ["snapshot page"])
    meta = {
        **META,
        "doc_type": "market_snapshot",
        "retrieved_at": "2026-10-14T18:00:00",
        "source_url": "https://example.com/s",
    }
    r = _upload(client, cid, pdf, meta)
    assert r.status_code == 422 and "timezone" in r.text


def _set_status(client, doc_id, status):
    from saakshya.domain import ParseStatus
    from saakshya.models import Document

    sf = make_session_factory(client.app.state.engine)
    with sf() as s:
        s.get(Document, doc_id).parse_status = ParseStatus(status)
        s.commit()


def test_startup_sweeps_documents_stuck_in_parsing(settings, tmp_path):
    with TestClient(create_app(settings)) as c1:
        login(c1, "asha.analyst")
        cid = _case(c1)
        pdf = make_text_pdf(tmp_path / "a.pdf", ["A valid page with enough text to parse."])
        did = _upload(c1, cid, pdf).json()["id"]
        _set_status(c1, did, "parsing")  # simulate a crash mid-parse
    with TestClient(create_app(settings)) as c2:  # restart
        login(c2, "asha.analyst")
        doc = c2.get(f"/cases/{cid}/documents").json()[0]
        assert doc["parse_status"] == "failed"
        assert doc["parse_error"] == "interrupted (process restarted)"
        sf = make_session_factory(c2.app.state.engine)
        with sf() as s:
            ev = s.query(AuditEvent).filter_by(action="parse_interrupted").one()
            assert ev.actor == "system" and ev.entity_id == str(did)
            assert verify_chain(s).ok


def test_reparse_endpoint(client, tmp_path):
    cid = _case(client)
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a pdf at all")
    did = _upload(client, cid, bad).json()["id"]
    assert client.get(f"/cases/{cid}/documents").json()[0]["parse_status"] == "failed"
    r = client.post(f"/documents/{did}/reparse")
    assert r.status_code == 202
    assert client.get(f"/cases/{cid}/documents").json()[0]["parse_status"] == "failed"
    _set_status(client, did, "parsing")
    assert client.post(f"/documents/{did}/reparse").status_code == 409
    assert client.post("/documents/999/reparse").status_code == 404
    sf = make_session_factory(client.app.state.engine)
    with sf() as s:
        assert s.query(AuditEvent).filter_by(action="reparse_requested").count() == 1
        assert s.query(AuditEvent).filter_by(action="parse_started").count() == 2
        assert verify_chain(s).ok


def test_reparse_recovers_failed_document(client, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("transient")

    cid = _case(client)
    pdf = make_text_pdf(tmp_path / "a.pdf", ["A valid page with enough text to parse."])
    with monkeypatch.context() as m:
        m.setattr("saakshya.pipeline.ingest_job.parse_document", boom)
        did = _upload(client, cid, pdf).json()["id"]
    assert client.get(f"/cases/{cid}/documents").json()[0]["parse_status"] == "failed"
    assert client.post(f"/documents/{did}/reparse").status_code == 202
    doc = client.get(f"/cases/{cid}/documents").json()[0]
    assert doc["parse_status"] == "parsed" and doc["parse_error"] is None


def test_storage_paths_stored_relative(client, settings, tmp_path):
    from saakshya.models import Document, Page

    cid = _case(client)
    pdf = make_text_pdf(tmp_path / "rhp.pdf", ["Hello Saakshya page one text for the RHP."])
    did = _upload(client, cid, pdf).json()["id"]
    sf = make_session_factory(client.app.state.engine)
    with sf() as s:
        doc = s.get(Document, did)
        page = s.query(Page).filter_by(document_id=did, page_no=1).one()
        assert doc.storage_path == f"originals/{doc.sha256}.pdf"
        assert page.image_path == f"pages/{did}/1.png"
        assert (settings.storage_dir / page.image_path).is_file()
    assert client.get(f"/documents/{did}/file").content.startswith(b"%PDF")
    assert client.get(f"/documents/{did}/pages/1/image").headers["content-type"] == "image/png"
    assert client.post(f"/documents/{did}/reparse").status_code == 202
    assert client.get(f"/cases/{cid}/documents").json()[0]["parse_status"] == "parsed"
