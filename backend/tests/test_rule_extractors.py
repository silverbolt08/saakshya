import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from saakshya.catalog import load_field_catalog
from saakshya.db import make_engine, make_session_factory, utc_now
from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage, ParseStatus
from saakshya.extract.rules import (
    RULE_EXTRACTORS,
    capital_structure,
    offer_dates,
    restated_summary,
    the_offer,
)
from saakshya.models import Case, Document, Page, SectionSpan
from saakshya.verify.gates import quote_on_page, value_in_quote
from tests.fixtures.tables import make_page, right

ROOT = Path(__file__).resolve().parents[2]
CATALOG = load_field_catalog(
    ROOT / "config" / "field_catalog.yaml", ROOT / "config" / "rhp_sections.yaml"
)


def _lines(lines: list[str], x: float = 50, y0: float = 60, step: float = 14):
    return make_page([(x, y0 + i * step, s) for i, s in enumerate(lines)])


@pytest.fixture
def case(session):
    c = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
             lifecycle_stage=LifecycleStage.post_anchor, as_of=utc_now())  # fmt: skip
    session.add(c)
    session.commit()
    return c


def _doc(session, case, pages, spans=(), doc_type=DocType.rhp):
    """pages: list of (words, text); spans: (section_key, start, end)."""
    d = Document(
        case_id=case.id, doc_type=doc_type, file_name="rhp.pdf", source_owner="x",
        confidentiality=Confidentiality.public, sha256="0" * 64, storage_path="p",
        parse_status=ParseStatus.parsed,
    )  # fmt: skip
    session.add(d)
    session.flush()
    for i, (words, text) in enumerate(pages, 1):
        session.add(Page(document_id=d.id, page_no=i, width_pt=612, height_pt=792, text=text,
                         words_json=json.dumps([w.model_dump() for w in words])))  # fmt: skip
    for key, a, b in spans:
        session.add(SectionSpan(document_id=d.id, section_key=key, title_as_found=key,
                                start_page=a, end_page=b, method="toc"))  # fmt: skip
    session.commit()
    return d


def _check_evidence(session, cands):
    """Every candidate: found, from a rule, and passes gates 1-2 against its page."""
    for c in cands:
        page = session.scalar(
            select(Page).where(Page.document_id == c.document_id, Page.page_no == c.page_no)
        )
        assert c.status == "found" and c.extractor.startswith("rule:")
        assert quote_on_page(c.quote, page.text), c.quote
        spec = CATALOG.get(c.field_id)
        assert value_in_quote(c.value, spec.unit, c.quote, c.scale), (c.field_id, c.value, c.quote)


def _by(cands):
    return {(c.field_id, c.period): c for c in cands}


_OFFER = [
    "THE OFFER",
    "The following table summarises details of the Offer:",
    "Offer(1)(2) The Offer comprises:",
    "Offer for Sale (2) Up to 12,174,046 Equity Shares of face value of Rs. 2 each,",
    "aggregating to Rs. [*] million which includes:",
    "Employee Reservation Portion(6) Up to 14,000 Equity Shares of face value of Rs. 2 each,",
    "Net Offer Up to [*] Equity Shares of face value of Rs. 2 each",
]


def test_the_offer(session, case):
    structure = [
        "OFFER STRUCTURE",
        "The Offer is of up to 12,174,046 Equity Shares of face value of Rs. 2 each, for cash",
    ]
    d = _doc(session, case, [_lines(_OFFER), _lines(structure)],
             [("the_offer", 1, 1), ("offer_structure", 2, 2)])  # fmt: skip
    cands = the_offer(session, case.id, d, catalog=CATALOG)
    _check_evidence(session, cands)
    got = {(c.field_id, c.page_no): c.value for c in cands}
    assert got[("issue.ofs_shares", 1)] == "12174046"
    assert got[("issue.employee_reservation", 1)] == "14000"
    assert got[("issue.face_value", 1)] == "2"
    assert got[("issue.total_issue_shares", 2)] == "12174046"
    # pure offer for sale: the Offer table itself also gives the total
    assert got[("issue.total_issue_shares", 1)] == "12174046"
    assert all(c.extractor == "rule:the_offer" for c in cands)


