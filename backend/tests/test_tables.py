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
        ("Quarter ended June 30, 2026", "Q1FY2027"),
        ("As at June 30, 2026", "Q1FY2027"),
        ("Three months ended September 30, 2026", "Q2FY2027"),
        ("Three months ended December 31, 2025", "Q3FY2026"),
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
        # a stub date is a quarter only when the header says so ("As at June 30" is the
        # Q1 balance-sheet date RHPs print beside "three months ended June 30")
        ("June 30, 2026", None),
        ("Period ended June 30, 2026", None),
        ("September 30, 2026", None),
        ("December 31, 2025", None),
        ("Period ended December 31, 2025", None),
        ("Period ended September 30, 2026", None),
        ("As at September 30, 2026", None),
        ("As at December 31, 2025", None),
        # not the issuer's reported figures
        ("Pro forma March 31, 2026", None),
        ("Proforma Fiscal 2026", None),
        ("Pro-forma for the year ended March 31, 2026", None),
        ("Standalone As at March 31, 2024", None),
        ("Projected Fiscal 2027", None),
        ("Estimated March 31, 2027", None),
        ("Unaudited three months ended June 30, 2026", None),
        ("2025-27", None),
        ("March 31, 2026 and March 31, 2025", None),
        ("Fiscal 2026 Fiscal 2025", None),
        ("Fiscal 2025 March 31, 2026", None),
        # numeric dd-mm-yyyy quarter ends (SME restated annexures), same rules as written dates
        ("31-03-2026", "FY2026"),
        ("As At 31-03-2025", "FY2025"),
        ("As At 30-06-2026", "Q1FY2027"),
        ("30/06/2026", None),  # bare stub date
        ("For the three months ended 30.06.2026", "Q1FY2027"),
        ("For the year ended on 30-06-2026", None),
        ("As at 15-06-2026", None),  # not a quarter end
        ("31-03-2026 31-03-2025", None),
        ("2025-26 31-03-2026", "FY2026"),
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
        ("(₹ in Cr.)", "crore"),
        ("(₹ in lacs)", "lakh"),
        ("(Rs. in lac)", "lakh"),
        ("(₹ '000)", "thousand"),
        ("(₹ in ’000)", "thousand"),
        ("(INR mn)", "million"),
        ("(in ₹)", "none"),
        # an EPS row's face value is not the table's unit (Mehta Hitech RHP p.416)
        ("(All amount in Rs. millions, unless otherwise stated) ... (Face value INR 10 per share)",
         "million"),
        ("(₹ in million) ... (face value of ₹ 2 each)", "million"),
        # conflicting, unresolved or absent -> None
        ("(₹ in million) ... (₹ in lacs)", None),
        ("(₹ in million) and a fee of (₹ [●] million)", None),
        ("(₹ in million) (in USD million)", "million"),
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
        # leading list markers are not part of the name (Mehta Hitech RHP p.99)
        ("I. Revenue from Operations", "revenue from operations", None),
        ("III. Total Income (I + II)", "total income", None),
        ("IX. Profit/(Loss) Before Tax (VII-VIII)", "profit/(loss) before tax", None),
        ("(a) Current Tax", "current tax", None),
        ("A. Cash flow from operating activities", "cash flow from operating activities", None),
        ("1. Revenue", "revenue", None),
        # ...but a word that only looks like one stays
        ("Mix of products", "mix of products", None),
        ("I-T refunds", "i-t refunds", None),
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


