"""Gates 3-5: right row / period column / unit, arithmetic, independent agreement."""

import json
from pathlib import Path

import pytest

from saakshya.catalog import load_field_catalog
from saakshya.domain import Unit
from saakshya.models import FieldCandidate, Page
from saakshya.verify.gates_345 import (
    GateResult,
    Validator,
    _label_patterns,
    gate3,
    gate4,
    gate5,
    load_validators,
    unknown_fields,
)
from tests.fixtures.tables import make_page, right

ROOT = Path(__file__).resolve().parents[2]
CATALOG = load_field_catalog(
    ROOT / "config" / "field_catalog.yaml", ROOT / "config" / "rhp_sections.yaml"
)
REV = CATALOG.get("financial.revenue_from_operations")
_X = [350, 420, 490, 560]


def _page(words_text, page_no=1, document_id=1, **kw) -> Page:
    words, text = words_text
    return Page(
        document_id=document_id, page_no=page_no, width_pt=612, height_pt=792, text=text,
        words_json=json.dumps([w.model_dump() for w in words]), is_scanned=False,
        ocr_b_text="", ocr_b_confidence=None, **kw,
    )  # fmt: skip


def _hdr(y, texts):
    return [(right(x1, t), y, t) for x1, t in zip(_X, texts, strict=True) if t]


def _statement(title, rows, unit="(Rs. in million)"):
    """Period columns in the order stub, FY2026, FY2025, FY2024."""
    items = [(60, 50, title), (60, 64, unit)] if unit else [(60, 50, title)]
    items += _hdr(110, ["For the three", "For the year", "For the year", "For the year"])
    items += _hdr(120, ["months ended", "ended", "ended", "ended"])
    items += _hdr(130, ["June 30, 2026", "March 31, 2026", "March 31, 2025", "March 31, 2024"])
    y = 150
    for label, vals in rows:
        items.append((60, y, label))
        items += [(right(x1, v), y, v) for x1, v in zip(_X, vals, strict=True)]
        y += 14
    return make_page(items)


PL = _page(_statement("RESTATED CONSOLIDATED STATEMENT OF PROFIT AND LOSS", [
    ("Revenue from Operations", ["360.08", "3,626.48", "4,690.80", "4,281.89"]),
    ("Other Income", ["13.16", "72.91", "53.10", "37.07"]),
    ("Total Income", ["373.24", "3,699.39", "4,743.90", "4,318.96"]),
    ("Finance Costs", ["36.36", "106.16", "177.42", "76.81"]),
]))  # fmt: skip
CF = _page(_statement("RESTATED CONSOLIDATED STATEMENT OF CASH FLOWS", [
    ("Finance costs", ["23.89", "43.66", "125.61", "53.96"]),
    ("Cash generated from Operating Activities", ["(97.22)", "(480.16)", "(1,029.03)", "837.28"]),
    ("Net Cash from Operating Activities (A)", ["(146.83)", "(632.16)", "(1,361.19)", "783.33"]),
]), page_no=2)  # fmt: skip
RATIOS = _page(_statement("ACCOUNTING RATIOS", [
    ("Return on Net Worth (%)", ["(3.25)", "9.75", "20.20", "52.72"]),
    ("Net Worth (in Rs. million)", ["5,385.37", "5,531.59", "4,901.38", "2,301.30"]),
], unit=""), page_no=3)  # fmt: skip


def _lines(lines, x=50, y0=60, step=14):
    return make_page([(x, y0 + i * step, s) for i, s in enumerate(lines)])


def _unit(field_id):
    return CATALOG.get(field_id).unit if field_id in CATALOG.ids() else Unit.INR_crore


def cand(field_id, period, value, scale="none", *, quote, row_label=None,
         extractor="rule:restated_summary", document_id=1, page_no=1) -> FieldCandidate:  # fmt: skip
    return FieldCandidate(
        case_id=1, field_id=field_id, period=period, value=value,
        unit=_unit(field_id), scale=scale, document_id=document_id, page_no=page_no,
        quote=quote, row_label=row_label, extractor=extractor, status="found", run_id="r",
    )  # fmt: skip


# --- gate 3 ------------------------------------------------------------------------------


def test_gate3_right_row_period_and_unit_pass():
    c = cand(REV.id, "FY2026", "362.648", "million",
             quote="Revenue from Operations 360.08 3,626.48", row_label="Revenue from Operations")  # fmt: skip
    r = gate3(c, PL, REV)
    assert isinstance(r, GateResult) and r.gate == 3
    assert r.result == "pass", r.detail


def test_gate3_number_under_another_period_column_fails():
    # Review focus 1: columns stub, FY2026, FY2025, FY2024; 4,690.80 sits under FY2025.
    c = cand(REV.id, "FY2026", "469.08", "million",
             quote="Revenue from Operations 360.08 3,626.48 4,690.80")  # fmt: skip
    r = gate3(c, PL, REV)
    assert r.result == "fail"
    assert "FY2025" in r.detail


@pytest.mark.parametrize(("scale", "value"), [("none", "0.000362648"), ("crore", "3626.48")])
def test_gate3_unit_mismatch_fails(scale, value):
    # Review focus 2: the table says "(Rs. in million)"; the candidate claims none or crore.
    c = cand(REV.id, "FY2026", value, scale, quote="Revenue from Operations 360.08 3,626.48")
    r = gate3(c, PL, REV)
    assert r.result == "fail"
    assert "million" in r.detail


def test_gate3_row_unit_beats_a_page_without_one():
    nw = CATALOG.get("financial.net_worth")
    ok = cand(nw.id, "FY2024", "230.13", "million", quote="Net Worth (in Rs. million) 2,301.30",
              page_no=3)  # fmt: skip
    assert gate3(ok, RATIOS, nw).result == "pass"
    bad = cand(nw.id, "FY2024", "0.00023013", "none", quote="Net Worth (in Rs. million) 2,301.30",
               page_no=3)  # fmt: skip
    assert gate3(bad, RATIOS, nw).result == "fail"


def test_gate3_net_worth_shifted_one_column_fails():
    nw = CATALOG.get("financial.net_worth")
    c = cand(nw.id, "FY2026", "538.537", "million",
             quote="Net Worth (in Rs. million) 5,385.37 5,531.59 4,901.38 2,301.30", page_no=3)  # fmt: skip
    r = gate3(c, RATIOS, nw)
    assert r.result == "fail" and "Q1FY2027" in r.detail


