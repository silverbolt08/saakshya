import logging
import shutil
from pathlib import Path

import pytest

from saakshya.db import utc_now
from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage
from saakshya.ingest.registry import DocumentMeta, register_document
from saakshya.models import Case
from saakshya.parse import ocr as ocr_mod
from saakshya.parse.ocr import available_langs, ocr_image
from saakshya.parse.pdf import parse_document
from tests.fixtures.pdfs import make_mixed_pdf, make_scanned_pdf

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"
NIRMALA = Path(r"C:\Windows\Fonts\Nirmala.ttc")


def _langs_or_empty() -> set[str]:
    """Installed Tesseract languages, or empty if Tesseract is missing (never raises)."""
    try:
        return available_langs()
    except Exception:  # noqa: BLE001 - any probe failure means "unavailable"
        return set()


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


def test_ocr_reads_english(session, settings, case, tmp_path):
    pdf = make_scanned_pdf(tmp_path / "s.pdf", ["Price Band: Rs 665 to Rs 700 per Equity Share"])
    doc = _register(session, settings, case, pdf)
    (page,) = parse_document(session, settings, doc, ocr=ocr_image)
    flat = page.text.lower().replace(" ", "")
    assert "665" in flat and "700" in flat
    assert page.ocr_confidence > 60
    import json

    words = json.loads(page.words_json)
    assert words
    for w in words:
        assert 0 <= w["x0"] <= w["x1"] <= page.width_pt
        assert 0 <= w["y0"] <= w["y1"] <= page.height_pt


@pytest.mark.skipif(
    "hin" not in _langs_or_empty() or not NIRMALA.exists(),
    reason="requires Tesseract 'hin' language data (missing) and Nirmala.ttc",
)
def test_ocr_reads_hindi(session, settings, case, tmp_path):
    pdf = make_scanned_pdf(tmp_path / "h.pdf", ["मूल्य दायरा ₹665 से ₹700"], font=str(NIRMALA))
    doc = _register(session, settings, case, pdf)
    (page,) = parse_document(session, settings, doc, ocr=ocr_image)
    assert "665" in page.text
    # Tesseract reads the rendered synthetic page imperfectly (e.g. drops "मूल्य"), so assert
    # that Devanagari was recognised at all, not an exact word.
    assert any("\u0900" <= ch <= "\u097f" for ch in page.text)


def test_mixed_pdf_only_ocrs_scanned_pages(session, settings, case, tmp_path):
    pdf = make_mixed_pdf(
        tmp_path / "m.pdf",
        [
            ("Native text page one with plenty of characters here.", False),
            ("Scanned page two: Price Band Rs 665 to Rs 700", True),
            ("Native text page three with plenty of characters here.", False),
        ],
    )
    doc = _register(session, settings, case, pdf)
    calls = []

    def spy(image_path):
        calls.append(image_path)
        return ocr_image(image_path)

    pages = parse_document(session, settings, doc, ocr=spy)
    assert len(calls) == 1
    assert [p.is_scanned for p in pages] == [False, True, False]
    assert pages[0].ocr_confidence is None
    assert pages[2].ocr_confidence is None
    assert pages[1].ocr_confidence is not None


def test_missing_language_is_dropped_with_one_warning(tmp_path, monkeypatch, caplog):
    seen = {}

    def fake_image_to_data(image, lang, output_type, config=""):
        seen["lang"] = lang
        return {"text": ["Hi"], "conf": ["90"], "left": [1], "top": [2],
                "width": [3], "height": [4]}

    monkeypatch.setattr(ocr_mod, "available_langs", lambda: {"eng"})
    monkeypatch.setattr(ocr_mod.pytesseract, "image_to_data", fake_image_to_data)
    img = tmp_path / "x.png"
    from PIL import Image

    Image.new("RGB", (10, 10), "white").save(img)
    with caplog.at_level(logging.WARNING, logger="saakshya.parse.ocr"):
        res = ocr_image(img, langs="eng+hin")
    assert seen["lang"] == "eng"
    assert res.text == "Hi"
    assert len([r for r in caplog.records if "hin" in r.getMessage()]) == 1


