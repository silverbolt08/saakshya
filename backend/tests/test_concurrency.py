"""SQLite write-lock discipline: parsing/OCR must never hold the write lock."""

import shutil
import threading
from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError

from saakshya.db import make_session_factory, utc_now
from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage, ParseStatus
from saakshya.ingest.registry import DocumentMeta, register_document, sha256_file
from saakshya.models import AuditEvent, Case, Document
from saakshya.parse.ocr import OcrResult
from saakshya.pipeline import ingest_job
from tests.fixtures.pdfs import make_scanned_pdf, make_text_pdf

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"
META = DocumentMeta(doc_type=DocType.rhp, source_owner="Issuer", confidentiality=Confidentiality.public)


@pytest.fixture(autouse=True)
def hierarchy_config(settings):
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO_CONFIG / "source_hierarchy.yaml", settings.config_dir)
    shutil.copy(REPO_CONFIG / "rhp_sections.yaml", settings.config_dir)


@pytest.fixture
def factory(engine):
    return make_session_factory(engine)


@pytest.fixture
def case_id(factory):
    with factory() as s:
        c = Case(
            slug="tonbo",
            issuer_name="Tonbo",
            issue_profile=IssueProfile.mainboard,
            lifecycle_stage=LifecycleStage.pre_anchor,
            as_of=utc_now(),
        )
        s.add(c)
        s.commit()
        return c.id


def _register(factory, settings, case_id, path) -> int:
    with factory() as s:
        doc = register_document(s, settings, s.get(Case, case_id), path, META)
        s.commit()
        return doc.id


class GatedOcr:
    """OCR stub that blocks on its first call until released (simulates slow Tesseract)."""

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = 0

    def __call__(self, image_path):
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            assert self.release.wait(timeout=60)
        return OcrResult(text="ocr text", words=[], mean_confidence=90.0)


def _job_thread(factory, settings, doc_id, errors):
    def run():
        try:
            with factory() as s:
                ingest_job.run_ingest_job(s, settings, doc_id)
        except BaseException as exc:  # noqa: BLE001 - surfaced to the test
            errors.append(exc)

    return threading.Thread(target=run, daemon=True)


def test_register_while_another_document_is_ocring(factory, settings, case_id, tmp_path, monkeypatch):
    gate = GatedOcr()
    monkeypatch.setattr(ingest_job, "ocr_image", gate)
    a = _register(factory, settings, case_id, make_scanned_pdf(tmp_path / "a.pdf", ["scan A"]))
    errors: list[BaseException] = []
    t = _job_thread(factory, settings, a, errors)
    t.start()
    try:
        assert gate.started.wait(timeout=30)
        b_path = make_text_pdf(tmp_path / "b.pdf", ["Document B text that is long enough to parse."])
        b = _register(factory, settings, case_id, b_path)  # must not hit 'database is locked'
    finally:
        gate.release.set()
        t.join(timeout=60)
    assert not errors
    with factory() as s:
        assert s.get(Document, a).parse_status == ParseStatus.parsed
        assert s.get(Document, b).parse_status == ParseStatus.pending


def test_two_concurrent_ingest_jobs_both_parse(factory, settings, case_id, tmp_path, monkeypatch):
    gate = GatedOcr()
    monkeypatch.setattr(ingest_job, "ocr_image", gate)
    a = _register(factory, settings, case_id, make_scanned_pdf(tmp_path / "a.pdf", ["scan A"]))
    b = _register(factory, settings, case_id, make_scanned_pdf(tmp_path / "b.pdf", ["scan B"]))
    errors: list[BaseException] = []
    ta = _job_thread(factory, settings, a, errors)
    tb = _job_thread(factory, settings, b, errors)
    ta.start()
    try:
        assert gate.started.wait(timeout=30)
        tb.start()
        tb.join(timeout=6)  # longer than SQLite's default 5 s busy timeout
    finally:
        gate.release.set()
        ta.join(timeout=60)
        tb.join(timeout=60)
    assert not errors
    with factory() as s:
        assert s.get(Document, a).parse_status == ParseStatus.parsed
        assert s.get(Document, b).parse_status == ParseStatus.parsed


def test_record_failure_retries_and_never_raises(factory, settings, case_id, tmp_path, monkeypatch):
    doc_id = _register(factory, settings, case_id, make_text_pdf(tmp_path / "x.pdf", ["x" * 60]))

    def boom(*a, **k):
        raise RuntimeError("parse boom")

    real_append = ingest_job.append_event
    failures = {"n": 0}

    def flaky_append(session, **kw):
        if kw["action"] == "parse_failed" and failures["n"] < 2:
            failures["n"] += 1
            raise OperationalError("INSERT", {}, Exception("database is locked"))
        return real_append(session, **kw)

    monkeypatch.setattr(ingest_job, "parse_document", boom)
    monkeypatch.setattr(ingest_job, "append_event", flaky_append)
    with factory() as s:
        ingest_job.run_ingest_job(s, settings, doc_id)
    with factory() as s:
        doc = s.get(Document, doc_id)
        assert doc.parse_status == ParseStatus.failed and "parse boom" in doc.parse_error
        assert s.query(AuditEvent).filter_by(action="parse_failed").count() == 1


def test_record_failure_gives_up_quietly(factory, settings, case_id, tmp_path, monkeypatch, caplog):
    doc_id = _register(factory, settings, case_id, make_text_pdf(tmp_path / "x.pdf", ["x" * 60]))

    def boom(*a, **k):
        raise RuntimeError("parse boom")

    real_append = ingest_job.append_event

    def always_locked(session, **kw):
        if kw["action"] == "parse_failed":
            raise OperationalError("INSERT", {}, Exception("database is locked"))
        return real_append(session, **kw)

    monkeypatch.setattr(ingest_job, "parse_document", boom)
    monkeypatch.setattr(ingest_job, "append_event", always_locked)
    with factory() as s:
        ingest_job.run_ingest_job(s, settings, doc_id)  # must not raise
    assert any("could not record" in r.getMessage() for r in caplog.records)


def test_corrupt_stored_original_is_replaced(factory, settings, case_id, tmp_path):
    src = make_text_pdf(tmp_path / "a.pdf", ["Original content for checksum."])
    sha = sha256_file(src)
    originals = settings.storage_dir / "originals"
    originals.mkdir(parents=True, exist_ok=True)
    (originals / f"{sha}.pdf").write_bytes(b"truncated garbage")
    _register(factory, settings, case_id, src)
    assert (originals / f"{sha}.pdf").read_bytes() == src.read_bytes()
    assert [p.name for p in originals.iterdir()] == [f"{sha}.pdf"]  # no temp files left
