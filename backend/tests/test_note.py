import pymupdf as fitz
import pytest
from docx import Document as Docx

from saakshya.output_map import NOTE_SECTIONS
from saakshya.render.narrative import FALLBACK_TEXT, NarrativeResult, NarrativeSentence
from saakshya.render.note import (
    Note,
    NoteSectionModel,
    _Filler,
    build_note,
    write_docx,
    write_pdf,
)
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
    assert ex[0].text == f"Policy screen: {n.conclusion_line.split(': ')[1].split(' ')[0]}"  # signed rules
    assert n.conclusion_line == ex[0].text
    from dataclasses import replace

    a = analysis()
    unsigned = make(replace(a, policy=replace(a.policy, provisional=True)))
    assert unsigned.conclusion_line.endswith("(provisional \u2013 rules not signed off)")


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


# --- fix round 1 -----------------------------------------------------------------------------


def with_facts(over):
    """analysis() with facts replaced: over maps (field, period) -> dict of Fact changes."""
    from dataclasses import replace

    a = analysis()
    a.facts = [replace(f, **over[(f.field_id, f.period)]) if (f.field_id, f.period) in over else f for f in a.facts]
    return a


REV = "financial.revenue_from_operations"


def bare(a):
    return build_note(a, OMAP, {}, version=1, synthetic=False, catalog=CATALOG, lookups=LK)


def test_multi_period_field_labels_every_part_and_missing_period():
    a = with_facts({(REV, "FY2024"): {"status": "MISSING", "value": None}})
    ln = next(x for x in lines(bare(a), "Financial Analysis") if x.label == "Revenue from operations")
    assert "FY2024 [not available]" in ln.text and "FY2026 " in ln.text and ln.exception
    a = with_facts({(REV, "FY2026"): {"status": "MISSING", "value": None}})
    ln = next(x for x in lines(bare(a), "Financial Analysis") if x.label == "Revenue from operations")
    assert ln.text.startswith("FY2024 ")  # first part labelled even when the others are missing


def test_raw_ids_are_rewritten_to_labels():
    n = make()
    for s in n.sections:
        for ln in s.lines:
            for t in (ln.text, *ln.citations):
                assert "field:" not in t and "metric:" not in t, (s.name, t)
    cites = [c for ln in lines(n, "Financial Analysis") for c in ln.citations if c.startswith("Saakshya")]
    assert any("Revenue from operations" in c for c in cites)
    assert any("(previous period)" in c or "(latest FY)" in c for c in cites)


def test_review_cite_suffix_on_ai_sentence():
    a = with_facts({(REV, "FY2026"): {"status": "REVIEW"}})
    filled = next(x for x in lines(make(a), "Executive Summary") if x.text.startswith("Revenue for FY2026"))
    assert filled.text.endswith("[cites under-review: Revenue from operations (FY2026)]")


def test_control_characters_are_stripped(tmp_path):
    s = NarrativeSentence("Cap\x0bital\x00 plan\x01.", [], [])
    res = NarrativeResult(SECTIONS["Strengths"], [s], "ok", 1)
    n = build_note(analysis(), OMAP, {"Strengths": res}, version=1, synthetic=True, catalog=CATALOG)
    ln = lines(n, "Strengths")[0]
    assert ln.text == "Capital plan."
    write_docx(n, tmp_path / "c.docx")
    write_pdf(n, tmp_path / "c.pdf")
    assert "Capital plan." in "".join(p.text for p in Docx(str(tmp_path / "c.docx")).paragraphs)
    assert "Capital plan." in "".join(p.get_text() for p in fitz.open(tmp_path / "c.pdf")).replace("\n", " ")


def test_truncated_text_is_marked_and_amber():
    from saakshya.analyse.facts import Fact
    from saakshya.domain import Unit

    a = analysis()
    a.facts = [f for f in a.facts if f.field_id != "issuer.business_description"]
    a.facts.append(Fact("issuer.business_description", None, "OK", "x" * 900, Unit.text, document_id=1, page_no=3))
    ln = next(x for x in lines(make(a), "Company & Industry Profile") if x.label == "Business description")
    assert ln.text.endswith("\u2026 (truncated; see source)") and ln.exception


def test_fallback_bullets_cover_missing_periods_too():
    a = with_facts({(REV, "FY2024"): {"status": "MISSING", "value": None}})
    usable = [f for f in a.facts if f.field_id == REV and f.status == "OK"]
    body = "\n".join(f"- Revenue: {{{{field:{REV}@{f.period}}}}}" for f in usable)
    fb = NarrativeResult(
        SECTIONS["Financial Analysis"], [NarrativeSentence(FALLBACK_TEXT + "\n" + body, [], [])], "fallback", 3
    )
    n = build_note(a, OMAP, {"Financial Analysis": fb}, version=1, synthetic=False, catalog=CATALOG)
    assert not any(x.label == "Revenue from operations" for x in lines(n, "Financial Analysis"))


def test_only_sections_with_topics_get_narrative():
    s = NarrativeSentence("Thermal imaging.", [], [3])
    rec = NarrativeResult(SECTIONS["Recommendation"], [s], "ok", 1)
    n = build_note(analysis(), OMAP, {"Recommendation": rec}, version=1, synthetic=True, catalog=CATALOG)
    assert all(x.tag == "IC" for x in lines(n, "Recommendation"))
    assert next(x for x in n.sections if x.name == "Recommendation").narrative_status is None


def test_narrative_page_citation_uses_source_label():
    s = NarrativeSentence("Thermal imaging.", [], [3])
    res = NarrativeResult(SECTIONS["Strengths"], [s], "ok", 1)
    n = build_note(
        analysis(), OMAP, {"Strengths": res}, version=1, synthetic=True, catalog=CATALOG,
        narrative_source="Offer document",
    )  # fmt: skip
    assert lines(n, "Strengths")[0].citations == ("Offer document p.3",)


