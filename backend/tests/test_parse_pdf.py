import json
import shutil
from pathlib import Path

import pymupdf
import pytest

from saakshya.db import utc_now
from saakshya.domain import (
    Confidentiality,
    DocType,
    IssueProfile,
    LifecycleStage,
    ParseStatus,
)
from saakshya.ingest.registry import DocumentMeta, register_document
from saakshya.models import AuditEvent, Case
from saakshya.parse.pdf import WordBox, parse_document
from tests.fixtures.pdfs import make_mixed_pdf, make_scanned_pdf, make_text_pdf

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture(autouse=True)
def hierarchy_config(settings):
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO_CONFIG / "source_hierarchy.yaml", settings.config_dir)


@pytest.fixture
def case(session):
    c = Case(
        slug="tonbo",
        issuer_name="Tonbo",
        issue_profile=IssueProfile.mainboard,
        lifecycle_stage=LifecycleStage.pre_anchor,
        as_of=utc_now(),
    )
    session.add(c)
    session.commit()
    return c


def _register(session, settings, case, path):
    meta = DocumentMeta(
        doc_type=DocType.rhp, source_owner="Issuer", confidentiality=Confidentiality.public
    )
    doc = register_document(session, settings, case, path, meta)
    session.commit()
    return doc


class FakeOcr:
    text = "OCR recovered text for the scanned page"
    mean_confidence = 91.5

    def __init__(self):
        self.words = [WordBox(text="OCR", x0=150, y0=300, x1=300, y1=360)]


def test_text_pdf_pages_and_words(session, settings, case, tmp_path):
    pdf = make_text_pdf(
        tmp_path / "t.pdf",
        ["Page one body text " * 5, "Needle-string-42 on page two " * 3, "Third page text " * 5],
    )
    doc = _register(session, settings, case, pdf)
    pages = parse_document(session, settings, doc)
    assert [p.page_no for p in pages] == [1, 2, 3]
    assert "Needle-string-42" in pages[1].text
    words = json.loads(pages[0].words_json)
    assert set(words[0]) == {"text", "x0", "y0", "x1", "y1"}
    assert pages[0].width_pt == pytest.approx(595)
    assert pages[0].is_scanned is False
    assert pages[0].image_path == f"pages/{doc.id}/1.png"
    assert (settings.storage_dir / pages[0].image_path).exists()
    assert doc.parse_status == ParseStatus.parsed
    assert doc.page_count == 3
    ev = [e for e in session.query(AuditEvent).all() if e.action == "parse_completed"]
    assert len(ev) == 1 and ev[0].entity_id == str(doc.id)


def test_scanned_page_detected_without_ocr(session, settings, case, tmp_path):
    pdf = make_scanned_pdf(tmp_path / "s.pdf", ["Scanned page content"])
    doc = _register(session, settings, case, pdf)
    pages = parse_document(session, settings, doc, ocr=None)
    assert len(pages) == 1
    assert pages[0].is_scanned is True
    assert pages[0].text == ""
    assert doc.parse_status == ParseStatus.parsed


def test_mixed_pdf_only_scanned_pages_use_ocr(session, settings, case, tmp_path):
    pdf = make_mixed_pdf(
        tmp_path / "m.pdf", [("Native text page with plenty of characters here " * 3, False), ("x", True)]
    )
    doc = _register(session, settings, case, pdf)
    calls = []

    def ocr(image_path):
        calls.append(image_path)
        return FakeOcr()

    pages = parse_document(session, settings, doc, ocr=ocr)
    assert len(calls) == 1
    assert pages[0].is_scanned is False and pages[0].ocr_confidence is None
    assert "Native text page" in pages[0].text
    assert pages[1].is_scanned is True
    assert pages[1].text == FakeOcr.text
    assert pages[1].ocr_confidence == 91.5
    w = json.loads(pages[1].words_json)[0]
    assert w["x0"] == pytest.approx(150 * 72 / 150)
    assert w["y1"] == pytest.approx(360 * 72 / 150)


def test_corrupt_pdf_marks_failed(session, settings, case, tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4 garbage")
    doc = _register(session, settings, case, bad)
    assert parse_document(session, settings, doc) == []
    assert doc.parse_status == ParseStatus.failed
    assert doc.parse_error
    actions = [e.action for e in session.query(AuditEvent).all()]
    assert "parse_failed" in actions


def test_encrypted_pdf_marks_failed(session, settings, case, tmp_path):
    src = make_text_pdf(tmp_path / "plain.pdf", ["secret " * 20])
    enc = tmp_path / "enc.pdf"
    d = pymupdf.open(str(src))
    d.save(str(enc), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    d.close()
    doc = _register(session, settings, case, enc)
    assert parse_document(session, settings, doc) == []
    assert doc.parse_status == ParseStatus.failed
    assert doc.parse_error


def test_dual_ocr_fills_b_on_scanned_pages_only(session, settings, case, tmp_path):
    pdf = make_mixed_pdf(tmp_path / "m.pdf", [("Typed text page " * 6, False), ("Scanned words", True)])
    doc = _register(session, settings, case, pdf)

    class B:
        text = "engine B text"
        mean_confidence = 77.0
        words = ()

    pages = parse_document(session, settings, doc, ocr=lambda p: FakeOcr(), ocr_b=lambda p: B())
    scanned = [p for p in pages if p.is_scanned]
    text_pages = [p for p in pages if not p.is_scanned]
    assert scanned and text_pages
    assert all(p.text == FakeOcr.text and p.ocr_b_text == "engine B text" for p in scanned)
    assert all(p.ocr_b_confidence == 77.0 for p in scanned)
    assert all(p.ocr_b_text == "" and p.ocr_b_confidence is None for p in text_pages)


def test_ocr_b_failure_does_not_fail_document(session, settings, case, tmp_path):
    pdf = make_mixed_pdf(tmp_path / "f.pdf", [("Typed text page " * 6, False), ("Scanned words", True)])
    doc = _register(session, settings, case, pdf)

    def boom(_p):
        raise RuntimeError("engine B unavailable")

    pages = parse_document(session, settings, doc, ocr=lambda p: FakeOcr(), ocr_b=boom)
    assert len(pages) == 2
    scanned = pages[1]
    assert scanned.text == FakeOcr.text
    assert scanned.ocr_b_text == "" and scanned.ocr_b_confidence is None
