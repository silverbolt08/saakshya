"""`/pipeline/*`: providers, bank industries, starting / reading / cancelling / retrying runs."""

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from saakshya.api import routes_pipeline
from saakshya.case_config import BANK_POLICY
from saakshya.models import Case, PipelineJob
from tests.conftest import login
from tests.fixtures.pdfs import make_text_pdf

META = {"slug": "acme", "issuer_name": "Acme Widgets Limited", "issue_profile": "mainboard",
        "as_of": "2026-12-10T18:00:00+05:30", "offer_structure": "fresh_only",
        "bank_industry": "Energy", "bid": "10", "provider": "ollama"}  # fmt: skip


@pytest.fixture
def client(api_client, settings, monkeypatch):
    (settings.data_dir / BANK_POLICY).parent.mkdir(parents=True, exist_ok=True)
    make_text_pdf(settings.data_dir / BANK_POLICY, ["Investment policy extract."])
    monkeypatch.setattr(routes_pipeline, "provider_status",
                        lambda s: [{"name": "ollama", "available": True, "reason": None},
                                   {"name": "gemini", "available": False,
                                    "reason": "GEMINI_API_KEY is not set"}])  # fmt: skip
    started = []
    monkeypatch.setattr(routes_pipeline, "_start", lambda app, job_id: started.append(job_id))
    api_client.started = started
    return api_client


@pytest.fixture
def pdf(tmp_path) -> Path:
    return make_text_pdf(tmp_path / "rhp.pdf", ["Red Herring Prospectus", "THE OFFER"])


def _post(client, pdf, meta=None, name="rhp.pdf"):
    return client.post("/pipeline/runs", data={"meta": json.dumps(meta or META)},
                       files={"rhp": (name, pdf.read_bytes(), "application/pdf")})  # fmt: skip


def test_providers_and_industries(client):
    login(client, "asha.analyst")
    names = [p["name"] for p in client.get("/pipeline/providers").json()]
    assert names == ["ollama", "gemini"]
    assert "Energy" in client.get("/pipeline/bank-industries").json()["industries"]


def test_viewer_cannot_start_a_run(client, pdf):
    login(client, "nina.viewer")
    assert _post(client, pdf).status_code == 403


def test_happy_path_creates_a_queued_job(client, pdf, settings):
    login(client, "asha.analyst")
    r = _post(client, pdf)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["slug"] == "acme" and client.started == [body["job_id"]]
    got = client.get(f"/pipeline/runs/{body['job_id']}").json()
    assert got["status"] == "queued"
    assert [s["name"] for s in got["stages"]] == ["register", "parse", "extract", "analyse",
                                                   "render", "score"]  # fmt: skip
    assert all(s["status"] == "waiting" for s in got["stages"])
    assert got["issuer_name"] == "Acme Widgets Limited"
    assert any(e["action"] == "pipeline.job_created" for e in got["log"])
    runs = client.get("/pipeline/runs").json()
    assert runs[0]["job_id"] == body["job_id"]


def test_unavailable_provider_is_refused_and_nothing_written(client, pdf, settings):
    login(client, "asha.analyst")
    r = _post(client, pdf, {**META, "provider": "gemini"})
    assert r.status_code == 422 and "GEMINI_API_KEY" in r.text
    assert not (settings.storage_dir / "cases" / "acme").exists()


def test_not_a_pdf_is_refused(client, tmp_path, settings):
    login(client, "asha.analyst")
    txt = tmp_path / "notes.txt"
    txt.write_text("hello", encoding="utf-8")
    r = _post(client, txt, name="notes.pdf")
    assert r.status_code == 422 and "PDF" in r.text
    assert not (settings.storage_dir / "cases" / "acme").exists()


def test_bad_meta_is_refused(client, pdf):
    login(client, "asha.analyst")
    assert _post(client, pdf, {**META, "slug": "Bad Slug"}).status_code == 422
    assert _post(client, pdf, {**META, "bid": "abc"}).status_code == 422


def test_existing_slug_conflicts(client, pdf, settings):
    login(client, "asha.analyst")
    (settings.data_dir / "cases" / "tonbo").mkdir(parents=True)
    r = _post(client, pdf, {**META, "slug": "tonbo"})
    assert r.status_code == 409 and "already exists" in r.text