def test_the_offer_with_fresh_issue_does_not_derive_total(session, case):
    lines = [
        *_OFFER[:3],
        "Fresh Issue Up to 1,000,000 Equity Shares of face value of Rs. 2 each",
        *_OFFER[3:],
    ]
    d = _doc(session, case, [_lines(lines)], [("the_offer", 1, 1)])
    cands = the_offer(session, case.id, d, catalog=CATALOG)
    assert "issue.total_issue_shares" not in {c.field_id for c in cands}
    assert _by(cands)[("issue.ofs_shares", None)].value == "12174046"


def test_the_offer_fresh_issue_elsewhere_in_the_document_blocks_the_derived_total(session, case):
    elsewhere = _lines(
        [
            "OBJECTS OF THE OFFER",
            "The Offer comprises a Fresh Issue of up to 1,000,000 Equity Shares",
        ]
    )
    d = _doc(session, case, [_lines(_OFFER), elsewhere], [("the_offer", 1, 1)])
    cands = the_offer(session, case.id, d, catalog=CATALOG)
    assert "issue.total_issue_shares" not in {c.field_id for c in cands}
    assert _by(cands)[("issue.ofs_shares", None)].value == "12174046"


def test_the_offer_ignores_per_shareholder_sentences(session, case):
    lines = [
        "THE OFFER",
        "Offer for Sale of up to 6,000,000 Equity Shares by Ankit Kumar, a Promoter Selling Shareholder",
        "Employee Reservation Portion of up to 500 Equity Shares by our Employees",
    ]
    d = _doc(session, case, [_lines(lines)], [("the_offer", 1, 1)])
    ids = {c.field_id for c in the_offer(session, case.id, d, catalog=CATALOG)}
    assert "issue.ofs_shares" not in ids
    assert "issue.employee_reservation" not in ids


def test_the_offer_conflicting_face_values_emit_nothing(session, case):
    lines = [*_OFFER, "Up to [*] Equity Shares of face value of Rs. 10 each"]
    d = _doc(session, case, [_lines(lines)], [("the_offer", 1, 1)])
    cands = the_offer(session, case.id, d, catalog=CATALOG)
    assert "issue.face_value" not in {c.field_id for c in cands}


_CAPITAL = [
    "CAPITAL STRUCTURE",
    "(in Rs., except share data)",
    "B) ISSUED, SUBSCRIBED AND PAID-UP SHARE CAPITAL BEFORE THE OFFER",
    "1. 57,282,100 Equity Shares of face value of Rs. 2 each 114,564,200.00 -",
    "E) ISSUED, SUBSCRIBED AND PAID-UP SHARE CAPITAL AFTER THE OFFER*",
    "1. 57,282,100 Equity Shares of face value of Rs. 2 each 114,564,200.00 -",
]
_PATTERN = [
    "Our shareholding pattern",
    "(A) Promoters and Promoter Group 4 1,06,42,300 - - 1,06,42,300 18.57 1,06,42,300",
    "(B) Public 167 4,47,35,100 - - 4,47,35,100 78.10 4,47,35,100",
    "Total 172 5,72,82,100 - - 5,72,82,100 100.00 5,72,82,100",
]


def test_capital_structure(session, case):
    d = _doc(session, case, [_lines(_CAPITAL), _lines(_PATTERN)], [("capital_structure", 1, 2)])
    cands = capital_structure(session, case.id, d, catalog=CATALOG)
    _check_evidence(session, cands)
    got = _by(cands)
    assert got[("issue.pre_issue_share_capital", None)].value == "57282100"
    assert got[("issue.post_issue_share_capital", None)].value == "57282100"
    assert Decimal(got[("issue.pre_issue_share_capital_value", None)].value) == Decimal("11.45642")
    assert Decimal(got[("issue.post_issue_share_capital_value", None)].value) == Decimal("11.45642")
    assert got[("issuer.promoter_group_holding_pre_issue", None)].value == "18.57"
    assert got[("issuer.promoter_group_holding_pre_issue", None)].page_no == 2