def test_gate3_value_from_another_row_fails():
    # the Total Income number claimed as revenue
    c = cand(REV.id, "FY2026", "369.939", "million", quote="Total Income 373.24 3,699.39",
             row_label="Revenue from Operations")  # fmt: skip
    assert gate3(c, PL, REV).result == "fail"


def test_gate3_quote_naming_the_field_does_not_save_a_number_from_another_row():
    # The quote spans two rows and contains the alias, but (97.22) is on "Cash generated ...".
    spec = CATALOG.get("financial.cash_from_operations")
    c = cand(spec.id, "Q1FY2027", "-9.722", "million", page_no=2, extractor="llm:ollama:q",
             quote="Cash generated from Operating Activities (97.22) (480.16) (1,029.03) 837.28 "
                   "Net Cash from Operating Activities (A) (146.83)",
             row_label="Net Cash from Operating Activities (A)")  # fmt: skip
    r = gate3(c, CF, spec)
    assert r.result == "fail"
    ok = cand(spec.id, "Q1FY2027", "-14.683", "million", page_no=2,
              quote="Net Cash from Operating Activities (A) (146.83)")  # fmt: skip
    assert gate3(ok, CF, spec).result == "pass"


def test_gate3_cash_flow_adjustment_is_not_the_finance_cost():
    spec = CATALOG.get("financial.finance_costs")
    c = cand(spec.id, "FY2026", "4.366", "million", page_no=2,
             quote="Finance costs 23.89 43.66")  # fmt: skip
    assert gate3(c, CF, spec).result == "fail"


def test_gate3_no_period_columns_fails_a_period_field():
    page = _page(_lines(["(Rs. in million)", "Revenue from Operations 3,626.48"]))
    c = cand(REV.id, "FY2026", "362.648", "million", quote="Revenue from Operations 3,626.48")
    r = gate3(c, page, REV)
    assert r.result == "fail" and "period" in r.detail


def test_gate3_prose_quote_that_names_the_period_passes():
    page = _page(_lines(["Our Revenue from operations for Fiscal 2026 was Rs.3,626.48 million."]))
    q = "Revenue from operations for Fiscal 2026 was Rs.3,626.48 million"
    assert gate3(cand(REV.id, "FY2026", "362.648", "million", quote=q), page, REV).result == "pass"
    # the same number claimed for another period
    assert gate3(cand(REV.id, "FY2025", "362.648", "million", quote=q), page, REV).result == "fail"


def test_gate3_prose_naming_two_periods_fails():
    page = _page(_lines([
        "Revenue from operations was Rs.3,626.48 million in Fiscal 2026 and Rs.4,690.80 million in Fiscal 2025.",
    ]))  # fmt: skip
    q = "Revenue from operations was Rs.3,626.48 million in Fiscal 2026 and Rs.4,690.80 million in Fiscal 2025"
    assert gate3(cand(REV.id, "FY2026", "362.648", "million", quote=q), page, REV).result == "fail"


def test_gate3_total_line_of_a_maturity_table_is_not_the_field_row():
    # One small table per period: no period columns, the period is the table's title.
    spec = CATALOG.get("financial.total_borrowings")
    page = _page(_lines([
        "As at March 31, 2024",
        "(Rs. in million)",
        "Less than 1 Year 1-2 Years 2-3 Years More than 3 years Total",
        "Total 810.86 152.72 - - 963.58",
        "Less: IND AS effect (7.32) - - - (7.32)",
        "Total Borrowings 803.54 152.72 - - 956.26",
    ]))  # fmt: skip
    q = ("As at March 31, 2024 Less than 1 Year 1-2 Years 2-3 Years More than 3 years Total "
         "810.86 152.72 - - 963.58 Less: IND AS effect (7.32) - - - (7.32) Total Borrowings "
         "803.54 152.72 - - 956.26")  # fmt: skip
    for value in ("81.086", "80.354"):  # wrong row; right row but wrong (bucket) column
        assert (
            gate3(cand(spec.id, "FY2024", value, "million", quote=q), page, spec).result == "fail"
        )


def test_gate3_long_paragraph_quote_without_row_label_fails():
    spec = CATALOG.get("issue.ofs_shares")
    text = "The Offer comprises an Offer for Sale of up to 12,174,046 Equity Shares. " + "x " * 200
    chunks = [text[i : i + 90] for i in range(0, len(text), 90)]
    page = _page(_lines(["Offer for sale size (shares)", *chunks]))  # the row label is on the page
    c = cand(spec.id, None, "12174046", quote=" ".join(text.split()), extractor="llm:o:q")
    assert len(c.quote) > 400
    assert gate3(c, page, spec).result == "fail"
    c.row_label = "Offer for sale size (shares)"
    assert gate3(c, page, spec).result != "fail"


def test_gate3_point_in_time_number_after_the_fields_name_passes():
    spec = CATALOG.get("issue.ofs_shares")
    page = _page(
        _lines(["Offer for Sale Up to 12,174,046 Equity Shares of face value of Rs.2 each"])
    )
    c = cand(spec.id, None, "12174046", quote="Offer for Sale Up to 12,174,046 Equity Shares",
             extractor="rule:the_offer")  # fmt: skip
    assert gate3(c, page, spec).result == "pass"


def test_gate3_point_in_time_amount_checks_the_page_unit():
    spec = CATALOG.get("issue.pre_issue_share_capital_value")
    page = _page(_lines(["(in Rs., except share data)",
                         "SHARE CAPITAL BEFORE THE OFFER",
                         "1. 57,282,100 Equity Shares of face value of Rs.2 each 114,564,200.00"]))  # fmt: skip
    q = ("SHARE CAPITAL BEFORE THE OFFER 1. 57,282,100 Equity Shares of face value of Rs.2 each "
         "114,564,200.00")  # fmt: skip
    assert gate3(cand(spec.id, None, "11.45642", "none", quote=q), page, spec).result == "pass"
    assert gate3(cand(spec.id, None, "1145642", "million", quote=q), page, spec).result == "fail"


def test_gate3_text_field_without_llm_extractor_is_not_applicable():
    spec = CATALOG.get("issue.issue_type")
    page = _page(_lines(["Offer for Sale"]))
    c = cand(spec.id, None, "Offer for Sale", quote="Offer for Sale")
    assert gate3(c, page, spec).result == "n/a"


def _date_gate(field_id, value, quote, extractor="llm:x", row_label=None):
    spec = CATALOG.get(field_id)
    page = _page(_lines([quote]))
    c = cand(field_id, None, value, quote=quote, extractor=extractor, row_label=row_label)
    return gate3(c, page, spec)