def test_cancel_then_retry(client, pdf):
    login(client, "asha.analyst")
    job_id = _post(client, pdf).json()["job_id"]
    assert client.post(f"/pipeline/runs/{job_id}/retry").status_code == 409  # still queued
    r = client.post(f"/pipeline/runs/{job_id}/cancel")
    assert r.status_code == 200
    with client.app.state.session_factory() as s:
        s.get(PipelineJob, job_id).status = "cancelled"
        s.commit()
    r = client.post(f"/pipeline/runs/{job_id}/retry")
    assert r.status_code == 200 and r.json()["status"] == "queued"
    assert client.started == [job_id, job_id]


def test_unknown_run_is_404(client):
    login(client, "asha.analyst")
    assert client.get("/pipeline/runs/999").status_code == 404


def test_cases_list_shows_the_pipeline_state(client, pdf):
    login(client, "asha.analyst")
    job_id = _post(client, pdf).json()["job_id"]
    with client.app.state.session_factory() as s:
        from datetime import datetime

        s.add(Case(slug="acme", issuer_name="Acme", issue_profile="mainboard",
                   lifecycle_stage="pre_anchor", as_of=datetime(2026, 12, 10)))  # fmt: skip
        job = s.get(PipelineJob, job_id)
        stages = json.loads(job.stages_json)
        stages[2]["status"] = "failed"
        job.status, job.stages_json = "failed", json.dumps(stages)
        s.commit()
    row = next(c for c in client.get("/cases").json() if c["slug"] == "acme")
    assert row["pipeline"] == {"job_id": job_id, "status": "failed", "failed_stage": "extract"}


def test_startup_marks_a_running_job_interrupted(settings, pdf):
    from fastapi.testclient import TestClient

    from saakshya.api.app import create_app

    with TestClient(create_app(settings)) as c, c.app.state.session_factory() as s:
        s.add(PipelineJob(case_slug="x", provider="ollama", bid="1", status="running",
                          stages_json="[]", created_by="asha.analyst"))  # fmt: skip
        s.commit()
    with TestClient(create_app(settings)) as c, c.app.state.session_factory() as s:
        assert s.scalar(select(PipelineJob.status)) == "interrupted"


# --- Starting from a prospectus link (the server fetches it; no real network) ---------------------

RHP_URL = "https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/1796211671274.pdf"


@pytest.fixture
def linked(client, pdf, settings):
    import shutil

    import httpx

    settings.config_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(__file__).resolve().parents[2] / "config" / "fetch_allowlist.yaml", settings.config_dir)

    def handler(request):
        if str(request.url) == RHP_URL:
            return httpx.Response(200, content=pdf.read_bytes())
        return httpx.Response(404)
    client.app.state.fetch_resolver = lambda host: ["93.184.216.34"]
    client.app.state.fetch_transport = httpx.MockTransport(handler)
    return client


def _post_url(client, url, meta=None):
    return client.post("/pipeline/runs", data={"meta": json.dumps(meta or META), "rhp_url": url})


def test_a_run_can_start_from_a_prospectus_link(linked, pdf, settings):
    login(linked, "asha.analyst")
    r = _post_url(linked, RHP_URL)
    assert r.status_code == 201, r.text
    folder = settings.storage_dir / "cases" / "acme"
    assert (folder / "rhp.pdf").read_bytes() == pdf.read_bytes()
    source = json.loads((folder / "rhp_source.json").read_text(encoding="utf-8"))
    assert source["final_url"] == RHP_URL and source["sha256"]
    log = linked.get(f"/pipeline/runs/{r.json()['job_id']}").json()["log"]
    assert any(e["action"] == "pipeline.job_created" for e in log)


def test_a_link_off_the_allowlist_is_refused_and_nothing_written(linked, settings):
    login(linked, "asha.analyst")
    r = _post_url(linked, "https://example.com/rhp.pdf")
    assert r.status_code == 422 and "allowlist" in r.text
    assert not (settings.storage_dir / "cases" / "acme").exists()


def test_give_a_file_or_a_link_not_both_or_neither(linked, pdf):
    login(linked, "asha.analyst")
    both = linked.post("/pipeline/runs", data={"meta": json.dumps(META), "rhp_url": RHP_URL},
                       files={"rhp": ("rhp.pdf", pdf.read_bytes(), "application/pdf")})  # fmt: skip
    assert both.status_code == 422 and "either" in both.text
    neither = linked.post("/pipeline/runs", data={"meta": json.dumps(META)})
    assert neither.status_code == 422 and "either" in neither.text
