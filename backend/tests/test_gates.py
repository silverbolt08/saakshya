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
    assert not value_in_quote("852.18", Unit.INR_crore, "852.13")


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
