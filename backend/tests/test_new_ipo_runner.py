"""The New IPO pipeline runner: stages in order, conflicts, failure and retry, cancel, restart
sweep, residency and the scorecard of a case without an answer key."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from saakshya.case_config import BANK_POLICY
from saakshya.db import make_session_factory
from saakshya.llm import FakeProvider
from saakshya.models import AuditEvent, Case, Document, PipelineJob
from saakshya.pipeline.new_ipo import (
    STAGES,
    JobConflict,
    NewIpoRequest,
    create_job,
    request_cancel,
    retry_job,
    run_job,
    sweep_interrupted_jobs,
)
from tests.fixtures.pdfs import make_rhp_like_pdf, make_text_pdf

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def cfg(settings):
    s = settings.model_copy(update={"config_dir": ROOT / "config"})
    (s.data_dir / BANK_POLICY).parent.mkdir(parents=True, exist_ok=True)
    make_text_pdf(s.data_dir / BANK_POLICY, ["SYNTHETIC – FOR PROTOTYPE\nInvestment policy extract."])
    return s


@pytest.fixture
def factory(engine):
    return make_session_factory(engine)


@pytest.fixture
def rhp(tmp_path):
    return make_rhp_like_pdf(tmp_path / "upload.pdf")


def _req(**kw):
    base = {"slug": "acme", "issuer_name": "Acme Widgets Limited", "issue_profile": "mainboard",
            "as_of": datetime(2026, 12, 10, 12, 30, tzinfo=UTC), "offer_structure": "fresh_only",
            "bank_industry": "Energy", "bid": "10", "provider": "ollama"}  # fmt: skip
    base.update(kw)
    return NewIpoRequest(**base)


def _empty(*_a):
    return {"items": []}


def _job(factory, job_id) -> PipelineJob:
    with factory() as s:
        job = s.get(PipelineJob, job_id)
        s.expunge(job)
        return job


def _stages(job):
    return json.loads(job.stages_json)


def _actions(session, action):
    rows = session.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id))
    return [json.loads(e.after_json)["stage"] for e in rows]


def test_happy_path_runs_all_stages_in_order(session, factory, cfg, rhp):
    job = create_job(session, cfg, _req(), rhp, "asha.analyst")
    run_job(factory, cfg, job.id, provider=FakeProvider(_empty))
    job = _job(factory, job.id)
    assert job.status == "succeeded", _stages(job)
    assert [st["name"] for st in _stages(job)] == list(STAGES)
    assert all(st["status"] == "done" for st in _stages(job))
    session.expire_all()
    assert _actions(session, "pipeline.stage_finished") == list(STAGES)
    case = session.scalar(select(Case).where(Case.slug == "acme"))
    docs = list(session.scalars(select(Document).where(Document.case_id == case.id)))
    assert {d.doc_type.value: d.confidentiality.value for d in docs} == {
        "rhp": "public", "investment_policy": "confidential", "cme_summary": "confidential"}
    assert (cfg.storage_dir / "eval" / "scorecard.json").is_file()
    detail = {st["name"]: st["detail"] for st in _stages(job)}
    assert detail["register"] == "3 documents registered"
    assert re.fullmatch(r"3 documents read, \d+ pages", detail["parse"])
    assert re.match(r"\d+ usable, \d+ to review, \d+ missing", detail["extract"])
    assert detail["analyse"].startswith("policy conclusion at ₹ 10 crore: ")
    assert re.fullmatch(r"scorecard: \d+ pass, \d+ info, \d+ fail", detail["score"])


def test_second_job_while_one_is_queued_conflicts(session, cfg, rhp):
    create_job(session, cfg, _req(), rhp, "asha.analyst")
    with pytest.raises(JobConflict, match="in progress"):
        create_job(session, cfg, _req(slug="other"), rhp, "asha.analyst")


def test_existing_data_folder_conflicts_and_writes_nothing(session, cfg, rhp):
    (cfg.data_dir / "cases" / "tonbo").mkdir(parents=True)
    with pytest.raises(JobConflict, match="already exists"):
        create_job(session, cfg, _req(slug="tonbo"), rhp, "asha.analyst")
    assert not (cfg.storage_dir / "cases" / "tonbo").exists()
    assert session.scalar(select(PipelineJob)) is None


def test_bad_request_values_are_rejected():
    with pytest.raises(ValueError):
        _req(slug="Bad Slug!")
    with pytest.raises(ValueError):
        _req(bank_industry="Space Mining")
    with pytest.raises(ValueError):
        _req(bid="abc")
    with pytest.raises(ValueError):
        _req(bid="0")


def test_failure_stops_and_retry_resumes_from_the_failed_stage(session, factory, cfg, rhp):
    def boom(*_a):
        raise RuntimeError("Ollama stopped answering")

    job = create_job(session, cfg, _req(), rhp, "asha.analyst")
    run_job(factory, cfg, job.id, provider=FakeProvider(boom))
    job = _job(factory, job.id)
    assert job.status == "failed"
    st = {s["name"]: s for s in _stages(job)}
    assert st["parse"]["status"] == "done" and st["extract"]["status"] == "failed"
    assert "Ollama stopped answering" in st["extract"]["detail"]
    assert st["analyse"]["status"] == "waiting"

    retry_job(session, job.id, "asha.analyst")
    run_job(factory, cfg, job.id, provider=FakeProvider(_empty))
    job = _job(factory, job.id)
    assert job.status == "succeeded"
    session.expire_all()
    assert _actions(session, "pipeline.stage_started").count("parse") == 1  # not re-run


def test_cancel_before_run_stops_at_the_first_stage_boundary(session, factory, cfg, rhp):
    job = create_job(session, cfg, _req(), rhp, "asha.analyst")
    request_cancel(session, job.id, "asha.analyst")
    run_job(factory, cfg, job.id, provider=FakeProvider(_empty))
    job = _job(factory, job.id)
    assert job.status == "cancelled"
    assert all(s["status"] == "waiting" for s in _stages(job))


def test_cancel_inside_extraction(session, factory, cfg, rhp):
    job = create_job(session, cfg, _req(), rhp, "asha.analyst")

    def answer(*_a):
        with factory() as s:
            request_cancel(s, job.id, "asha.analyst")
        return {"items": []}

    run_job(factory, cfg, job.id, provider=FakeProvider(answer))
    job = _job(factory, job.id)
    assert job.status == "cancelled"
    assert {s["name"]: s["status"] for s in _stages(job)}["extract"] == "cancelled"


def test_sweep_marks_a_running_job_interrupted(session, factory, cfg, rhp):
    job = create_job(session, cfg, _req(), rhp, "asha.analyst")
    stages = _stages(job)
    stages[1]["status"] = "running"
    job.status, job.stages_json = "running", json.dumps(stages)
    session.commit()
    assert sweep_interrupted_jobs(factory) == 1
    job = _job(factory, job.id)
    assert job.status == "interrupted"
    st = {s["name"]: s for s in _stages(job)}["parse"]
    assert st["status"] == "failed" and st["detail"] == "interrupted by an API restart"


def test_confidential_documents_never_reach_a_non_local_model(session, factory, cfg, rhp):
    seen = []

    def answer(system, prompt, schema):
        seen.append(prompt)
        return {"items": []}

    job = create_job(session, cfg, _req(provider="gemini"), rhp, "asha.analyst")
    run_job(factory, cfg, job.id, provider=FakeProvider(answer, local=False))
    assert seen, "the public RHP should still be read"
    assert not any("Investment policy extract" in p or "Single issuer" in p for p in seen)
    assert _job(factory, job.id).status == "succeeded"


def test_a_case_without_an_answer_key_is_scored_as_info(session, factory, cfg, rhp):
    job = create_job(session, cfg, _req(), rhp, "asha.analyst")
    run_job(factory, cfg, job.id, provider=FakeProvider(_empty))
    card = json.loads((cfg.storage_dir / "eval" / "scorecard.json").read_text(encoding="utf-8"))
    items = {i["id"]: i for i in card["cases"]["acme"]["items"]}
    assert items["extraction"]["status"] == "info"
    assert items["extraction"]["value"] == "no answer key"


def test_a_fetched_prospectus_keeps_its_link(cfg, factory, rhp):
    source = {"requested_url": "https://www.sebi.gov.in/x", "final_url": "https://www.sebi.gov.in/x.pdf",
              "bytes": 10, "sha256": "ab" * 32, "fetched_at": "2026-12-18T00:00:00+00:00"}  # fmt: skip
    with factory() as s:
        job = create_job(s, cfg, _req(), rhp, "asha.analyst", rhp_source=source)
        jid = job.id
    run_job(factory, cfg, jid, provider=FakeProvider(_empty))
    with factory() as s:
        doc = s.scalars(select(Document).where(Document.doc_type == "rhp")).one()
        assert doc.source_url == "https://www.sebi.gov.in/x.pdf"
        created = s.scalars(select(AuditEvent).where(AuditEvent.action == "pipeline.job_created")).one()
        assert "https://www.sebi.gov.in/x.pdf" in created.after_json


def test_a_slug_with_an_earlier_job_conflicts(session, cfg, rhp, factory):
    """A run that failed before registering leaves files but no case row; a new run with the same
    slug must not overwrite them (retry the old job instead)."""
    job = create_job(session, cfg, _req(), rhp, "asha.analyst")
    with factory() as s:
        s.get(PipelineJob, job.id).status = "failed"
        s.commit()
    session.expire_all()
    with pytest.raises(JobConflict, match="already has a pipeline run"):
        create_job(session, cfg, _req(), rhp, "asha.analyst")


def test_failure_details_do_not_show_server_paths(cfg, factory, rhp, monkeypatch):
    from saakshya.pipeline import new_ipo

    def boom(*_a, **_k):
        raise RuntimeError(r"could not open C:\srv\saakshya\storage\cases\acme\rhp.pdf or /srv/app/x/y.pdf")
    monkeypatch.setitem(new_ipo._STAGE_FNS, "parse", boom)
    with factory() as s:
        jid = create_job(s, cfg, _req(), rhp, "asha.analyst").id
    run_job(factory, cfg, jid, provider=FakeProvider(_empty))
    detail = next(st for st in _stages(_job(factory, jid)) if st["name"] == "parse")["detail"]
    assert "rhp.pdf" in detail and "y.pdf" in detail
    assert "srv" not in detail and "storage" not in detail


def test_two_starts_at_once_make_one_job(cfg, factory, rhp, monkeypatch):
    import threading
    import time

    from saakshya.pipeline import new_ipo

    real = new_ipo.save_deterministic

    def slow(*a, **k):
        time.sleep(0.5)
        return real(*a, **k)
    monkeypatch.setattr(new_ipo, "save_deterministic", slow)
    results = []

    def go():
        with factory() as s:
            try:
                results.append(create_job(s, cfg, _req(), rhp, "asha.analyst").id)
            except JobConflict as exc:
                results.append(str(exc))
            except Exception as exc:  # noqa: BLE001 - any other failure is the bug being pinned
                results.append(repr(exc))
    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 2 and sum(isinstance(r, int) for r in results) == 1, results
    assert any(isinstance(r, str) and "in progress" in r for r in results), results