def test_capital_structure_cross_checks_fail_closed(session, case):
    bad_cap = [s.replace("114,564,200.00", "114,564,000.00") for s in _CAPITAL]
    bad_pattern = [s.replace("18.57", "21.57") for s in _PATTERN]
    d = _doc(session, case, [_lines(bad_cap), _lines(bad_pattern)], [("capital_structure", 1, 2)])
    cands = capital_structure(session, case.id, d, catalog=CATALOG)
    ids = {c.field_id for c in cands}
    # shares are still read; the amount that does not equal shares x face value is not
    assert "issue.pre_issue_share_capital" in ids
    assert "issue.pre_issue_share_capital_value" not in ids
    assert "issuer.promoter_group_holding_pre_issue" not in ids


_X = [350, 420, 490, 560]


def _hdr(y, texts):
    return [(right(x1, t), y, t) for x1, t in zip(_X, texts, strict=True) if t]


def _statement(
    title, rows, unit="(All amounts are in Million of Indian Rupees, unless otherwise stated)"
):
    items = [(60, 50, title), (60, 64, unit)]
    items += _hdr(110, ["For the three", "For the year", "For the year", "For the year"])
    items += _hdr(120, ["months ended", "ended", "ended", "ended"])
    items += _hdr(130, ["June 30, 2026", "March 31, 2026", "March 31, 2025", "March 31, 2024"])
    y = 150
    for label, vals in rows:
        items.append((60, y, label))
        items += [(right(x1, v), y, v) for x1, v in zip(_X, vals, strict=True)]
        y += 14
    return make_page(items)


_PL = _statement("RESTATED CONSOLIDATED STATEMENT OF PROFIT AND LOSS", [
    ("Revenue from Operations", ["360.08", "3,626.48", "4,690.80", "4,281.89"]),
    ("Finance Costs", ["36.36", "106.16", "177.42", "76.81"]),
    ("Restated Profit / (Loss) for the period / year, net of tax", ["(177.37)", "508.80", "727.57", "685.43"]),
    ("Basic Earnings per share of Face Value of Rs. 2 each", ["(3.20)", "9.19", "13.38", "62.61"]),
])  # fmt: skip
_CF = _statement("RESTATED CONSOLIDATED STATEMENT OF CASH FLOWS", [
    ("Finance costs", ["23.89", "43.66", "125.61", "53.96"]),
    ("Net Cash from Operating Activities (A)", ["(146.83)", "(632.16)", "(1,361.19)", "783.33"]),
])  # fmt: skip
_RATIOS = _statement("ACCOUNTING RATIOS", [
    ("Return on Net Worth (%)", ["(3.25)", "9.75", "20.20", "52.72"]),
    ("Net Worth (in Rs. million)", ["5,385.37", "5,531.59", "4,901.38", "2,301.30"]),
    ("EBITDA %", ["(36.21)", "28.85", "29.65", "26.23"]),
    ("Revenue from operations", ["360.08", "3,626.48", "4,690.80", "9,999.99"]),
], unit="")  # fmt: skip


def test_restated_summary(session, case):
    d = _doc(session, case, [_PL, _CF, _RATIOS],
             [("restated_financial_information", 1, 2), ("other_financial_information", 3, 3)])  # fmt: skip
    cands = restated_summary(session, case.id, d, catalog=CATALOG)
    _check_evidence(session, cands)
    got = _by(cands)
    rev = got[("financial.revenue_from_operations", "FY2026")]
    assert (rev.value, rev.scale, rev.page_no, rev.unit.value) == (
        "362.648",
        "million",
        1,
        "INR_crore",
    )
    assert rev.quote.startswith("Revenue from Operations") and rev.quote.endswith("3,626.48")
    assert rev.row_label == "Revenue from Operations"
    assert rev.extractor == "rule:restated_summary"
    assert got[("financial.pat", "Q1FY2027")].value == "-17.737"
    assert got[("financial.eps_basic", "Q1FY2027")].value == "-3.2"
    assert got[("financial.eps_basic", "FY2024")].scale == "none"
    # the cash-flow "Finance costs" adjustment is not the P&L finance cost
    fin = [c for c in cands if c.field_id == "financial.finance_costs"]
    assert {c.page_no for c in fin} == {1}
    assert got[("financial.cash_from_operations", "FY2025")].value == "-136.119"
    assert got[("financial.cash_from_operations", "FY2025")].page_no == 2
    # row-level unit beats a page without one; percent rows are scale none
    assert got[("financial.net_worth", "FY2024")].value == "230.13"
    assert got[("financial.ronw", "FY2025")].value == "20.2"
    # "EBITDA %" is a margin row: never read as the EBITDA amount
    assert "financial.ebitda" not in {c.field_id for c in cands}