def test_gate3_date_name_change_certificate_is_not_the_incorporation_date():
    q = "pursuant to a certificate of incorporation dated August 14, 2008 issued by the RoC"
    assert _date_gate("issuer.incorporation_date", "2008-08-14", q).result == "fail"


def test_gate3_date_correct_incorporation_quote_passes():
    q = "Our Company was originally incorporated as Tonbo Pvt Ltd on December 18, 2003 at Delhi"
    assert _date_gate("issuer.incorporation_date", "2003-12-18", q).result == "pass"


@pytest.mark.parametrize(
    ("field_id", "value", "quote"),
    [
        ("issue.bid_open_date", "2026-10-15", "BID/ OFFER OPENS ON(1) Thursday, October 15, 2026"),
        ("issue.bid_close_date", "2026-10-19", "BID/ OFFER CLOSES ON(2)(3) Monday, October 19, 2026"),
        ("issue.anchor_bid_date", "2026-10-14",
         ("The Anchor Investor Bidding Date will be one Working Day prior to the Bid/Offer "
          "Opening Date, i.e., Wednesday, October 14, 2026.")),
        ("issue.allotment_date", "2026-10-21",
         ("Finalisation of Basis of Allotment with the Designated Stock Exchange On or about "
          "Wednesday, October 21, 2026")),
        ("issue.listing_date", "2026-10-23",
         ("Commencement of trading of the Equity Shares on the Stock Exchanges On or about "
          "Friday, October 23, 2026")),
    ],
)  # fmt: skip
def test_gate3_real_offer_date_quotes_pass_for_rule_and_llm(field_id, value, quote):
    for ex in ("rule:offer_dates", "llm:x"):
        assert _date_gate(field_id, value, quote, ex).result == "pass", (field_id, ex)


@pytest.mark.parametrize(
    ("field_id", "value", "quote"),
    [
        ("issue.bid_open_date", "2026-12-11", "BID / ISSUE OPENS ON: Friday, December 11, 2026"),
        ("issue.bid_close_date", "2026-12-15", "BID / ISSUE CLOSES ON: Tuesday, December 15, 2026"),
    ],
)  # fmt: skip
def test_gate3_issue_wording_names_an_offer_field(field_id, value, quote):
    # a fresh-issue-only RHP says "Bid / Issue" where the catalog says "Bid/Offer"
    assert _date_gate(field_id, value, quote, "rule:offer_dates").result == "pass"
    assert _date_gate(field_id, value, "Opens on " + value, "rule:offer_dates").result == "fail"


def test_gate3_date_value_must_follow_the_label_when_the_quote_has_two_dates():
    q = "Remaining lock-in: 50% until November 19, 2026, the rest until January 18, 2027"
    r = _date_gate("anchor.lock_in_remaining_date", "2027-01-18", q)
    assert r.result == "fail"
    q2 = "50% until November 19, 2026; remaining lock-in ends on January 18, 2027"
    assert _date_gate("anchor.lock_in_remaining_date", "2027-01-18", q2).result == "pass"


def test_gate3_date_long_quote_or_unnamed_field_fails():
    spec = "issue.bid_open_date"
    assert _date_gate(spec, "2026-10-15", "Opens on October 15, 2026").result == "fail"
    long_q = "Bid/Offer Opens On October 15, 2026 " + "x " * 160
    assert _date_gate(spec, "2026-10-15", long_q).result == "fail"


def test_gate3_date_row_label_on_the_page_names_the_field():
    q = "Thursday, October 15, 2026"
    page = _page(_lines(["Bid/Offer Opens On", q]))
    spec = CATALOG.get("issue.bid_open_date")
    c = cand(spec.id, None, "2026-10-15", quote=q, extractor="llm:x", row_label="Bid/Offer Opens On")
    assert gate3(c, page, spec).result == "pass"
    c2 = cand(spec.id, None, "2026-10-15", quote=q, extractor="llm:x", row_label="Bid/Offer Opens On")
    assert gate3(c2, _page(_lines([q])), spec).result == "fail"


def test_gate3_percent_field_skips_the_unit_check():
    spec = CATALOG.get("financial.ronw")
    c = cand(
        spec.id, "FY2025", "20.2", quote="Return on Net Worth (%) (3.25) 9.75 20.20", page_no=3
    )
    assert gate3(c, RATIOS, spec).result == "pass"


def test_gate3_missing_page_fails():
    c = cand(REV.id, "FY2026", "362.648", "million", quote="Revenue from Operations 3,626.48")
    assert gate3(c, None, REV).result == "fail"


# --- gate 4 ------------------------------------------------------------------------------

VALIDATORS = load_validators(ROOT / "config" / "validators.yaml")


def _pl(field_id, period, value, scale="million"):
    return cand(field_id, period, value, scale, quote="q")


def test_validators_config_loads_and_pins_fields_not_yet_in_the_catalog():
    ids = {v.id for v in VALIDATORS}
    assert "total_income_is_revenue_plus_other_income" in ids
    assert "anchor_amount_is_shares_times_price" in ids
    assert unknown_fields(VALIDATORS, CATALOG) == {"financial.other_income"}


def test_gate4_sum_passes_and_fails():
    rev = _pl("financial.revenue_from_operations", "FY2026", "362.648")
    oth = _pl("financial.other_income", "FY2026", "7.291")
    ok = _pl("financial.total_income", "FY2026", "369.939")
    assert gate4(ok, [rev, oth], VALIDATORS).result == "pass"
    # within 0.01 in the written scale (Rs. million): 369.9395 crore is 3,699.395 million
    assert (
        gate4(_pl("financial.total_income", "FY2026", "369.9395"), [rev, oth], VALIDATORS).result
        == "pass"
    )
    bad = _pl("financial.total_income", "FY2026", "369.999")
    r = gate4(bad, [rev, oth], VALIDATORS)
    assert r.result == "fail" and "total_income_is_revenue_plus_other_income" in r.detail
    # a term is checked too: revenue against total - other income
    assert gate4(rev, [ok, oth], VALIDATORS).result == "pass"
    assert gate4(rev, [bad, oth], VALIDATORS).result == "fail"


def test_gate4_uses_the_same_period_only():
    rev = _pl("financial.revenue_from_operations", "FY2025", "362.648")
    oth = _pl("financial.other_income", "FY2026", "7.291")
    tot = _pl("financial.total_income", "FY2026", "999")
    assert gate4(tot, [rev, oth], VALIDATORS).result == "n/a"


