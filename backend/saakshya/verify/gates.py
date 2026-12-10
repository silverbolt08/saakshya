"""Gates 1-2: is the quote on the cited page, and is every digit of the value in the quote.

Pure functions, no I/O. Gate 2 is exact: no tolerance on numbers.
"""

import re
import unicodedata
from datetime import date
from decimal import Decimal, localcontext
from typing import Literal

from saakshya.domain import Unit

Scale = Literal["none", "thousand", "lakh", "million", "crore"]
SCALE_FACTOR: dict[str, int] = {
    "none": 1,
    "thousand": 10**3,
    "lakh": 10**5,
    "million": 10**6,
    "crore": 10**7,
}

_NUMERIC_UNITS = {
    Unit.INR_crore,
    Unit.INR_per_share,
    Unit.shares,
    Unit.percent,
    Unit.ratio,
    Unit.count,
}

_TRANSLATE = str.maketrans(
    {
        "�": "'",
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
        "–": "-",
        "—": "-",
    }
)


def normalise_text(s: str) -> str:
    """NFKC, unify apostrophes/quotes/dashes (U+FFFD counts as an apostrophe), collapse
    whitespace, casefold."""
    s = unicodedata.normalize("NFKC", s).translate(_TRANSLATE)
    return " ".join(s.split()).casefold()


# --- numbers -----------------------------------------------------------------------------

# Western grouping is tried first so 12,174,046 is not split as Indian "12,17" + ...
_NUM_RE = re.compile(
    r"(?P<open>\()?\s*"
    r"(?P<neg>(?<!\w)[-−])?\s*"
    r"(?:₹|Rs\.?|INR)?\s*"
    r"(?P<num>\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3}|\d+)"
    r"(?P<frac>\.\d+)?"
    r"(?P<close>\))?"
)


def parse_numbers(text: str) -> list[Decimal]:
    """All numbers in text, as exact Decimals (Indian or western grouping, -x, (x), rupee prefix)."""
    out: list[Decimal] = []
    for m in _NUM_RE.finditer(text):
        n = Decimal(m["num"].replace(",", "") + (m["frac"] or ""))
        if m["neg"] or (m["open"] and m["close"]):
            n = -n
        out.append(n)
    return out


def to_canonical(n: Decimal, scale: Scale, unit: Unit) -> Decimal:
    """Convert a number written at `scale` to the unit's canonical value, exactly."""
    with localcontext() as ctx:
        ctx.prec = 80
        v = n * SCALE_FACTOR[scale]
        if unit is Unit.INR_crore:
            v = v / 10**7
        return v


# --- gate 1 ------------------------------------------------------------------------------

_EDGE_PUNCT = ".,;:()[]\"'"


def _numeric_token_on_page(tok: str, page: str) -> bool:
    return re.search(rf"(?<!\d){re.escape(tok)}(?!\d)", page) is not None


def quote_on_page(quote: str, page_text: str, *, ocr: bool = False) -> bool:
    """Gate 1. Exact after normalisation; on OCR pages words are matched loosely (>= 90% in
    order) but every token containing a digit must still appear exactly."""
    q = normalise_text(quote)
    p = normalise_text(page_text)
    if not q:
        return False
    if not ocr:
        return q in p
    numeric: list[str] = []
    words: list[str] = []
    for tok in q.split():
        tok = tok.strip(_EDGE_PUNCT)
        if not tok:
            continue
        (numeric if any(c.isdigit() for c in tok) else words).append(tok)
    if not all(_numeric_token_on_page(t, p) for t in numeric):
        return False
    page_words = [t.strip(_EDGE_PUNCT) for t in p.split()]
    pos = found = 0
    for w in words:
        try:
            pos = page_words.index(w, pos) + 1
            found += 1
        except ValueError:
            continue
    return not words or found / len(words) >= 0.9


# --- gate 2 ------------------------------------------------------------------------------

_MONTHS = [
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
]  # fmt: skip

_DMY_NAME = re.compile(
    r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?[\s\-/.,]*([a-z]{3,9})\.?[\s\-/.,]*(\d{4})(?!\d)"
)
_MDY_NAME = re.compile(r"\b([a-z]{3,9})\.?\s*(\d{1,2})(?:st|nd|rd|th)?\s*,?\s*(\d{4})(?!\d)")
_DMY_NUM = re.compile(r"(?<![\d.])(\d{1,2})[\-/.](\d{1,2})[\-/.](\d{4})(?!\d)")


def _month_from_word(w: str) -> int | None:
    if len(w) < 3:
        return None
    for i, name in enumerate(_MONTHS, start=1):
        if name.startswith(w) or (w == "sept" and i == 9):
            return i
    return None


def _date_in_quote(value: str, quote: str) -> bool:
    d = date.fromisoformat(value)
    q = normalise_text(quote)
    for m in _DMY_NAME.finditer(q):
        if (int(m[1]), _month_from_word(m[2]), int(m[3])) == (d.day, d.month, d.year):
            return True
    for m in _MDY_NAME.finditer(q):
        if (int(m[2]), _month_from_word(m[1]), int(m[3])) == (d.day, d.month, d.year):
            return True
    for m in _DMY_NUM.finditer(q):
        if (int(m[1]), int(m[2]), int(m[3])) == (d.day, d.month, d.year):
            return True
    return False


def value_in_quote(value: str, unit: Unit, quote: str, scale: Scale = "none") -> bool:
    """Gate 2. Numeric: value equals some number in the quote after scaling, exactly.
    Date: day, month and year all present. Text: normalised substring."""
    if unit in _NUMERIC_UNITS:
        target = Decimal(value)
        return any(to_canonical(n, scale, unit) == target for n in parse_numbers(quote))
    if unit is Unit.date:
        return _date_in_quote(value, quote)
    return normalise_text(value) in normalise_text(quote)