def test_restated_summary_sets_basis_from_the_column(session, case):
    items = [(60, 50, "RESTATED STATEMENT OF PROFIT AND LOSS"), (60, 64, "(Rs. in million)")]
    items += _hdr(100, ["Consolidated", "Consolidated", "Consolidated", "Standalone"])
    items += _hdr(110, ["For the three", "For the year", "For the year", "For the year"])
    items += _hdr(120, ["months ended", "ended", "ended", "ended"])
    items += _hdr(130, ["June 30, 2026", "March 31, 2026", "March 31, 2025", "March 31, 2024"])
    items += [(60, 150, "Total Income")]
    vals = ["373.24", "3,699.39", "4,743.90", "4,318.96"]
    items += [(right(x1, v), 150, v) for x1, v in zip(_X, vals, strict=True)]
    d = _doc(session, case, [make_page(items)], [("restated_financial_information", 1, 1)])
    cands = restated_summary(session, case.id, d, catalog=CATALOG)
    got = {c.period: (c.value, c.basis) for c in cands if c.field_id == "financial.total_income"}
    assert got == {
        "Q1FY2027": ("37.324", "consolidated"), "FY2026": ("369.939", "consolidated"),
        "FY2025": ("474.39", "consolidated"), "FY2024": ("431.896", "standalone"),
    }  # fmt: skip
    # statements without a basis line leave it unset
    d2 = _doc(session, case, [_PL], [("restated_financial_information", 1, 1)])
    assert {c.basis for c in restated_summary(session, case.id, d2, catalog=CATALOG)} == {None}


def test_restated_summary_drops_conflicting_values(session, case):
    other = _statement("RESTATED CONSOLIDATED STATEMENT OF PROFIT AND LOSS", [
        ("Revenue from Operations", ["360.08", "3,626.48", "4,690.80", "4,281.00"]),
    ])  # fmt: skip
    d = _doc(session, case, [_PL, other], [("restated_financial_information", 1, 2)])
    cands = restated_summary(session, case.id, d, catalog=CATALOG)
    rev = {
        (c.period, c.page_no) for c in cands if c.field_id == "financial.revenue_from_operations"
    }
    assert ("FY2026", 1) in rev and ("FY2026", 2) in rev  # agreeing pages both kept
    assert not any(p == "FY2024" for p, _ in rev)  # 4,281.89 vs 4,281.00: emit nothing


def test_restated_summary_needs_a_scale_for_amounts(session, case):
    page = _statement("RESTATED CONSOLIDATED STATEMENT OF PROFIT AND LOSS", [
        ("Revenue from Operations", ["360.08", "3,626.48", "4,690.80", "4,281.89"]),
        ("Basic Earnings per share of Face Value of Rs. 2 each", ["(3.20)", "9.19", "13.38", "62.61"]),
    ], unit="")  # fmt: skip
    d = _doc(session, case, [page], [("restated_financial_information", 1, 1)])
    ids = {c.field_id for c in restated_summary(session, case.id, d, catalog=CATALOG)}
    assert ids == {"financial.eps_basic"}


_DATES = [
    "Bid/ Offer Period",
    "BID/ OFFER OPENS ON(1) Thursday, October 15, 2026",
    "BID/ OFFER CLOSES ON(2)(3) Monday, October 19, 2026",
    "1. The Anchor Investor Bidding Date will be one Working Day prior to the Bid/Offer Opening",
    "Date, i.e., Wednesday, October 14, 2026.",
    "Finalisation of Basis of Allotment with the Designated Stock Exchange On or about",
    "Wednesday, October 21, 2026",
    "Commencement of trading of the Equity Shares on the Stock Exchanges On or about Friday,",
    "October 23, 2026",
]