def test_gate4_na_without_validator_or_peer():
    assert gate4(_pl("financial.ebitda", "FY2026", "1"), [], VALIDATORS).result == "n/a"
    tot = _pl("financial.total_income", "FY2026", "369.939")
    rev = _pl("financial.revenue_from_operations", "FY2026", "362.648")
    assert gate4(tot, [rev], VALIDATORS).result == "n/a"


def test_gate4_product_with_divisor():
    v = Validator(id="amount", target="anchor.anchor_amount", op="product",
                  terms=["anchor.anchor_portion_shares", "anchor.anchor_price"], divide_by="10000000",
                  per_period=False, tolerance="0.01")  # fmt: skip
    shares = FieldCandidate(field_id="anchor.anchor_portion_shares", period=None, value="3650000",
                            unit=Unit.shares, scale="none", status="found", extractor="rule:x",
                            document_id=1)  # fmt: skip
    price = cand("anchor.anchor_price", None, "1090", quote="q")
    amount = cand("anchor.anchor_amount", None, "397.85", "million", quote="q")  # 3,978.50 mn
    assert gate4(amount, [shares, price], [v]).result == "pass"
    wrong = cand("anchor.anchor_amount", None, "398.85", "million", quote="q")
    assert gate4(wrong, [shares, price], [v]).result == "fail"


def test_gate4_any_combination_of_disagreeing_peers_may_pass():
    rev_a = _pl("financial.revenue_from_operations", "FY2026", "362.648")
    rev_b = _pl("financial.revenue_from_operations", "FY2026", "300")
    oth = _pl("financial.other_income", "FY2026", "7.291")
    tot = _pl("financial.total_income", "FY2026", "369.939")
    assert gate4(tot, [rev_b, rev_a, oth], VALIDATORS).result == "pass"


def test_gate4_ignores_the_candidate_itself_among_peers():
    tot = _pl("financial.total_income", "FY2026", "369.939")
    rev = _pl("financial.revenue_from_operations", "FY2026", "362.648")
    assert gate4(tot, [tot, rev], VALIDATORS).result == "n/a"


def test_validator_rejects_unknown_op():
    with pytest.raises(ValueError):
        Validator(id="x", target="a.b", op="max", terms=["a.c"], per_period=True, tolerance="0")


# --- gate 5 ------------------------------------------------------------------------------


def _rev(value, extractor="rule:restated_summary", document_id=1, period="FY2026"):
    return cand(REV.id, period, value, "million", quote="q", extractor=extractor,
                document_id=document_id)  # fmt: skip


def test_gate5_agreement_from_another_extractor_on_another_page_passes():
    other = _rev("362.6480", extractor="llm:ollama:q")
    other.page_no = 2
    r = gate5(_rev("362.648"), [other])
    assert r.result == "pass" and r.gate == 5


def test_gate5_agreement_from_another_extractor_and_document_passes():
    other = _rev("362.648", extractor="llm:gemini:g", document_id=2)
    assert gate5(_rev("362.648"), [other]).result == "pass"


def test_gate5_any_disagreement_fails():
    others = [_rev("362.648", extractor="llm:ollama:q"), _rev("36.2648", document_id=2)]
    r = gate5(_rev("362.648"), others)
    assert r.result == "fail" and "36.2648" in r.detail


def test_gate5_na_without_others_or_only_the_same_source():
    assert gate5(_rev("362.648"), []).result == "n/a"
    # the same extractor on the same document (another page) is not an independent source
    assert gate5(_rev("362.648"), [_rev("362.648")]).result == "n/a"
    # other periods and fields are not compared
    assert gate5(_rev("362.648"), [_rev("1", period="FY2025")]).result == "n/a"


def test_gate5_ignores_itself_and_compares_text_normalised():
    c = _rev("362.648")
    assert gate5(c, [c]).result == "n/a"
    spec = "issue.issue_type"
    a = cand(spec, None, "Offer for Sale", quote="q", extractor="rule:x")
    b = cand(spec, None, "offer  for sale", quote="q", extractor="llm:o:q", page_no=2)
    assert gate5(a, [b]).result == "pass"


def test_gate_result_as_dict():
    assert GateResult(3, "n/a", "x").as_dict() == {"gate": 3, "result": "n/a", "detail": "x"}


# --- gate 3: holes closed after the first real run ----------------------------------------


def test_gate3_prose_number_that_is_not_the_field_value_fails():
    page = _page(
        _lines(["Our Revenue from operations for Fiscal 2026 increased by Rs.1,000.00 million."])
    )
    q = "Revenue from operations for Fiscal 2026 increased by Rs.1,000.00 million"
    assert gate3(cand(REV.id, "FY2026", "100", "million", quote=q), page, REV).result == "fail"


def test_gate3_amount_whose_scale_nobody_states_fails():
    # no unit on the row, the page or in the quote: a 10x or 1,000,000x error cannot be seen
    spec = CATALOG.get("financial.depreciation")
    page = _page(_statement("NOTE 33", [("Depreciation and amortisation", ["12.98", "313.35", "265.91", "133.95"])], unit=""))  # fmt: skip
    for scale, value in (("none", "0.000031335"), ("million", "31.335")):
        c = cand(
            spec.id, "FY2026", value, scale, quote="Depreciation and amortisation 12.98 313.35"
        )
        r = gate3(c, page, spec)
        assert r.result == "fail" and "unit" in r.detail


def test_gate3_quote_stating_the_scale_is_enough_for_prose():
    page = _page(_lines(["Revenue from operations for Fiscal 2026 was Rs.3,626.48 million."]))
    q = "Revenue from operations for Fiscal 2026 was Rs.3,626.48 million"
    assert gate3(cand(REV.id, "FY2026", "362.648", "million", quote=q), page, REV).result == "pass"
    assert gate3(cand(REV.id, "FY2026", "3626.48", "crore", quote=q), page, REV).result == "fail"


def test_gate3_scaled_share_count_must_be_stated_in_the_quote():
    spec = CATALOG.get("issue.ofs_shares")
    page = _page(_lines(["Offer for Sale of up to 12.17 million Equity Shares"]))
    ok = cand(spec.id, None, "12170000", "million", quote="Offer for Sale of up to 12.17 million Equity Shares")  # fmt: skip
    assert gate3(ok, page, spec).result == "pass"
    page2 = _page(_lines(["Offer for Sale of up to 12.17 Equity Shares"]))
    bad = cand(spec.id, None, "1217000", "lakh", quote="Offer for Sale of up to 12.17 Equity Shares")  # fmt: skip
    assert gate3(bad, page2, spec).result == "fail"


