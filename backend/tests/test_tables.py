import pytest

from saakshya.extract.tables import (
    clean_label,
    find_period_columns,
    find_rows,
    period_label,
    row_values,
    unit_scale,
)
from tests.fixtures.tables import make_page, right


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("March 31, 2026", "FY2026"),
        ("As at March 31, 2025", "FY2025"),
        ("For the year ended March 31, 2024", "FY2024"),
        ("Three months ended June 30, 2026", "Q1FY2027"),
        ("For the three months ended June 30, 2025", "Q1FY2026"),
        ("June 30, 2026", "Q1FY2027"),
        ("As at June 30, 2026", "Q1FY2027"),
        ("September 30, 2026", "Q2FY2027"),
        ("December 31, 2025", "Q3FY2026"),
        ("Three months ended March 31, 2026", "Q4FY2026"),
        ("31 March 2026", "FY2026"),
        ("Fiscal 2026", "FY2026"),
        ("FY 2026", "FY2026"),
        ("FY2026", "FY2026"),
        ("FY26", "FY2026"),
        ("2025-26", "FY2026"),
        ("Financial Year 2025-26", "FY2026"),
        ("FY 2025-2026", "FY2026"),
        # unsure -> None
        ("Six months ended September 30, 2026", None),
        ("Nine months ended December 31, 2025", None),
        ("Year ended December 31, 2025", None),
        ("2026", None),
        ("Particulars", None),
        ("Date: September 26, 2026", None),
        ("2025-27", None),
        ("March 31, 2026 and March 31, 2025", None),
        ("Fiscal 2026 Fiscal 2025", None),
        ("Fiscal 2025 March 31, 2026", None),
    ],
)
def test_period_label(header, expected):
    assert period_label(header) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("RESTATED STATEMENT\n(₹ in million)\nParticulars", "million"),
        ("(in ₹ million)", "million"),
        ("(₹ million, unless otherwise stated)", "million"),
        ("(All amounts are in Million of Indian Rupees, unless otherwise stated)", "million"),
        ("(Rs. in lakhs)", "lakh"),
        ("(₹ in lakh)", "lakh"),
        ("(₹ in crore)", "crore"),
        ("(Amount in ₹ crores)", "crore"),
        ("(in ₹ thousands)", "thousand"),
        ("(in ₹, except share data)", "none"),
        ("(₹ in million)\nlater (₹ in million, except per share data)", "million"),
        # conflicting or absent -> None
        ("(₹ in million) ... (₹ in lakhs)", None),
        ("revenue grew to ₹ 500 million in Fiscal 2026", None),
        ("no unit here", None),
    ],
)
def test_unit_scale(text, expected):
    assert unit_scale(text) == expected


@pytest.mark.parametrize(
    ("label", "core", "unit"),
    [
        ("Inventories 8", "inventories", None),
        ("Net Worth (in ₹ million)", "net worth", "million"),
        ("Return on Net Worth (%)", "return on net worth", "percent"),
        ("ROCE %(9) %", "roce", "percent"),
        ("EBITDA(5) ₹ million", "ebitda", "million"),
        ("EBITDA %", "ebitda", "percent"),
        ("EBITDA Margin (%) (VII) = (V/VI)", "ebitda margin", "percent"),
        ("PAT Margin (%) (III = I/II)", "pat margin", "percent"),
        ("Cash and cash equivalents (III)", "cash and cash equivalents", None),
        ("Net Cash from Operating Activities (A)", "net cash from operating activities", None),
        ("Net Asset Value per Equity Share (in ₹)", "net asset value per equity share", "inr"),
        ("Net Debt to EBITDA (in times)", "net debt to ebitda", "times"),
        ("Total (₹ in million) (%)", "total", "conflict"),
    ],
)
def test_clean_label(label, core, unit):
    assert clean_label(label) == (core, unit)


# Four period columns, stub first, right-aligned values (the restated-statement layout).
_COLS = [350, 420, 490, 560]  # right edges, 70pt apart


def _stmt_page(header_rows, extra=()):
    items = [
        (60, 60, "RESTATED CONSOLIDATED STATEMENT OF PROFIT AND LOSS"),
        (60, 75, "(₹ in million)"),
    ]
    items += header_rows
    rows = [
        ("Revenue from Operations", "28", ["360.08", "3,626.48", "4,690.80", "4,281.89"]),
        ("Total Income", "", ["373.24", "3,699.39", "4,743.90", "4,318.96"]),
        ("Finance Costs", "33", ["36.36", "106.16", "-", "76.81"]),
        ("Restated Profit / (Loss) for the period", "", ["(177.37)", "508.80", "727.57", "685.43"]),
    ]
    y = 160
    for label, note, vals in rows:
        items.append((60, y, label))
        if note:
            items.append((250, y, note))
        for x1, v in zip(_COLS, vals, strict=True):
            items.append((right(x1, v), y, v))
        y += 14
    items += list(extra)
    return make_page(items)


def _hdr(y, texts):
    return [(right(x1, t), y, t) for x1, t in zip(_COLS, texts, strict=True) if t]


_STACKED_HEADER = [
    *_hdr(120, ["For the three", "For the year", "For the year", "For the year"]),
    *_hdr(130, ["months ended", "ended", "ended", "ended"]),
    *_hdr(140, ["June 30, 2026", "March 31, 2026", "March 31, 2025", "March 31, 2024"]),
    (60, 140, "Particulars"), (240, 140, "Notes"),
]  # fmt: skip


