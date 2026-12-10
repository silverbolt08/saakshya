from decimal import Decimal

import pytest

from saakshya.domain import Unit
from saakshya.verify.gates import (
    normalise_text,
    parse_numbers,
    quote_on_page,
    to_canonical,
    value_in_quote,
)


def test_parse_numbers_indian_and_western_grouping():
    assert parse_numbers("₹ 1,21,74,046 and 12,174,046") == [Decimal(12174046)] * 2


def test_parse_numbers_brackets_minus_decimals():
    assert parse_numbers("(123.45)") == [Decimal("-123.45")]
    assert parse_numbers("loss of -5.5 and Rs. 10") == [Decimal("-5.5"), Decimal(10)]
    assert parse_numbers("15-10-2026") == [Decimal(15), Decimal(10), Decimal(2026)]


def test_to_canonical_exact():
    assert to_canonical(Decimal("8521.83"), "million", Unit.INR_crore) == Decimal("852.183")
    assert to_canonical(Decimal(5), "crore", Unit.shares) == Decimal(50000000)


def test_gate2_million_to_crore():
    q = "Total 8,521.83"
    assert value_in_quote("852.183", Unit.INR_crore, q, "million")
    assert not value_in_quote("852.18", Unit.INR_crore, q, "million")
    assert not value_in_quote("852.183", Unit.INR_crore, q, "none")
    assert not value_in_quote("852.13", Unit.INR_crore, q, "million")


def test_gate2_percent_and_shares():
    assert value_in_quote("26.5", Unit.percent, "holding of 26.50%")
    assert value_in_quote("12174046", Unit.shares, "up to 1,21,74,046 Equity Shares")


@pytest.mark.parametrize(
    "q",
    [
        "October 15, 2026",
        "15 October 2026",
        "15-Oct-2026",
        "15.10.2026",
        "15/10/2026",
        "15th October, 2026",
    ],
)
def test_gate2_date_formats(q):
    assert value_in_quote("2026-10-15", Unit.date, q)


@pytest.mark.parametrize(
    "q", ["October 16, 2026", "15 October 2025", "October 2026", "15 Nov 2026"]
)
def test_gate2_date_needs_all_parts(q):
    assert not value_in_quote("2026-10-15", Unit.date, q)


def test_gate2_text_substring():
    assert value_in_quote("Tonbo Imaging", Unit.text, "the  TONBO\nImaging India Limited")
    assert not value_in_quote("Tonbo Imaging", Unit.text, "Tonbo Industries")


def test_normalise_text():
    assert normalise_text("Co�s  ’X’ – Y\n") == "co's 'x' - y"


def test_gate1_line_break_and_apostrophes():
    page = "Offer for Sale: Up to 12,174,046 Equity Shares by the Selling Shareholders"
    assert quote_on_page("Offer for Sale: Up to\n12,174,046 Equity Shares", page)
    assert quote_on_page("Company’s plan", "the Company's plan")
    assert quote_on_page("Company�s plan", "the Company’s plan")
    assert not quote_on_page("Offer for Sale: Up to 12,174,047 Equity Shares", page)


def test_gate1_ocr_word_typo_ok_digit_typo_fails():
    page = "the company shall invest not more than 50 crore in any single initial public offer ok"
    quote = "the company shall invest not more than 50 crore in any single initial public offer"
    assert quote_on_page(quote, page, ocr=True)
    typo_word = quote.replace("company", "cornpany").replace("invest", "invesl")
    assert not quote_on_page(typo_word, page, ocr=False)
    assert quote_on_page(typo_word.replace("invesl", "invest"), page, ocr=True)
    assert not quote_on_page(quote.replace("50", "58"), page, ocr=True)


def test_gate1_digit_boundaries():
    assert not quote_on_page("5 crore", "invest 15 crore")
    assert quote_on_page("5 crore", "invest 5 crore")
    assert quote_on_page("5 crore", "invest 15 crore and 5 crore more")
    assert not quote_on_page("Total 8,521.83", "Total 8,521.834")
    assert not quote_on_page("Total 8,521.83", "Total 8,521.83,5")
    assert quote_on_page("Total 8,521.83", "Total 8,521.83. Next")


def test_gate1_hyphenation():
    assert quote_on_page("investment plan", "the inves-\ntment plan")