def test_gate3_per_share_value_is_never_scaled():
    spec = CATALOG.get("issue.face_value")
    page = _page(_lines(["face value of Rs.2 each"]))
    assert (
        gate3(cand(spec.id, None, "2", quote="face value of Rs.2 each"), page, spec).result
        == "pass"
    )
    bad = cand(spec.id, None, "2000000", "million", quote="face value of Rs.2 each")
    assert gate3(bad, page, spec).result == "fail"


def test_gate3_ambiguous_table_cell_fails():
    # two numbers in the FY2026 column of the field's row: the table geometry refuses the cell,
    # and a number inside a table is only trusted from a cell of the field's row
    items = [(60, 50, "STATEMENT"), (60, 64, "(Rs. in million)")]
    items += _hdr(130, ["June 30, 2026", "March 31, 2026", "March 31, 2025", "March 31, 2024"])
    items += [(60, 150, "Revenue from Operations"), (right(350, "360.08"), 150, "360.08"),
              (right(405, "3,626.48"), 150, "3,626.48"), (right(425, "1.00"), 150, "1.00"),
              (right(490, "4,690.80"), 150, "4,690.80"), (right(560, "4,281.89"), 150, "4,281.89")]  # fmt: skip
    page = _page(make_page(items))
    c = cand(
        REV.id, "FY2026", "362.648", "million", quote="Revenue from Operations 360.08 3,626.48"
    )
    assert gate3(c, page, REV).result == "fail"


# --- fix round 1 -------------------------------------------------------------------------

_BAND = (
    "PRICE BAND: Rs. 400 TO Rs. 420 PER EQUITY SHARE OF FACE VALUE OF Rs. 2 EACH\n"
    "Not more than 50% of the Offer to QIBs, not less than 15% to Non-Institutional Bidders "
    "and not less than 35% to Retail Individual Bidders"
)
BAND = Page(document_id=1, page_no=1, width_pt=612, height_pt=792, text=_BAND, words_json="[]",
            is_scanned=False, ocr_b_text="", ocr_b_confidence=None)  # fmt: skip


def _pit(field_id, value, quote, scale="none", extractor="llm:ollama:q", row_label=None):
    return cand(field_id, None, value, scale, quote=quote, extractor=extractor, row_label=row_label)


@pytest.mark.parametrize(
    ("field_id", "quote", "right", "wrong"),
    [
        ("issue.price_band_lower", "PRICE BAND: Rs. 400 TO Rs. 420 PER EQUITY SHARE", "400", "420"),
        ("issue.price_band_upper", "PRICE BAND: Rs. 400 TO Rs. 420 PER EQUITY SHARE", "420", "400"),
        ("issue.face_value",
         "PRICE BAND: Rs. 400 TO Rs. 420 PER EQUITY SHARE OF FACE VALUE OF Rs. 2 EACH", "2", "400"),
        ("issue.nii_reservation_pct",
         ("not less than 15% to Non-Institutional Bidders and not less than 35% to Retail "
          "Individual Bidders"), "15", "35"),
        ("issue.qib_reservation_pct", "Not more than 50% of the Offer to QIBs, not less than 15%",
         "50", "15"),
    ],
)  # fmt: skip
def test_gate3_point_in_time_number_must_follow_the_fields_name(field_id, quote, right, wrong):
    spec = CATALOG.get(field_id)
    bad = gate3(_pit(field_id, wrong, quote), BAND, spec)
    assert bad.result == "fail", bad.detail
    good = gate3(_pit(field_id, right, quote), BAND, spec)
    assert good.result == "pass", good.detail


def test_gate3_point_in_time_quote_must_name_the_field():
    spec = CATALOG.get("issue.ofs_shares")
    page = _page(
        _lines(["Offer for Sale", "Up to 12,174,046 Equity Shares of face value of Rs.2 each"])
    )
    q = "Up to 12,174,046 Equity Shares"
    assert gate3(_pit(spec.id, "12174046", q), page, spec).result == "fail"
    # a row label naming the field stands in front of the quote
    c = _pit(spec.id, "12174046", q, row_label="Offer for Sale")
    assert gate3(c, page, spec).result == "pass"


def test_gate3_price_band_pair_needs_a_range_or_its_own_name():
    lower, upper = CATALOG.get("issue.price_band_lower"), CATALOG.get("issue.price_band_upper")
    single = "PRICE BAND: Rs. 420 PER EQUITY SHARE"  # lower or upper? cannot tell
    assert gate3(_pit(upper.id, "420", single), BAND, upper).result == "fail"
    assert gate3(_pit(lower.id, "400", "Floor Price: Rs. 400"), BAND, lower).result == "pass"
    assert gate3(_pit(upper.id, "420", "Cap Price of Rs. 420"), BAND, upper).result == "pass"
    # a non-pair field followed by a range cannot say which end is its value
    fv = CATALOG.get("issue.face_value")
    assert gate3(_pit(fv.id, "2", "face value of Rs. 2 to Rs. 10"), BAND, fv).result == "fail"


@pytest.mark.parametrize(
    ("field_id", "value", "quote", "scale"),
    [
        ("issue.ofs_shares", "12174046", "Offer for Sale (2) Up to 12,174,046 Equity Shares", "none"),
        ("issue.employee_reservation", "14000",
         "Employee Reservation Portion(6) Up to 14,000 Equity Shares", "none"),
        ("issue.total_issue_shares", "12174046", "The Offer is of up to 12,174,046 Equity Shares",
         "none"),
        ("issue.face_value", "2", "Equity Shares of face value of Rs.2 each", "none"),
        ("issue.pre_issue_share_capital", "57282100",
         "SHARE CAPITAL BEFORE THE OFFER 1. 57,282,100 Equity Shares", "none"),
        ("issue.pre_issue_share_capital_value", "11.45642",
         ("SHARE CAPITAL BEFORE THE OFFER 1. 57,282,100 Equity Shares of face value of Rs.2 each "
          "114,564,200.00"), "none"),
    ],
)  # fmt: skip
def test_gate3_rule_style_point_in_time_quotes_pass(field_id, value, quote, scale):
    spec = CATALOG.get(field_id)
    page = _page(_lines(["(in Rs., except share data)", quote]))
    r = gate3(_pit(field_id, value, quote, scale, extractor="rule:x"), page, spec)
    assert r.result == "pass", r.detail