def test_columns_numeric_dates():
    # SME restated annexures head columns "30-06-2026 31-03-2026 ..." under "For the three
    # months ended" / "For the year ended"
    header = [
        *_hdr(120, ["For the three", "For the year", "For the year", "For the year"]),
        *_hdr(130, ["months ended", "ended", "ended", "ended"]),
        *_hdr(140, ["30-06-2026", "31-03-2026", "31-03-2025", "31-03-2024"]),
        (60, 140, "Particulars"),
    ]  # fmt: skip
    words, text = _stmt_page(header)
    cols = find_period_columns(words, text)
    assert [c.period for c in cols] == ["Q1FY2027", "FY2026", "FY2025", "FY2024"]
    assert row_values(words, r"revenue from operations", cols)["FY2025"] == "4,690.80"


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
        (right(490, "4,894.05"), 240, "4,894.05"), (right(560, "1,689.87"), 240, "1,689.87"),
        (60, 260, "Payments for purchase of property, plant and equipment"),
        (right(350, "(8.63)"), 271, "(8.63)"), (right(420, "(47.88)"), 271, "(47.88)"),
        (right(490, "(216.10)"), 271, "(216.10)"), (right(560, "(26.85)"), 271, "(26.85)"),
    ]  # fmt: skip
    words, text = _stmt_page(_STACKED_HEADER, extra)
    cols = find_period_columns(words, text)
    assert row_values(words, r"other equity - attributable to owners of the company", cols) == {
        "Q1FY2027": "5,270.81", "FY2026": "5,417.03", "FY2025": "4,894.05", "FY2024": "1,689.87",
    }  # fmt: skip
    rows = find_rows(words, r"payments for purchase of property, plant and equipment", cols)
    assert len(rows) == 1
    assert {p: w.text for p, w in rows[0].cells.items()} == {
        "Q1FY2027": "(8.63)",
        "FY2026": "(47.88)",
        "FY2025": "(216.10)",
        "FY2024": "(26.85)",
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


def test_a_later_table_does_not_inherit_periods():
    # FY table, a prose line, then a capitalisation table headed "Pre-Offer | As adjusted":
    # its rows must not be read against the FY header above.
    extra = [
        (60, 240, "The following table sets forth our capitalisation as at June 30, 2026 on the basis"),
        (300, 262, "Pre-Offer"), (370, 262, "As adjusted"),
        (60, 280, "Total Borrowings"),
        (right(420, "963.58"), 280, "963.58"), (right(490, "963.58"), 280, "963.58"),
    ]  # fmt: skip
    words, text = _stmt_page(_STACKED_HEADER, extra)
    cols = find_period_columns(words, text)
    assert row_values(words, r"total income", cols)["FY2026"] == "3,699.39"
    assert row_values(words, r"total borrowings", cols) == {}


def test_header_row_alone_ends_the_table():
    extra = [
        *_hdr(240, ["Pre-Offer", "As adjusted", "", ""]),
        (60, 254, "Total Borrowings"),
        (right(350, "963.58"), 254, "963.58"), (right(420, "963.58"), 254, "963.58"),
    ]  # fmt: skip
    words, text = _stmt_page(_STACKED_HEADER, extra)
    assert row_values(words, r"total borrowings", find_period_columns(words, text)) == {}


def test_a_large_vertical_gap_ends_the_table():
    extra = [(60, 400, "Total Borrowings"), (right(350, "963.58"), 400, "963.58")]
    words, text = _stmt_page(_STACKED_HEADER, extra)
    assert row_values(words, r"total borrowings", find_period_columns(words, text)) == {}


_FIVE = [330, 400, 470, 540, 610]


def _five_col_page(stub_phrase_x: tuple[float, float]):
    """Q1 2026 | Q1 2025 | FY2026 | FY2025 | FY2024: one "Three months ended June 30," phrase
    over the first two bare years, one "Fiscal" over the last three."""
    x0, x1 = stub_phrase_x
    del x1  # the phrase is set at 9pt; x0 alone decides which year columns it overlaps
    items = [
        (60, 50, "SUMMARY"),
        (60, 64, "(₹ in million)"),
        (x0, 112, "Three months ended June 30,"),
    ]
    items += [(530, 112, "Fiscal")]
    items += [
        (right(x, y), 124, y)
        for x, y in zip(_FIVE, ["2026", "2025", "2026", "2025", "2024"], strict=True)
    ]
    items += [(60, 144, "Total Income")]
    vals = ["373.24", "301.00", "3,699.39", "4,743.90", "4,318.96"]
    items += [(right(x, v), 144, v) for x, v in zip(_FIVE, vals, strict=True)]
    return make_page(items, width=700)


def test_stub_pair_layout_is_never_mislabelled():
    expected = {"Q1FY2027": "373.24", "Q1FY2026": "301.00", "FY2026": "3,699.39",
                "FY2025": "4,743.90", "FY2024": "4,318.96"}  # fmt: skip
    # phrase spanning both stub years: every value in its own period
    words, text = _five_col_page((300, 420))
    got = row_values(words, r"total income", find_period_columns(words, text))
    assert got == expected
    # phrase over the first stub year only: the second "2025" would read as Fiscal 2025,
    # clashing with the real FY2025 column, so the block is refused (or each value is right)
    words, text = _five_col_page((250, 370))
    got = row_values(words, r"total income", find_period_columns(words, text))
    assert all(expected[p] == v for p, v in got.items())


def _basis_page(labels, caption="RESTATED STATEMENT OF ASSETS AND LIABILITIES"):
    """Caption just above the header, a basis line over each column, the stacked dates."""
    items = [(60, 50, "TONBO"), (60, 64, "(₹ in million)"), (60, 98, caption)]
    items += _hdr(110, labels)
    items += _hdr(120, ["As at", "As at", "As at", "As at"])
    items += _hdr(130, ["June 30, 2026", "March 31, 2026", "March 31, 2025", "March 31, 2024"])
    items += [(60, 150, "Total Assets")]
    vals = ["7,828.65", "7,824.98", "7,263.58", "5,746.81"]
    items += [(right(x1, v), 150, v) for x1, v in zip(_COLS, vals, strict=True)]
    return make_page(items)


def test_mixed_basis_block_keeps_standalone_column_and_labels_basis():
    words, text = _basis_page(["Consolidated", "Consolidated", "Consolidated", "Standalone"])
    cols = find_period_columns(words, text)
    assert [(c.period, c.basis) for c in cols] == [
        ("Q1FY2027", "consolidated"), ("FY2026", "consolidated"),
        ("FY2025", "consolidated"), ("FY2024", "standalone"),
    ]  # fmt: skip
    rows = find_rows(words, r"total assets", cols)
    assert rows[0].cells["FY2024"].text == "5,746.81"
    assert rows[0].basis == {
        "Q1FY2027": "consolidated", "FY2026": "consolidated",
        "FY2025": "consolidated", "FY2024": "standalone",
    }  # fmt: skip


def test_standalone_only_block_is_refused():
    words, text = _basis_page(["Standalone", "Standalone", "Standalone", "Standalone"])
    assert find_period_columns(words, text) == []


def test_standalone_column_needs_a_consolidated_column_or_caption():
    words, text = _basis_page(["", "", "", "Standalone"])
    cols = find_period_columns(words, text)
    assert [(c.period, c.basis) for c in cols] == [
        ("Q1FY2027", None),
        ("FY2026", None),
        ("FY2025", None),
    ]
    words, text = _basis_page(
        ["", "", "", "Standalone"], "RESTATED CONSOLIDATED STATEMENT OF ASSETS"
    )
    cols = find_period_columns(words, text)
    assert [(c.period, c.basis) for c in cols][-1] == ("FY2024", "standalone")


def test_consolidated_inside_a_sentence_does_not_admit_standalone_columns():
    note = "The following figures are not comparable with our Restated Consolidated Financial Information."
    words, text = _basis_page(["Standalone", "Standalone", "Standalone", "Standalone"], note)
    assert find_period_columns(words, text) == []
    words, text = _basis_page(["", "", "", "Standalone"], note)
    assert "FY2024" not in {c.period for c in find_period_columns(words, text)}


def test_standalone_statement_title_makes_every_column_standalone_and_refused():
    words, text = _basis_page(
        ["", "", "", ""], "RESTATED STANDALONE STATEMENT OF ASSETS AND LIABILITIES"
    )
    assert find_period_columns(words, text) == []
    # a consolidated column header still admits the block
    words, text = _basis_page(
        ["Consolidated", "Consolidated", "Consolidated", "Standalone"],
        "RESTATED STANDALONE AND CONSOLIDATED STATEMENT OF ASSETS",
    )
    assert [c.basis for c in find_period_columns(words, text)] == [
        "consolidated", "consolidated", "consolidated", "standalone",
    ]  # fmt: skip


def test_label_only_title_line_ends_the_table_unless_a_full_row_follows():
    extra = [
        (60, 220, "Capitalisation Statement"),
        (60, 234, "Total Borrowings"),
        (right(350, "963.58"), 234, "963.58"), (right(420, "970.00"), 234, "970.00"),
    ]  # fmt: skip
    words, text = _stmt_page(_STACKED_HEADER, extra)
    cols = find_period_columns(words, text)
    assert row_values(words, r"total borrowings", cols) == {}
    # a section heading followed by a full row is still inside the table
    extra = [
        (60, 220, "Current assets"),
        (60, 234, "Total Borrowings"),
        *[
            (right(x1, v), 234, v)
            for x1, v in zip(_COLS, ["1.00", "2.00", "-", "4.00"], strict=True)
        ],
    ]
    words, text = _stmt_page(_STACKED_HEADER, extra)
    assert row_values(words, r"total borrowings", find_period_columns(words, text)) == {
        "Q1FY2027": "1.00", "FY2026": "2.00", "FY2024": "4.00",
    }  # fmt: skip


def test_label_only_line_needs_every_value_to_overlap_its_column():
    # the last value overhangs its column (overlaps nothing): it is only "nearest" to FY2024, so
    # the row does not prove the table continues past a label-only line
    extra = [
        (60, 220, "Segment information"),
        (60, 234, "Total Borrowings"),
        *[
            (right(x1 + (30 if x1 == _COLS[-1] else 0), v), 234, v)
            for x1, v in zip(_COLS, ["9.00", "8.00", "7.00", "6.00"], strict=True)
        ],
    ]
    words, text = _stmt_page(_STACKED_HEADER, extra)
    cols = find_period_columns(words, text)
    assert row_values(words, r"total borrowings", cols) == {}


def _p332_page(headings, title="RESTATED CONSOLIDATED STATEMENT OF ASSETS AND LIABILITIES"):
    """Header words at the x positions printed on RHP p.332: a basis word over FY2026 and
    over FY2024 only, "As at" and the dates stacked above/below under all four columns."""
    items = [(65, 100, title)]
    items += [(x, 136, t) for x, t in headings]
    for x, y, t in [(310, 146, "As at"), (362, 146, "As at"), (419, 146, "As at"), (478, 146, "As at"),
                    (305, 157, "June 30,"), (354, 157, "March 31,"), (411, 157, "March 31,"),
                    (471, 157, "March 31,"),
                    (311, 167, "2026"), (363, 167, "2026"), (420, 167, "2025"), (480, 167, "2024"),
                    (65, 162, "Particulars")]:  # fmt: skip
        items.append((x, y, t))
    items += [(65, 190, "Total Assets")]
    items += [(x, 190, v) for x, v in [(317, "7,828.65"), (372, "7,824.98"), (430, "7,263.58"),
                                       (494, "5,746.81")]]  # fmt: skip
    return make_page(items)


def test_basis_heading_spans_its_columns():
    words, text = _p332_page([(351, "Consolidated"), (474, "Standalone")])
    cols = find_period_columns(words, text)
    assert [(c.period, c.basis) for c in cols] == [
        ("Q1FY2027", "consolidated"), ("FY2026", "consolidated"),
        ("FY2025", "consolidated"), ("FY2024", "standalone"),
    ]  # fmt: skip
    rows = find_rows(words, r"total assets", cols)
    assert rows[0].basis["Q1FY2027"] == "consolidated"


def test_single_basis_heading_applies_to_whole_block():
    words, text = _p332_page([(351, "Consolidated")])
    cols = find_period_columns(words, text)
    assert len(cols) == 4 and {c.basis for c in cols} == {"consolidated"}


def test_no_basis_heading_leaves_none():
    words, text = _p332_page([])
    cols = find_period_columns(words, text)
    assert len(cols) == 4 and {c.basis for c in cols} == {None}


def test_year_only_headers_cover_right_aligned_values_p417():
    """RHP p.417: the year words (358-376, 421-439) are narrower than the values under them
    (361-393, 440-456); the table must still read as full, so ROCE is found."""
    items = [(65, 160, "Particulars")]
    items += [(220, 173, "As of/ For the three months"), (245, 184, "ended June 30,")]
    items += [(360, 173, "As of/ For the year ended March 31,")]  # one phrase over 3 columns
    items += [(264, 195, "2026"), (358, 195, "2026"), (421, 195, "2025"), (483, 195, "2024")]
    items += [(77, 206, "Revenue from Operations(1)")]  # label wraps: next line has cells
    items += [(77, 217, "Revenue Growth %")]
    items += [(right(x1, v, 8), 217, v) for x1, v in [(330, "NA"), (393, "(22.69)"),
                                                   (456, "9.55"), (518, "342.22")]]  # fmt: skip
    items += [(77, 228, "ROCE %(9)")]
    items += [(right(x1, v, 8), 228, v) for x1, v in [(331, "(4.31)*"), (393, "14.54"),
                                                   (456, "27.41"), (518, "67.76")]]  # fmt: skip
    words, text = make_page(items, size=8)
    cols = find_period_columns(words, text)
    assert [c.period for c in cols] == ["Q1FY2027", "FY2026", "FY2025", "FY2024"]
    assert row_values(words, r"\bROCE\b", cols)["FY2026"] == "14.54"


def test_lone_standalone_heading_does_not_tag_columns_to_its_left():
    words, text = _p332_page([(474, "Standalone")], title="SELECTED FINANCIAL INFORMATION")
    cols = find_period_columns(words, text)
    # the Standalone column is refused (no consolidated beside it); the rest stay untagged
    assert [(c.period, c.basis) for c in cols] == [
        ("Q1FY2027", None), ("FY2026", None), ("FY2025", None),
    ]  # fmt: skip


def test_lone_standalone_heading_under_consolidated_title_leaves_leading_consolidated():
    words, text = _p332_page([(474, "Standalone")])
    cols = find_period_columns(words, text)
    assert [(c.period, c.basis) for c in cols] == [
        ("Q1FY2027", "consolidated"), ("FY2026", "consolidated"),
        ("FY2025", "consolidated"), ("FY2024", "standalone"),
    ]  # fmt: skip