def test_offer_dates(session, case):
    cover = _lines(["ANCHOR INVESTOR BIDDING DATE Wednesday, October 14, 2026",
                    "BID/OFFER OPENS ON Thursday, October 15, 2026"])  # fmt: skip
    d = _doc(session, case, [cover, _lines(_DATES)])
    cands = offer_dates(session, case.id, d, catalog=CATALOG)
    _check_evidence(session, cands)
    got = {(c.field_id, c.page_no): c.value for c in cands}
    assert got == {
        ("issue.anchor_bid_date", 1): "2026-10-14",
        ("issue.bid_open_date", 1): "2026-10-15",
        ("issue.bid_open_date", 2): "2026-10-15",
        ("issue.bid_close_date", 2): "2026-10-19",
        ("issue.anchor_bid_date", 2): "2026-10-14",
        ("issue.allotment_date", 2): "2026-10-21",
        ("issue.listing_date", 2): "2026-10-23",
    }


def test_offer_dates_issue_wording(session, case):
    # a fresh-issue-only (SME) RHP says "Bid / Issue", sometimes with a colon
    cover = _lines(["BID / ISSUE OPENS ON: Friday, December 11, 2026",
                    "BID/ISSUE CLOSES ON Tuesday, December 15, 2026"])  # fmt: skip
    d = _doc(session, case, [cover])
    got = {c.field_id: c.value for c in offer_dates(session, case.id, d, catalog=CATALOG)}
    assert got == {"issue.bid_open_date": "2026-12-11", "issue.bid_close_date": "2026-12-15"}


def test_the_offer_face_value_with_slash_dash(session, case):
    lines = ["THE ISSUE", "Up to 40,49,600 Equity shares of face value of Rs. 10/- each fully paid"]
    d = _doc(session, case, [_lines(lines)], [("the_offer", 1, 1)])
    cands = the_offer(session, case.id, d, catalog=CATALOG)
    assert _by(cands)[("issue.face_value", None)].value == "10"


def test_offer_dates_wrong_weekday_or_conflict_emit_nothing(session, case):
    lines = [s.replace("Friday,", "Monday,") for s in _DATES]
    other = _lines(["BID/OFFER CLOSES ON Tuesday, October 20, 2026"])
    d = _doc(session, case, [_lines(lines), other])
    ids = {c.field_id for c in offer_dates(session, case.id, d, catalog=CATALOG)}
    assert "issue.listing_date" not in ids  # October 23, 2026 is a Friday
    assert "issue.bid_close_date" not in ids  # two different closing dates
    assert "issue.bid_open_date" in ids


def test_non_rhp_documents_are_skipped(session, case):
    d = _doc(
        session, case, [_lines(_OFFER)], [("the_offer", 1, 1)], doc_type=DocType.market_snapshot
    )
    for fn in RULE_EXTRACTORS.values():
        assert fn(session, case.id, d, catalog=CATALOG) == []


def test_registry():
    assert set(RULE_EXTRACTORS) == {
        "the_offer",
        "capital_structure",
        "restated_summary",
        "offer_dates",
        "price_range",
    }


# --- real data ---------------------------------------------------------------------------

_DB = ROOT / "storage" / "saakshya.db"


def _real_session(tmp_path):
    if not _DB.is_file():
        pytest.skip("storage/ not seeded")
    # Work on a copy so the real DB is never opened (extractors return unsaved candidates).
    copy = tmp_path / "tonbo.db"
    shutil.copyfile(_DB, copy)
    engine = make_engine(f"sqlite:///{copy.as_posix()}")
    s = make_session_factory(engine)()
    case_row = s.scalar(select(Case).where(Case.slug == "tonbo"))
    rhp = case_row and s.scalar(
        select(Document).where(
            Document.case_id == case_row.id,
            Document.doc_type == DocType.rhp,
            Document.parse_status == ParseStatus.parsed,
        )
    )
    if rhp is None:
        s.close()
        engine.dispose()
        pytest.skip("tonbo RHP not seeded")
    return engine, s, case_row, rhp