def test_gate3_scale_word_after_the_value_beats_the_page_unit():
    # C2: the page says million, the quote writes the value in lakhs
    spec = CATALOG.get("issue.ofs_size")
    page = _page(_lines(["(Rs. in million)",
                         "The Offer comprises an Offer for Sale aggregating up to Rs. 12,500.00 lakhs"]))  # fmt: skip
    q = "Offer for Sale aggregating up to Rs. 12,500.00 lakhs"
    bad = gate3(_pit(spec.id, "1250", q, "million"), page, spec)
    assert bad.result == "fail" and "lakh" in bad.detail
    assert gate3(_pit(spec.id, "125", q, "lakh"), page, spec).result == "pass"


def test_gate5_same_page_agreement_is_not_independent():
    # I2: agreement counts only from another extractor on another (document, page)
    c = _rev("362.648")
    same_page = cand(REV.id, "FY2026", "362.648", "million", quote="q", extractor="llm:ollama:q")
    r = gate5(c, [same_page])
    assert r.result == "n/a" and "same page" in r.detail
    other_doc = _rev("362.648", document_id=2)  # same extractor
    assert gate5(c, [other_doc]).result == "n/a"


@pytest.mark.parametrize(
    "quote",
    [
        "Revenue from operations was Rs.3,626.48 million for Fiscal 2026 and 2025",
        "Revenue from operations was Rs.3,626.48 million as at March 31, 2026 and 2025",
    ],
)
def test_gate3_quote_naming_two_periods_is_no_escape_hatch(quote):
    page = _page(_lines([quote]))
    r = gate3(cand(REV.id, "FY2026", "362.648", "million", quote=quote), page, REV)
    assert r.result == "fail" and "row pass" in r.detail
    one = quote.replace(" and 2025", "")
    page = _page(_lines([one]))
    assert (
        gate3(cand(REV.id, "FY2026", "362.648", "million", quote=one), page, REV).result == "pass"
    )


def test_gate3_llm_text_read_must_name_the_field_in_a_short_quote():
    spec = CATALOG.get("issue.issue_type")
    page = _page(_lines(["Issue type", "The Offer comprises an Offer for Sale"]))
    q = "The Offer comprises an Offer for Sale"
    assert gate3(_pit(spec.id, "Offer for Sale", q), page, spec).result == "fail"
    ok = _pit(spec.id, "Offer for Sale", q, row_label="Issue type")
    assert gate3(ok, page, spec).result == "pass"
    long = _pit(spec.id, "Offer for Sale", "Issue type: " + q + " x" * 100, row_label="Issue type")
    assert gate3(long, page, spec).result == "fail"
    # rule text reads are unchanged
    assert gate3(_pit(spec.id, "Offer for Sale", q, extractor="rule:x"), page, spec).result == "n/a"


# --- fix round 2: pre- / post-offer qualifiers ---------------------------------------------

PRE = CATALOG.get("issuer.promoter_group_holding_pre_issue")
POST = CATALOG.get("issuer.promoter_group_holding_post_issue")


def test_gate3_post_offer_holding_is_not_the_pre_issue_holding():
    q = "Promoters and Promoter Group: 48.10% (post-Offer)"
    page = _page(_lines([q]))
    r = gate3(_pit(PRE.id, "48.1", q), page, PRE)
    assert r.result == "fail" and "post" in r.detail
    assert gate3(_pit(POST.id, "48.1", q), page, POST).result == "pass"


@pytest.mark.parametrize(
    ("spec", "right", "wrong"), [(PRE, "65.23", "48.1"), (POST, "48.1", "65.23")]
)
def test_gate3_qualifier_nearest_the_value_decides_pre_or_post(spec, right, wrong):
    q = "Promoters and Promoter Group: Pre-Offer 65.23% and post-Offer 48.10%"
    page = _page(_lines([q]))
    good = gate3(_pit(spec.id, right, q), page, spec)
    assert good.result == "pass", good.detail
    assert gate3(_pit(spec.id, wrong, q), page, spec).result == "fail"


def test_gate3_unclear_qualifier_binding_fails():
    # the value sits between a pre and a post qualifier at the same distance
    q = "Promoters and Promoter Group pre-Offer 65.23% post-Offer"
    page = _page(_lines([q]))
    assert gate3(_pit(PRE.id, "65.23", q), page, PRE).result == "fail"


def test_gate3_share_capital_before_and_after_the_offer():
    pre = CATALOG.get("issue.pre_issue_share_capital")
    post = CATALOG.get("issue.post_issue_share_capital")
    page = _page(_lines(["x"]))
    q_pre = "SHARE CAPITAL BEFORE THE OFFER 1. 57,282,100 Equity Shares"
    assert gate3(_pit(pre.id, "57282100", q_pre, extractor="rule:x"), page, pre).result == "pass"
    q_post = "SHARE CAPITAL AFTER THE OFFER* 1. 57,282,100 Equity Shares"
    assert gate3(_pit(post.id, "57282100", q_post, extractor="rule:x"), page, post).result == "pass"
    # a pre-issue field read from the after-the-offer line
    assert gate3(_pit(pre.id, "57282100", q_post, row_label="Share Capital before the Offer"),
                 page, pre).result == "fail"  # fmt: skip


# --- fix round 3: a sided field needs its own qualifier bound to the value -----------------


@pytest.mark.parametrize("spec", [PRE, POST])
def test_gate3_sided_field_without_any_qualifier_fails(spec):
    q = "Promoters and Promoter Group: 48.10%"
    assert gate3(_pit(spec.id, "48.1", q), _page(_lines([q])), spec).result == "fail"


@pytest.mark.parametrize(
    ("quote", "ok_spec", "bad_spec", "value"),
    [
        ("post-Offer shareholding of Promoters and Promoter Group: 48.10%", POST, PRE, "48.1"),
        ("pre-Offer shareholding of Promoters and Promoter Group: 65.23%", PRE, POST, "65.23"),
    ],
)
def test_gate3_qualifier_before_the_name_binds(quote, ok_spec, bad_spec, value):
    page = _page(_lines([quote]))
    assert gate3(_pit(ok_spec.id, value, quote), page, ok_spec).result == "pass"
    assert gate3(_pit(bad_spec.id, value, quote), page, bad_spec).result == "fail"


@pytest.mark.parametrize(
    "row",
    [
        "Promoters and Promoter Group 57,282,100 65.23% 45,000,000 48.10%",
        "Promoters and Promoter Group 65.23% 48.10%",
    ],
)
def test_gate3_pre_post_table_row_without_qualifier_in_the_quote_is_not_usable(row):
    page = _page(_lines(["Category Pre-Offer Post-Offer", row]))
    for spec in (PRE, POST):
        for value in ("65.23", "48.1"):
            assert gate3(_pit(spec.id, value, row), page, spec).result == "fail"