def test_columns_and_rows_stacked_header():
    words, text = _stmt_page(_STACKED_HEADER)
    cols = find_period_columns(words, text)
    assert [c.period for c in cols] == ["Q1FY2027", "FY2026", "FY2025", "FY2024"]
    assert "three months ended June 30, 2026" in cols[0].header
    assert all(c.x0 < c.x1 for c in cols)
    assert row_values(words, r"revenue from operations", cols) == {
        "Q1FY2027": "360.08", "FY2026": "3,626.48", "FY2025": "4,690.80", "FY2024": "4,281.89",
    }  # fmt: skip
    assert row_values(words, r"total income", cols)["FY2026"] == "3,699.39"
    # a dash is a blank cell, not a value
    assert row_values(words, r"finance costs", cols) == {
        "Q1FY2027": "36.36", "FY2026": "106.16", "FY2024": "76.81",
    }  # fmt: skip
    assert (
        row_values(words, r"restated profit / \(loss\) for the period", cols)["Q1FY2027"]
        == "(177.37)"
    )
    # full match only: "income" alone is not "total income"
    assert row_values(words, r"income", cols) == {}


def test_years_on_their_own_line_and_spanning_fiscal():
    # "Three months ended June 30," over the stub, one "Fiscal" over the three year columns,
    # and the years alone on the line below (the MD&A reconciliation layout).
    header = [
        (60, 125, "Particulars"), *_hdr(115, ["Three months ended", "", "Fiscal", ""]),
        *_hdr(125, ["June 30,", "", "", ""]), *_hdr(135, ["2026", "2026", "2025", "2024"]),
    ]  # fmt: skip
    words, text = _stmt_page(header)
    cols = find_period_columns(words, text)
    assert [c.period for c in cols] == ["Q1FY2027", "FY2026", "FY2025", "FY2024"]
    assert row_values(words, r"total income", cols)["FY2024"] == "4,318.96"


def test_spanning_header_phrase_applies_to_each_column():
    header = [
        (right(350, "For the three"), 105, "For the three"),
        (right(350, "months ended"), 115, "months ended"), (right(350, "June 30,"), 125, "June 30,"),
        (400, 115, "As of / For the year ended March 31,"), *_hdr(135, ["2026", "2026", "2025", "2024"]),
    ]  # fmt: skip
    words, text = _stmt_page(header)
    cols = find_period_columns(words, text)
    assert [c.period for c in cols] == ["Q1FY2027", "FY2026", "FY2025", "FY2024"]


def test_two_numbers_in_one_column_is_ambiguous():
    # amount and "% of total income" sub-columns under one period header: emit nothing there
    header = [(300, 140, "Fiscal 2026"), (420, 140, "Fiscal 2025")]
    items = [(60, 75, "(₹ in million)"), *header, (60, 160, "Total Income")]
    items += [(right(330, "3,699.39"), 160, "3,699.39"), (right(370, "100.00"), 160, "100.00")]
    items += [(right(450, "4,743.90"), 160, "4,743.90")]
    words, text = make_page(items)
    cols = find_period_columns(words, text)
    assert [c.period for c in cols] == ["FY2026", "FY2025"]
    assert row_values(words, r"total income", cols) == {"FY2025": "4,743.90"}


def test_label_wrapped_and_values_below_label():
    extra = [
        (60, 230, "Other Equity - attributable to owners of the"),
        (60, 240, "Company"), (250, 240, "17"),
        (right(350, "5,270.81"), 240, "5,270.81"), (right(420, "5,417.03"), 240, "5,417.03"),
        (60, 260, "Payments for purchase of property, plant and equipment"),
        (right(350, "(8.63)"), 271, "(8.63)"), (right(420, "(47.88)"), 271, "(47.88)"),
    ]  # fmt: skip
    words, text = _stmt_page(_STACKED_HEADER, extra)
    cols = find_period_columns(words, text)
    assert row_values(words, r"other equity - attributable to owners of the company", cols) == {
        "Q1FY2027": "5,270.81", "FY2026": "5,417.03",
    }  # fmt: skip
    rows = find_rows(words, r"payments for purchase of property, plant and equipment", cols)
    assert len(rows) == 1
    assert {p: w.text for p, w in rows[0].cells.items()} == {
        "Q1FY2027": "(8.63)",
        "FY2026": "(47.88)",
    }


def test_rows_use_the_nearest_header_above():
    # Two tables on one page: the second has its periods in a different order.
    second = [
        *_hdr(330, ["Fiscal 2024", "Fiscal 2025", "", ""]),
        (60, 350, "Net Worth"), (right(350, "2,301.30"), 350, "2,301.30"),
        (right(420, "4,901.38"), 350, "4,901.38"),
    ]  # fmt: skip
    words, text = _stmt_page(_STACKED_HEADER, second)
    cols = find_period_columns(words, text)
    assert row_values(words, r"net worth", cols) == {"FY2024": "2,301.30", "FY2025": "4,901.38"}


def test_no_header_no_columns():
    words, text = make_page([(60, 100, "Total Income"), (300, 100, "3,699.39")])
    assert find_period_columns(words, text) == []
    assert row_values(words, r"total income", []) == {}