def test_real_tonbo_rule_candidates_match_gold(tmp_path):
    from saakshya.groundtruth import load_ground_truth

    engine, s, case_row, rhp = _real_session(tmp_path)
    try:
        gold = {
            (e.field_id, e.period): e
            for e in load_ground_truth(
                ROOT / "data" / "cases" / "tonbo" / "ground_truth.yaml"
            ).entries
        }
        cands = [
            c for fn in RULE_EXTRACTORS.values() for c in fn(s, case_row.id, rhp, catalog=CATALOG)
        ]
        _check_evidence(s, cands)
        matched, mismatched, no_gold, against_status = set(), [], [], []
        for c in cands:
            g = gold.get((c.field_id, c.period))
            if g is None:
                no_gold.append((c.field_id, c.period, c.value, c.page_no))
                continue
            if g.expected_status != "found":  # not_applicable or missing in the gold set
                against_status.append((c.field_id, c.period, c.value, c.page_no, g.expected_status))
                continue
            spec = CATALOG.get(c.field_id)
            same = (
                (Decimal(c.value) == Decimal(g.value))
                if spec.unit.value not in ("date", "text")
                else c.value == g.value
            )
            if same:
                matched.add((c.field_id, c.period))
            else:
                mismatched.append((c.field_id, c.period, c.value, g.value, c.page_no))
        print(
            f"\nrule candidates: {len(cands)}; gold entries matched: {len(matched)}; mismatches: {mismatched}"
        )
        assert mismatched == []
        assert against_status == []
        # Every rule candidate must be checkable against the gold set (allowlist: empty).
        assert no_gold == []
        assert len(matched) >= 80
    finally:
        s.close()
        engine.dispose()


def test_restated_summary_reads_numbered_rows_and_a_face_value_note(session, case):
    """Shaped like the Mehta Hitech RHP (pp.99, 416): list markers before row names, the EPS
    row's "(Face value INR 10 per share)" beside the page's unit, and "Profit for the
    period/year" as the profit row."""
    page = _statement("Restated Consolidated Statement of Profit and Loss", [
        ("I. Revenue from Operations", ["867.92", "3,291.45", "2,561.18", "1,950.30"]),
        ("(a) Finance Cost", ["7.71", "32.25", "41.34", "30.60"]),
        ("Profit for the period/year", ["43.16", "119.78", "185.29", "66.14"]),
        ("Basic EPS (Face value INR 10 per share)", ["1.10", "3.05", "4.72", "1.68"]),
    ], unit="(All amount in Rs. millions, unless otherwise stated)")  # fmt: skip
    d = _doc(session, case, [page], [("restated_financial_information", 1, 1)])
    got = _by(restated_summary(session, case.id, d, catalog=CATALOG))
    assert got[("financial.revenue_from_operations", "FY2026")].value == "329.145"
    assert got[("financial.finance_costs", "FY2025")].value == "4.134"
    pat = got[("financial.pat", "FY2026")]
    assert (pat.value, pat.row_label) == ("11.978", "Profit for the period/year")


def test_price_range_from_an_exchange_sheet(session, case):
    """NSE's Tonbo security parameters (PREANCHOR/POSTANCHOR_PARAMETERS_TONBO.pdf) state
    "Price Range Rs. 665 to Rs. 700 per Equity Share"."""
    from saakshya.extract.rules import price_range

    sheet = _lines(["Security Parameters - Tonbo Imaging India Limited",
                    "Face Value Rs. 2 per Equity Share",
                    "Price Range Rs. 665 to Rs. 700 per Equity Share",
                    "Discount Rs. 65 per Equity Share offered to Eligible Employees"])  # fmt: skip
    d = _doc(session, case, [sheet], doc_type=DocType.exchange_filing)
    cands = price_range(session, case.id, d, catalog=CATALOG)
    _check_evidence(session, cands)
    got = {c.field_id: c.value for c in cands}
    assert got == {"issue.price_band_lower": "665", "issue.price_band_upper": "700"}
    assert all(c.extractor == "rule:price_range" for c in cands)
    assert "price_range" in RULE_EXTRACTORS


def test_price_range_ignores_the_rhp_placeholder_and_a_reversed_range(session, case):
    from saakshya.extract.rules import price_range

    rhp = _doc(session, case, [_lines(["Price Band: ₹[●] to ₹[●] per Equity Share"])])
    assert price_range(session, case.id, rhp, catalog=CATALOG) == []
    odd = _doc(session, case, [_lines(["Price Range Rs. 700 to Rs. 665 per Equity Share"])],
               doc_type=DocType.exchange_filing)  # fmt: skip
    assert price_range(session, case.id, odd, catalog=CATALOG) == []