def test_gate3_qualifier_right_before_the_value_beats_one_after_it():
    q = "Promoters and Promoter Group Pre-Offer 65.23% Post-Offer 48.10%"
    page = _page(_lines([q]))
    assert gate3(_pit(PRE.id, "65.23", q), page, PRE).result == "pass"
    assert gate3(_pit(POST.id, "48.1", q), page, POST).result == "pass"
    assert gate3(_pit(PRE.id, "48.1", q), page, PRE).result == "fail"
    assert gate3(_pit(POST.id, "65.23", q), page, POST).result == "fail"


def test_gate3_row_label_never_supplies_the_pre_post_qualifier():
    # fix round 2 (N2): the qualifier must be bound to the value inside the quote
    q = "Promoters and Promoter Group: 48.10%"
    page = _page(_lines(["Post-Offer", q]))
    assert gate3(_pit(POST.id, "48.1", q, row_label="Post-Offer"), page, POST).result == "fail"
    assert gate3(_pit(PRE.id, "48.1", q, row_label="Post-Offer"), page, PRE).result == "fail"
    bound = "Promoters and Promoter Group: 48.10% (post-Offer)"
    page = _page(_lines([bound]))
    assert gate3(_pit(POST.id, "48.1", bound), page, POST).result == "pass"


# --- Task 8 ruling: a text value must be the value, not the label or a lead-in ------------

_PROMOTERS = CATALOG.get("issuer.promoters")
_REGISTRAR = CATALOG.get("issue.registrar")
_EXCHANGES = CATALOG.get("issuer.listing_exchanges")
_PROM_Q = (
    "The Promoters of our Company are as follows: (a) Ankit Kumar; (b) Arvind Kondangi "
    "Lakshmikumar; and (c) Cecilia D�Souza."
)
_REG_Q = "Registrar to the Offer / Registrar KFin Technologies Limited"


@pytest.mark.parametrize("extractor", ["llm:ollama:qwen2.5:7b", "rule:x"])
@pytest.mark.parametrize(
    ("spec", "quote", "value"),
    [
        (_PROMOTERS, _PROM_Q, _PROM_Q),  # the real dirty read: the whole sentence
        (_REGISTRAR, _REG_Q, _REG_Q),  # the real dirty read: label kept
        (_REGISTRAR, _REG_Q, "Registrar to the Offer KFin Technologies Limited"),
        (_PROMOTERS, _PROM_Q, "as follows: (a) Ankit Kumar"),  # lead-in only
        (_REGISTRAR, "Registrar: KFin Technologies Limited", "Registrar is: KFin Technologies"),
    ],
)
def test_gate3_text_value_with_label_or_lead_in_fails(spec, quote, value, extractor):
    page = _page(_lines([quote]))
    r = gate3(_pit(spec.id, value, quote, extractor=extractor), page, spec)
    assert r.result == "fail" and "label or lead-in" in r.detail, r.detail


@pytest.mark.parametrize(
    ("spec", "quote", "value"),
    [
        (_REGISTRAR, _REG_Q, "KFin Technologies Limited"),
        (_PROMOTERS, _PROM_Q,
         "(a) Ankit Kumar; (b) Arvind Kondangi Lakshmikumar; and (c) Cecilia D�Souza"),
        (_EXCHANGES,
         "Listing exchanges: BSE Limited and National Stock Exchange of India Limited",
         "BSE Limited and National Stock Exchange of India Limited"),
    ],
)  # fmt: skip
def test_gate3_clean_text_value_passes(spec, quote, value):
    page = _page(_lines([quote]))
    assert gate3(_pit(spec.id, value, quote), page, spec).result == "pass"


def test_gate3_text_value_equal_to_a_quote_naming_the_field_fails():
    q = "Listing exchanges BSE and NSE"
    page = _page(_lines([q]))
    r = gate3(_pit(_EXCHANGES.id, q, q), page, _EXCHANGES)
    assert r.result == "fail"


# --- Task 8 fix round 1: row labels must be on the page; dirty text prefixes -------------

_LEGAL = CATALOG.get("issuer.legal_name")
_HOLD_Q = "Promoters and Promoter Group 37,327,826 65.23% 27,345,226 48.10%"


def test_gate3_row_label_absent_from_the_page_is_not_evidence_for_pre_post_binding():
    page = _page(_lines([_HOLD_Q]))
    c = _pit(POST.id, "65.23", _HOLD_Q, extractor="llm:x+anchored", row_label="Post-Offer")
    assert gate3(c, page, POST).result == "fail"


def test_gate3_row_label_on_the_page_does_not_bind_a_qualifier_either():
    # the p.133 probe: "Post-Offer" is on the page (a column header), not bound to 65.23
    page = _page(_lines(["Pre-Offer and Post-Offer shareholding", _HOLD_Q]))
    for value in ("65.23", "48.1"):
        c = _pit(POST.id, value, _HOLD_Q, extractor="llm:x+anchored", row_label="Post-Offer")
        assert gate3(c, page, POST).result == "fail"


def test_gate3_text_row_label_absent_from_the_page_does_not_name_the_field():
    q = "Name Tonbo Imaging Limited Designation Company Secretary and Compliance Officer"
    page = _page(_lines([q]))
    c = _pit(_LEGAL.id, "Tonbo Imaging Limited", q, row_label="Legal name of issuer")
    assert gate3(c, page, _LEGAL).result == "fail"
    on_page = _page(_lines(["Legal name of issuer", q]))
    assert gate3(c, on_page, _LEGAL).result == "pass"


def test_gate3_pit_number_row_label_absent_from_the_page_does_not_name_the_field():
    spec = CATALOG.get("issue.total_issue_shares")
    q = "12,174,046 Equity Shares"
    c = _pit(spec.id, "12174046", q, row_label="The Offer is of")
    assert gate3(c, _page(_lines([q])), spec).result == "fail"
    assert gate3(c, _page(_lines(["The Offer is of", q])), spec).result == "pass"


_BRLMS = CATALOG.get("issue.brlms")
_OFFICE = CATALOG.get("issuer.registered_office")