def test_dash_variants_are_minus():
    for d in ("\u2013", "\u2014", "\u2212", "-"):
        assert parse_numbers(f"{d}5.5") == [Decimal("-5.5")]
    assert not value_in_quote("5.5", Unit.percent, "\u20135.5")
    assert value_in_quote("-5.5", Unit.percent, "\u20135.5")


def test_spurious_signs():
    assert parse_numbers("Revenue - 5") == [Decimal(5)]
    assert parse_numbers("2023 - 24") == [Decimal(2023), Decimal(24)]
    assert parse_numbers("FY 2023-24") == [Decimal(2023), Decimal(24)]
    assert parse_numbers("(1)") == []
    assert parse_numbers("note (12) here") == []
    assert parse_numbers("(123)") == [Decimal(-123)]
    assert parse_numbers("(1,234)") == [Decimal(-1234)]
    assert parse_numbers("(123.45)") == [Decimal("-123.45")]
    assert parse_numbers("(5 shares)") == [Decimal(5)]


def test_leading_dot_and_dotted_dates():
    assert parse_numbers(".5") == []
    assert Decimal("15.1") not in parse_numbers("15.10.2026")
    assert Decimal(15) not in parse_numbers("15.10.2026")
    assert not value_in_quote("15.1", Unit.INR_crore, "15.10.2026")
    assert parse_numbers("ends 83.") == [Decimal(83)]


def test_glued_letters_and_bad_grouping():
    assert parse_numbers("Q1FY2027 FY2026") == []
    assert parse_numbers("1,2345") == []


def test_currency_prefix_without_space():
    assert parse_numbers("Rs.700") == [Decimal(700)]
    assert parse_numbers("Rs.1,000") == [Decimal(1000)]
    assert parse_numbers("INR 5 and \u20b95") == [Decimal(5), Decimal(5)]
    assert parse_numbers("(Rs.700)") == [Decimal(-700)]
    assert parse_numbers("15.10.2026") == []
    assert parse_numbers(".5") == []


def test_gate1_cut_numbers_rejected():
    assert not quote_on_page("5 per cent", "margin 2.5 per cent")
    assert not quote_on_page("500.25 crore", "total 1,500.25 crore")
    assert not quote_on_page("3,000.10) million", "loss (3,000.10) million")
    assert not quote_on_page("5 crore", "loss -5 crore")
    assert not quote_on_page("loss 3,000.10", "loss 3,000.10) million")
    assert quote_on_page("(3,000.10) million", "loss (3,000.10) million")
    assert quote_on_page("5 per cent", "margin 5 per cent")


def test_parse_numbers_unbalanced_brackets_ambiguous():
    assert parse_numbers("3,000.10)") == []
    assert parse_numbers("(3,000.10") == []
    assert parse_numbers("(3,000.10)") == [Decimal("-3000.10")]


def test_gate2_text_token_boundaries():
    assert not value_in_quote("BBB", Unit.text, "BBB+/Stable")
    assert value_in_quote("BBB+", Unit.text, "rating of BBB+/Stable")
    assert not value_in_quote("A", Unit.text, "a long term rating")
    assert value_in_quote("A", Unit.text, "rated A (stable)")
    assert value_in_quote("Crisil Ratings Limited", Unit.text, "by Crisil Ratings Limited. A x")


def test_hyphen_retry_keeps_table_dashes():
    assert not quote_on_page("Revenue 12.5", "Revenue\n-\n12.5")
    assert quote_on_page("investment plan", "the inves-\ntment plan")


def test_ocr_numeric_tokens_whole():
    assert not quote_on_page("total 500.25 crore", "total 1,500.25 crore", ocr=True)
    assert not quote_on_page("margin 5 per cent", "margin 2.5 per cent", ocr=True)
    assert quote_on_page("total 500.25 crore", "total 500.25 crore", ocr=True)


def test_ocr_engines_agree_is_exact():
    from saakshya.verify.gates import ocr_engines_agree

    assert ocr_engines_agree("852.18", Unit.INR_crore, "crore", "Total 852.18 crore")
    assert not ocr_engines_agree("852.18", Unit.INR_crore, "crore", "Total 852.13 crore")
    assert not ocr_engines_agree("852.18", Unit.INR_crore, "crore", "1852.18 crore")
    assert ocr_engines_agree("852.18", Unit.INR_crore, "crore", "Total 852.18 crore")
