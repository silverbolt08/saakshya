import pymupdf as fitz
import pytest
from docx import Document as Docx

from saakshya.output_map import NOTE_SECTIONS
from saakshya.render.narrative import FALLBACK_TEXT, NarrativeResult, NarrativeSentence
from saakshya.render.note import Note, build_note, write_docx, write_pdf
from saakshya.render.style import BANNER
from saakshya.render.working import Lookups
from tests.test_policy_engine import CATALOG
from tests.test_working import OMAP, SPECS, analysis

SECTIONS = {s.name: s for s in OMAP.note_sections}
LK = Lookups({1: "RHP"}, {1: "rhp.pdf"}, {})
PAT = "{{field:financial.revenue_from_operations@FY2026}}"


def narratives():
    s = NarrativeSentence(
        f"Revenue for FY2026 stood at {PAT}.",
        ["field:financial.revenue_from_operations@FY2026"],
        [94],
    )
    bad = NarrativeSentence("Margin was {{metric:no_such_metric}}.", [], [])
    fb = NarrativeSentence(
        FALLBACK_TEXT + "\n- Revenue: {{field:financial.revenue_from_operations@FY2026}}", [], []
    )
    return {
        "Executive Summary": NarrativeResult(SECTIONS["Executive Summary"], [s, bad], "ok", 1),
        "Financial Analysis": NarrativeResult(SECTIONS["Financial Analysis"], [fb], "fallback", 3),
    }


def make(a=None, synthetic=True, **kw):
    return build_note(
        a or analysis(), OMAP, narratives(), version=2, synthetic=synthetic,
        case_name="Tonbo Imaging", lookups=LK, catalog=CATALOG, specs=SPECS, **kw,
    )  # fmt: skip


def lines(note, name):
    return next(s for s in note.sections if s.name == name).lines


def test_ten_sections_in_order():
    n = make()
    assert [s.name for s in n.sections] == NOTE_SECTIONS
    assert n.version == 2 and n.analysis_id == "a1" and n.synthetic


def test_every_line_tagged():
    n = make()
    for s in n.sections:
        for ln in s.lines:
            assert ln.tag in {"EXTRACTED", "CALCULATED", "AI_NARRATIVE", "IC"}, (s.name, ln)
    tags = {ln.tag for s in n.sections for ln in s.lines}
    assert {"EXTRACTED", "CALCULATED", "AI_NARRATIVE", "IC"} <= tags


def test_recommendation_has_no_system_conclusion():
    n = make()
    rec = lines(n, "Recommendation")
    assert rec and all(ln.tag == "IC" for ln in rec)
    for s in n.sections:
        text = " ".join(ln.text.lower() for ln in s.lines)
        assert "invest in" not in text and "recommend subscribing" not in text
    ex = [ln for ln in lines(n, "Executive Summary") if "Policy screen" in ln.text]
    assert len(ex) == 1 and ex[0].tag == "CALCULATED"
    assert ex[0].text == f"Policy screen: {n.conclusion_line.split(': ')[1].split(' ')[0]} (provisional \u2013 rules not signed off)"
    assert n.conclusion_line == ex[0].text


def test_field_line_citation_and_periods():
    n = make()
    ln = next(
        x for x in lines(n, "Financial Analysis") if x.label == "Revenue from operations"
        and x.tag == "EXTRACTED"
    )
    assert "FY2024" in ln.text and "FY2026" in ln.text and " \u00b7 " in ln.text
    assert any(c.startswith("RHP p.") for c in ln.citations)


def test_metric_line_citation_is_calculation():
    n = make()
    ms = [x for x in lines(n, "Financial Analysis") if x.tag == "CALCULATED"]
    assert ms and all(c.startswith("Saakshya calculation (") for x in ms for c in x.citations)


def test_placeholder_fill_and_missing():
    n = make()
    ex = lines(n, "Executive Summary")
    filled = next(x for x in ex if x.text.startswith("Revenue for FY2026"))
    assert "{{" not in filled.text and "500" in filled.text and not filled.exception
    assert "RHP p.94" in filled.citations
    bad = next(x for x in ex if x.text.startswith("Margin was"))
    assert "[not available]" in bad.text and bad.exception
    assert next(s for s in n.sections if s.name == "Financial Analysis").narrative_status == "fallback"
    fa = lines(n, "Financial Analysis")
    notice = next(x for x in fa if FALLBACK_TEXT in x.text)
    assert notice.tag == "AI_NARRATIVE"
    assert not any("{{" in x.text for s in n.sections for x in s.lines)


