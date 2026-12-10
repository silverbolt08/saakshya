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
# A number must not be glued to a letter/digit/dot/comma before it, nor continue with
# ".d" / ",d" / a digit after it (that rejects 1,2345 and dotted dates like 15.10.2026).
_NUM_RE = re.compile(
    r"(?:(?P<open>\()\s*)?"
    r"(?P<neg>(?<!\w)-)?"
    r"(?:(?<![\w.,])(?:\u20b9|Rs\.?|INR)\s*|(?<![\w.,]))"
    r"(?P<num>\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3}|\d+)"
    r"(?P<frac>\.\d+)?"
    r"(?!\d|[.,]\d)"
    r"(?:\s*(?P<close>\)))?"
)
_DASHES = str.maketrans({"\u2013": "-", "\u2014": "-", "\u2212": "-"})


def parse_numbers(text: str) -> list[Decimal]:
    """All numbers in text, as exact Decimals (Indian or western grouping, -x, (x), rupee prefix).

    A minus must touch the digits ("Revenue - 5" is +5). A bracketed number is negative, except a
    bare 1-2 digit integer like "(1)", which is a footnote marker and yields nothing.
    """
    out: list[Decimal] = []
    text = text.translate(_DASHES)
    for m in _NUM_RE.finditer(text):
        if m["open"] and not m["close"] and ")" not in text[m.end() :]:
            continue  # "(3,000.10" cut before its bracket closes: sign is ambiguous
        if m["close"] and not m["open"] and "(" not in text[: m.start()]:
            continue  # "3,000.10)" cut after its bracket opened: sign is ambiguous
        bracketed = bool(m["open"] and m["close"])
        if bracketed and not m["frac"] and "," not in m["num"] and len(m["num"]) <= 2:
            continue
        n = Decimal(m["num"].replace(",", "") + (m["frac"] or ""))
        if m["neg"] or bracketed:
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
_HYPHEN_BREAK = re.compile(r"(?<=[A-Za-z])-[ \t]*\n\s*(?=[a-z])")


_OPENERS = "(-\u2013\u2014\u2212"


def _cut(q: str, p: str, start: int, *, brackets: bool) -> bool:
    """True if q found at p[start:start+len(q)] is cut out of a longer number (or a bracketed or
    signed one): preceded by a digit, by ".d" / ",d", or (with `brackets`) by an opening bracket
    or minus; or followed by a digit, ".d", ",d" or (with `brackets`) a closing bracket."""
    end = start + len(q)
    before = p[start - 1] if start else ""
    before2 = p[start - 2] if start > 1 else ""
    after = p[end : end + 2]
    if before.isdigit():
        return True
    if q[0].isdigit():
        if before in ".," and before2.isdigit():
            return True
        if brackets and before and before in _OPENERS:
            return True
    if q[-1].isdigit() and after:
        if after[0].isdigit() or (after[0] in ".," and after[1:].isdigit()):
            return True
        if brackets and after[0] == ")":
            return True
    return False


def _numeric_token_on_page(tok: str, page: str) -> bool:
    for m in re.finditer(re.escape(tok), page):
        if not _cut(tok, page, m.start(), brackets=False):
            return True
    return False


def _found_exact(q: str, p: str) -> bool:
    """q occurs in p without being cut out of a longer number."""
    start = p.find(q)
    while start != -1:
        if not _cut(q, p, start, brackets=True):
            return True
        start = p.find(q, start + 1)
    return False


def quote_on_page(quote: str, page_text: str, *, ocr: bool = False) -> bool:
    """Gate 1. Exact after normalisation (also trying the page with line-end hyphenation joined);
    on OCR pages words are matched loosely (>= 90% in order) but every token containing a digit
    must still appear exactly."""
    q = normalise_text(quote)
    p = normalise_text(page_text)
    if not q:
        return False
    if not ocr:
        if _found_exact(q, p):
            return True
        return _found_exact(q, normalise_text(_HYPHEN_BREAK.sub("", page_text)))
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


def _text_in_quote(value: str, quote: str) -> bool:
    """Normalised value at token boundaries (not glued to a word char, + or -) inside the quote.
    A value of 1-2 characters (a rating such as "A") must also match case exactly."""
    v = normalise_text(value)
    if not v:
        return False
    flags = 0
    if len(v) <= 2:
        v = " ".join(unicodedata.normalize("NFKC", value).translate(_TRANSLATE).split())
        q = " ".join(unicodedata.normalize("NFKC", quote).translate(_TRANSLATE).split())
    else:
        q = normalise_text(quote)
    return re.search(rf"(?<![\w+\-]){re.escape(v)}(?![\w+\-])", q, flags) is not None


def value_in_quote(value: str, unit: Unit, quote: str, scale: Scale = "none") -> bool:
    """Gate 2. Numeric: value equals some number in the quote after scaling, exactly.
    Date: day, month and year all present. Text: normalised substring."""
    if unit in _NUMERIC_UNITS:
        target = Decimal(value)
        return any(to_canonical(n, scale, unit) == target for n in parse_numbers(quote))
    if unit is Unit.date:
        return _date_in_quote(value, quote)
    return _text_in_quote(value, quote)


def ocr_engines_agree(value: str, unit: Unit, scale: Scale, text_b: str) -> bool:
    """Dual-reading check: the second OCR engine's text must also contain the value, with
    exactly the same exactness as gate 2 (no fuzzy matching of numbers).

    Superseded in the pipeline by score.py's region-narrowed check; kept for direct use.

    Page-level check: a match anywhere in `text_b` passes, so a later verifier should narrow
    B's text to the quote's region. Callers must treat `Page.ocr_b_confidence is None` as
    "no engine-B reading" (n/a), not as disagreement."""
    return value_in_quote(value, unit, text_b, scale)