# --- final review fixes ----------------------------------------------------------------------


def test_negative_amount_sign_before_rupee():
    from saakshya.render.note import show_value

    assert show_value("-17.737", "INR_crore") == "-\u20b917.74 Cr"
    assert show_value("-5", "INR_per_share") == "-\u20b95.00"
    assert show_value("17.737", "INR_crore") == "\u20b917.74 Cr"
    pat = next(x for x in lines(bare(analysis()), "Financial Analysis") if x.label == "Profit after tax")
    assert "Q1FY2027 -\u20b917.74 Cr" in pat.text


def test_confidential_and_threshold_refs_are_humanised():
    n = bare(analysis())
    for s in n.sections:
        for ln in s.lines:
            for t in (ln.text, *ln.citations):
                for raw in ("cme:", "proposal:", "threshold:"):
                    assert raw not in t, (s.name, t)
    cites = [c for ln in lines(n, "Compliance Status") for c in ln.citations]
    assert any("Industry exposure (CME) + Proposed bid" in c for c in cites), cites
    assert any("Policy IP/EQ/5.1.1 threshold" in c for c in cites), cites


def _compliance_note(a):
    from saakshya.render.narrative import draft_narrative

    res = draft_narrative(SECTIONS["Compliance Status"], a, None, None, None, catalog=CATALOG)
    return build_note(a, OMAP, {"Compliance Status": res}, version=1, synthetic=False,
                      catalog=CATALOG, lookups=LK, specs=SPECS)  # fmt: skip


def test_deterministic_compliance_lines_are_not_ai_narrative():
    cs = lines(_compliance_note(analysis()), "Compliance Status")
    assert cs and not any(ln.tag == "AI_NARRATIVE" for ln in cs)
    rating = next(ln for ln in cs if ln.text.startswith("Credit rating"))
    assert rating.tag == "EXTRACTED"


def test_compliance_status_shows_analysed_bid():
    cs = lines(_compliance_note(analysis(bid="10")), "Compliance Status")
    bid = [ln for ln in cs if ln.label and ln.label.startswith("Proposed bid")]
    assert len(bid) == 1
    assert (bid[0].tag, bid[0].label, bid[0].text) == ("CALCULATED", "Proposed bid (as analysed)", "\u20b910.00 Cr")
    assert bid[0].citations == ("analysis input",)
    cs = lines(_compliance_note(analysis(bid=None)), "Compliance Status")
    bid = [ln for ln in cs if ln.label and ln.label.startswith("Proposed bid")]
    assert [(b.label, b.text) for b in bid] == [("Proposed bid", "none analysed")]


def test_recommendation_bid_wording():
    rec = lines(bare(analysis()), "Recommendation")
    assert any(ln.text == "Proposed bid amount: IC to confirm or amend" for ln in rec)


def test_clean_applied_to_names(tmp_path):
    n = build_note(analysis(), OMAP, {}, version=1, synthetic=True, catalog=CATALOG,
                   case_name="Tonbo\x07 Imaging")  # fmt: skip
    n.sections[0] = NoteSectionModel("Strengths\x0b & Risks", n.sections[0].lines)
    assert n.case_name == "Tonbo Imaging" and n.sections[0].name == "Strengths & Risks"
    write_docx(n, tmp_path / "c.docx")
    write_pdf(n, tmp_path / "c.pdf")
    d = Docx(str(tmp_path / "c.docx"))
    dtext = "\n".join(p.text for p in d.paragraphs) + "".join(
        c.text for t in d.tables for r in t.rows for c in r.cells
    )
    ptext = "".join(p.get_text() for p in fitz.open(tmp_path / "c.pdf"))
    for text in (dtext, ptext):
        assert "\x07" not in text and "\x0b" not in text
        assert "Tonbo Imaging" in text.replace("\n", " ")
        assert "Strengths & Risks" in text.replace("\n", " ")


def test_not_applicable_fact_is_grey_text_not_exception(tmp_path):
    from dataclasses import replace

    a = analysis()
    a.facts = [
        replace(f, status="NOT_APPLICABLE", value=None, reasons=("not applicable to ofs_only",))
        if f.field_id == REV else f
        for f in a.facts
    ]  # fmt: skip
    fl = _Filler(a, None, CATALOG, [])
    ln = fl.field_line(f"field:{REV}")
    assert ln.text == "Not applicable \u2013 offer structure is ofs_only"
    assert ln.grey and not ln.exception


def test_note_json_refs_are_parallel_to_citations():
    """Task 10 review: `refs[i]` belongs to `citations[i]`; a citation with no page is null."""
    from saakshya.render.note import note_to_dict

    d = note_to_dict(make())
    all_lines = [ln for s in d["sections"] for ln in s["lines"]]
    for ln in all_lines:
        assert len(ln["refs"]) == len(ln["citations"]), ln
        for cite, ref in zip(ln["citations"], ln["refs"], strict=True):
            if ref is not None:
                assert cite.endswith(f"p.{ref[1]}"), (cite, ref)
    calc = [ln for ln in all_lines if ln["tag"] == "CALCULATED" and ln["citations"]]
    assert calc and all(r is None for ln in calc for r in ln["refs"])
    paged = [ln for ln in all_lines if ln["tag"] == "EXTRACTED" and ln["refs"]]
    assert paged and all(r == [1, int(c.rsplit("p.", 1)[1])] for ln in paged
                         for c, r in zip(ln["citations"], ln["refs"], strict=True))  # fmt: skip