def test_review_fact_is_marked():
    from dataclasses import replace

    a = analysis()
    a.facts = [
        replace(f, status="REVIEW")
        if (f.field_id, f.period) == ("financial.revenue_from_operations", "FY2026") else f
        for f in a.facts
    ]  # fmt: skip
    n = make(a)
    filled = next(x for x in lines(n, "Executive Summary") if x.text.startswith("Revenue for FY2026"))
    assert "(under review)" in filled.text and filled.exception


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("note")
    n = make()
    write_docx(n, d / "n.docx")
    write_pdf(n, d / "n.pdf")
    return n, d


def test_docx_roundtrip(files):
    _n, d = files
    doc = Docx(str(d / "n.docx"))
    heads = [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
    assert heads == NOTE_SECTIONS
    texts = [p.text for p in doc.paragraphs]
    assert any(t.startswith("[EXTRACTED]") for t in texts)
    assert any(t.startswith("[AI NARRATIVE]") for t in texts)
    assert any(t.startswith("[IC TO FILL]") for t in texts)
    footer = " ".join(p.text for p in doc.sections[0].footer.paragraphs)
    assert BANNER in footer
    header = " ".join(p.text for p in doc.sections[0].header.paragraphs)
    assert "Draft v2" in header and "a1" in header and "IST" in header


def test_pdf_text_has_banner_and_tags(files):
    _n, d = files
    pdf = fitz.open(d / "n.pdf")
    assert len(pdf) >= 2
    for page in pdf:
        assert BANNER in page.get_text()
    full = "".join(p.get_text() for p in pdf)
    assert "[CALCULATED]" in full and "[EXTRACTED]" in full and "Sources" in full
    assert "Draft v2" in full


def test_no_banner_when_not_synthetic(tmp_path):
    n = make(synthetic=False)
    write_pdf(n, tmp_path / "n.pdf")
    assert BANNER not in "".join(p.get_text() for p in fitz.open(tmp_path / "n.pdf"))


def test_pdf_currency_glyph_or_inr(files):
    _n, d = files
    full = "".join(p.get_text() for p in fitz.open(d / "n.pdf"))
    assert "\u20b9" in full or "INR" in full
    assert "\u25a1" not in full and "?" not in full


def test_pdf_without_font_uses_inr(tmp_path):
    n = make()
    write_pdf(n, tmp_path / "n.pdf", font_path="C:/no/such/font.ttf")
    full = "".join(p.get_text() for p in fitz.open(tmp_path / "n.pdf"))
    assert "\u25a1" not in full and ("\u20b9" in full or "INR" in full)


def test_note_is_a_note():
    assert isinstance(make(), Note)


def test_percent_metric_shows_unit_and_fallback_bullets_are_not_repeated():
    n = make()
    m = next(x for x in lines(n, "Financial Analysis") if x.label == "EBITDA margin")
    assert "%" in m.text
    ids = "\n".join(
        f"- {lab}: {{{{field:financial.pat@{p}}}}}" for lab, p in [("PAT", "FY2024"), ("PAT", "FY2025"), ("PAT", "FY2026"), ("PAT", "Q1FY2027")]
    )  # fmt: skip
    fb = NarrativeResult(
        SECTIONS["Financial Analysis"], [NarrativeSentence(FALLBACK_TEXT + "\n" + ids, [], [])], "fallback", 3
    )  # fmt: skip
    n2 = build_note(analysis(), OMAP, {"Financial Analysis": fb}, version=1, synthetic=False, catalog=CATALOG)
    fa = lines(n2, "Financial Analysis")
    assert next(x for x in fa if FALLBACK_TEXT in x.text).citations == ()
    assert len([x for x in fa if x.label == "PAT"]) == 4  # bullets only ...
    assert not any(x.label == "Profit after tax" for x in fa)  # ... not repeated as a grouped line