@pytest.mark.parametrize(
    ("spec", "value"),
    [
        (_REGISTRAR, "Registrar KFin Technologies Limited"),
        (_REGISTRAR, "Registrar: KFin Technologies Limited"),
        (_REGISTRAR, "Name of the Registrar: KFin Technologies Limited"),
        (_OFFICE, "Registered Office: No.3 Chikkayellappa Tower-II"),
        (_PROMOTERS, "Promoter: Ankit Kumar"),
        (_BRLMS, "BRLMs: IIFL Capital Services Limited"),
        (_LEGAL, "Company Name: Tonbo Imaging India Limited"),
    ],
)
@pytest.mark.parametrize("extractor", ["llm:ollama:q", "rule:x"])
def test_gate3_text_value_with_a_label_prefix_fails(spec, value, extractor):
    page = _page(_lines([value]))
    r = gate3(_pit(spec.id, value, value, extractor=extractor), page, spec)
    assert r.result == "fail" and "label or lead-in" in r.detail, r.detail


def _gold_text():
    import yaml

    g = yaml.safe_load((ROOT / "data/cases/tonbo/ground_truth.yaml").read_text(encoding="utf-8"))
    return [(e["field_id"], e["value"]) for e in g["entries"]
            if e.get("unit") == "text" and e.get("value")]  # fmt: skip


def test_all_gold_text_values_are_clean():
    from saakshya.verify.gates_345 import _dirty_text_value

    gold = _gold_text()
    assert len(gold) == 13
    for fid, value in gold:
        spec = CATALOG.get(fid)
        c = _pit(fid, value, value, extractor="rule:x")
        c.quote = f"{spec.label}: {value}"
        assert _dirty_text_value(c, _label_patterns(spec)) is None, (fid, value)


@pytest.mark.parametrize(
    ("spec", "value"),
    [
        (_REGISTRAR, "KFin Technologies Limited"),
        (_OFFICE, "No.3 Chikkayellappa Tower-II"),
        (_PROMOTERS, "Ankit Kumar"),
        (_BRLMS, "IIFL Capital Services Limited"),
        (_LEGAL, "Tonbo Imaging India Limited"),
    ],
)
def test_gate3_clean_forms_of_the_prefixed_values_pass(spec, value):
    q = f"{spec.label}: {value}"
    assert gate3(_pit(spec.id, value, q), _page(_lines([q])), spec).result == "pass"


def test_gate5_suffixes_do_not_make_the_same_model_independent():
    a = _rev("362.648", extractor="llm:ollama:q")
    b = _rev("362.648", extractor="llm:ollama:q+gap+anchored")
    b.page_no = 2
    r = gate5(a, [b])
    assert r.result == "n/a" and "same extractor" in r.detail
    r = gate5(b, [a])
    assert r.result == "n/a" and "same extractor" in r.detail


# --- Task 8 fix round 2: other senses of a label never name the field ---------------------


@pytest.mark.parametrize(
    ("spec", "value", "quote"),
    [
        (_REGISTRAR, "Karnataka at Bengaluru", "Registrar of Companies, Karnataka at Bengaluru"),
        (_PROMOTERS, "Vinimaya Advisory LLP",
         "We, Vinimaya Advisory LLP, the Promoter Group Selling Shareholder, hereby confirm"),
        (_PROMOTERS, "Ankit Kumar",
         "I, Ankit Kumar, acting as a Promoter Selling Shareholder, hereby confirm"),
    ],
)  # fmt: skip
def test_gate3_other_senses_of_the_label_do_not_name_the_field(spec, value, quote):
    page = _page(_lines([quote]))
    assert gate3(_pit(spec.id, value, quote), page, spec).result == "fail"


@pytest.mark.parametrize(
    ("spec", "value", "quote"),
    [
        (_REGISTRAR, "KFin Technologies Limited", "Registrar to the Offer KFin Technologies Limited"),
        (_PROMOTERS, "Ankit Kumar, Arvind Kondangi Lakshmikumar and Cecilia D\ufffdSouza",
         ("The Promoters of our Company, being, Ankit Kumar, Arvind Kondangi Lakshmikumar and "
          "Cecilia D\ufffdSouza")),
    ],
)  # fmt: skip
def test_gate3_gold_registrar_and_promoters_reads_pass(spec, value, quote):
    page = _page(_lines([quote]))
    assert gate3(_pit(spec.id, value, quote), page, spec).result == "pass"


def test_bare_head_nouns_are_value_prefixes_not_aliases():
    for fid in ("issue.registrar", "issuer.promoters", "issue.brlms"):
        spec = CATALOG.get(fid)
        assert all(len(a.split()) > 1 for a in spec.aliases), spec.aliases
        assert spec.value_prefixes


def test_other_senses_are_removed_before_label_matching():
    from saakshya.verify.gates_345 import _names_field

    spec = _REGISTRAR.model_copy(update={"aliases": ["Registrar"]})
    pats = _label_patterns(spec)
    assert not _names_field("Registrar of Companies, Karnataka at Bengaluru", pats)
    assert _names_field("Registrar KFin Technologies Limited", pats)
    prom = _PROMOTERS.model_copy(update={"aliases": ["Promoter"]})
    pats = _label_patterns(prom)
    for t in ("the Promoter Group Selling Shareholder", "a Promoter Selling Shareholder",
              "members of the Promoter Group"):  # fmt: skip
        assert not _names_field(t, pats), t
    assert _names_field("Our Promoter, Ankit Kumar", pats)


_INC_QUOTE = (
    "Our Company was originally incorporated as \u2018Sarnoff Innovative Technologies Private "
    "Limited\u2019 as a private limited company under the Companies Act, 1956, pursuant to a "
    "certificate of incorporation dated December 18, 2003, issued by the Registrar of "
    "Companies, Karnataka at Bengaluru (\u2018RoC\u2019)."
)


def test_date_quote_up_to_300_chars_when_single_date():
    assert 200 < len(_INC_QUOTE) <= 300
    assert _date_gate("issuer.incorporation_date", "2003-12-18", _INC_QUOTE).result == "pass"
    longer = _INC_QUOTE + " " + "x" * 60
    assert len(longer) > 300
    assert _date_gate("issuer.incorporation_date", "2003-12-18", longer).result == "fail"


def test_date_quote_over_200_chars_with_two_dates_still_fails():
    # the value is the first date after the field name, so only the length rule rejects it
    q = (
        "Bid/Offer Opens On October 15, 2026 and the Bid/Offer Closes On October 19, 2026 "
        + "further procedural wording about the Offer that pads this quote out. " * 3
    )[:260]
    assert 200 < len(q) <= 300
    assert _date_gate("issue.bid_open_date", "2026-10-15", q).result == "fail"
    assert _date_gate("issue.bid_open_date", "2026-10-15", q[:150]).result == "pass"