def test_no_requested_language_available_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr_mod, "available_langs", lambda: {"eng"})
    with pytest.raises(RuntimeError, match="hin"):
        ocr_image(tmp_path / "x.png", langs="hin")


def _fake_tesseract(monkeypatch, seen):
    def fake_image_to_data(image, lang, output_type, config=""):
        seen["config"] = config
        return {"text": ["Hi"], "conf": ["90"], "left": [1], "top": [2],
                "width": [3], "height": [4]}

    monkeypatch.setattr(ocr_mod, "available_langs", lambda: {"eng"})
    monkeypatch.setattr(ocr_mod.pytesseract, "image_to_data", fake_image_to_data)


def _blank_png(tmp_path):
    from PIL import Image

    img = tmp_path / "x.png"
    Image.new("RGB", (10, 10), "white").save(img)
    return img


def test_ocr_passes_tessdata_dir_when_set(tmp_path, monkeypatch, settings):
    seen = {}
    _fake_tesseract(monkeypatch, seen)
    tdir = tmp_path / "tessdata"
    monkeypatch.setattr(
        ocr_mod, "get_settings", lambda: settings.model_copy(update={"tessdata_dir": tdir})
    )
    ocr_image(_blank_png(tmp_path), langs="eng")
    assert "--tessdata-dir" in seen["config"] and tdir.as_posix() in seen["config"]


def test_ocr_no_tessdata_config_when_unset(tmp_path, monkeypatch, settings):
    seen = {}
    _fake_tesseract(monkeypatch, seen)
    monkeypatch.setattr(ocr_mod, "get_settings", lambda: settings)
    ocr_image(_blank_png(tmp_path), langs="eng")
    assert "tessdata" not in seen["config"]


def test_available_langs_uses_tessdata_dir(tmp_path, monkeypatch, settings):
    seen = {}

    def fake_get_languages(config=""):
        seen["config"] = config
        return ["eng", "hin"]

    ocr_mod._installed_langs.cache_clear()
    monkeypatch.setattr(ocr_mod.pytesseract, "get_languages", fake_get_languages)
    tdir = tmp_path / "td"
    monkeypatch.setattr(
        ocr_mod, "get_settings", lambda: settings.model_copy(update={"tessdata_dir": tdir})
    )
    try:
        assert available_langs() == {"eng", "hin"}
    finally:
        ocr_mod._installed_langs.cache_clear()
    assert "--tessdata-dir" in seen["config"] and tdir.as_posix() in seen["config"]


def test_tessdata_config_rejects_path_with_space(monkeypatch, settings, tmp_path):
    monkeypatch.setattr(
        ocr_mod,
        "get_settings",
        lambda: settings.model_copy(update={"tessdata_dir": tmp_path / "has space"}),
    )
    with pytest.raises(ValueError, match="space"):
        ocr_mod._tessdata_config()


def test_a_text_layer_of_unmapped_glyph_codes_counts_as_scanned():
    """The Tonbo price-band ads (NSE RATIOS_TONBO.zip) carry a text layer of raw glyph codes
    ('\\x01\\x02\\x03...') with no character map; it must go to OCR like a scan."""
    from saakshya.parse.pdf import looks_scanned

    garbage = "\x01\x02\n\x03\x04\x05\x06\x05\x07\x04\x06\x08 \t\n\x0b\x0c\t\r\r\n" * 4
    assert looks_scanned(garbage)
    assert looks_scanned("   ")
    assert not looks_scanned("Price Band: ₹665 to ₹700 per Equity Share of face value ₹2 each")
    assert not looks_scanned("मूल्य दायरा ₹665 से ₹700 प्रति इक्विटी शेयर, अंकित मूल्य ₹2 प्रत्येक")
