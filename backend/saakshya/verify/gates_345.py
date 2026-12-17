"""Gates 3-5: right row / period column / unit, the arithmetic holds, independent sources agree.

Pure functions over candidates and pages, no I/O except `load_validators`. A gate that cannot
apply returns "n/a" (it counts as passed, spec §0 A2). Every check is fail-closed: when the
geometry cannot place a number, the answer is "fail", never a guess.

Gate 3 (one result, from three checks; any fail -> fail, else any pass -> pass, else n/a):

A model-supplied row label is evidence only if it occurs on the cited page (exact after
normalisation); otherwise gate 3 ignores it. It may name the field, but never supplies a
pre/post-offer qualifier. Phrases that contain the label but mean something else (catalog
`other_senses`, "Registrar of Companies", "Promoter Group") never name the field.

- **Row.** A text value (any extractor) fails when it carries the field's label or alias, a
  "Label: " prefix, one of the field's `value_prefixes` ("Registrar KFin ..."), or a lead-in
  ("as follows", "are:", "is:"), or is the whole quote that names the field: the value must
  be the part after the label. Otherwise n/a for text and date fields (LLM text reads must
  also come from a short quote naming the field), and for point-in-time numbers (prose quotes
  such as "Offer for Sale of up to 12,174,046 Equity Shares" have no row). It fails when the
  quote is longer than 400 characters and the row label does not name the field (a paragraph
  cannot locate a row). For period fields the number itself must sit on the field's row, not merely
  be quoted next to the field's name (a two-row quote does not pass):
  1. a cell of a row the Task 5 table geometry (`find_rows`, with the label regexes the rule
     extractor uses) finds for the field's label or aliases; or
  2. only when the number is not inside any table: the visual line it is on names the field
     (the words left of it, or the line above when it has none), with nothing but connector
     words ("was", "for Fiscal 2026", "₹", "million", ...) between the name and the number,
     so "Revenue ... increased by ₹1,000 million" is not the revenue.
  A number inside a table but not in a cell of the field's row (another row, or a cell the
  geometry refused as ambiguous) fails. Pages titled as a cash-flow statement only hold the
  cash-flow fields (as in the rule extractor).
- **Period.** n/a for point-in-time fields. In case 1 the cell's column must carry the
  candidate's period; a number under another period's column fails. In case 2 the quote must
  name exactly the candidate's period (`period_label(quote)`: "for Fiscal 2026", "as at March
  31, 2026") and the number must be the only amount-like number on its line (a column-less
  row of several amounts cannot say which one belongs to the period). So a period field on a
  page with no detectable period columns fails unless its quote names the period.
- **Unit.** ₹-crore amounts: the scale the number is written in is the row's own unit if its
  label states one, else the page's `unit_scale`; the candidate's scale must equal it. When
  neither states a unit, the quote must ("3,626.48 million", "(₹ in million)"); else it fails,
  because a 10x or 10^6x scale error could not be seen. Share counts: a scale other than
  "none" must be stated next to the number in the quote. Per-share, percent, ratio and count
  values must have scale "none" (else fail; n/a otherwise). Text and date fields: n/a.
"""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from saakshya.catalog import FieldCatalog, FieldSpec
from saakshya.domain import Unit
from saakshya.extract.rules import CASH_FLOW_FIELDS, CASH_FLOW_PAGE, label_regex, row_scale
from saakshya.extract.tables import (
    NIL,
    Column,
    Line,
    block_end,
    clean_label,
    find_period_columns,
    find_rows,
    group_lines,
    header_blocks,
    period_label,
    scale_key,
    unit_scale,
    word_height,
)
from saakshya.models import FieldCandidate, Page
from saakshya.parse.types import WordBox
from saakshya.verify.gates import (
    _DMY_NAME,
    _DMY_NUM,
    _MDY_NAME,
    _month_from_word,
    normalise_text,
    parse_numbers,
    quote_on_page,
    to_canonical,
)

Result = Literal["pass", "fail", "n/a"]
LONG_QUOTE = 400  # characters: a longer quote is a paragraph, which cannot locate a row
_NON_NUMERIC_UNITS = {Unit.text, Unit.date}


@dataclass(frozen=True)
class GateResult:
    gate: int
    result: Result
    detail: str

    @property
    def passed(self) -> bool:
        """A gate that cannot apply counts as passed (spec §0 A2)."""
        return self.result != "fail"

    def as_dict(self) -> dict:
        return {"gate": self.gate, "result": self.result, "detail": self.detail}


def _combine(gate: int, checks: list[tuple[str, Result, str]]) -> GateResult:
    results = [r for _, r, _ in checks]
    overall: Result = "fail" if "fail" in results else "pass" if "pass" in results else "n/a"
    detail = "; ".join(f"{name} {r}: {d}" if d else f"{name} {r}" for name, r, d in checks)
    return GateResult(gate, overall, detail)


def same_value(a: str | None, b: str | None, unit: Unit) -> bool:
    """Exact canonical equality: Decimal for numbers, ISO string for dates, normalised text."""
    if a is None or b is None:
        return False
    if unit is Unit.text:
        return normalise_text(a) == normalise_text(b)
    if unit is Unit.date:
        return a.strip() == b.strip()
    try:
        return Decimal(a) == Decimal(b)
    except InvalidOperation:
        return False


# --- gate 3 ------------------------------------------------------------------------------


class _Patterns(list):
    """The field's label/alias regexes, plus the regexes of the phrases that contain them but
    mean something else (catalog `other_senses`, e.g. "Registrar of Companies")."""

    excludes: list[str]

    def __init__(self, items=(), excludes: list[str] | None = None) -> None:
        super().__init__(items)
        self.excludes = list(excludes or [])


_OFFER_WORD = re.compile(r"\boffer\b", re.IGNORECASE)


def _with_issue_wording(names: list[str]) -> list[str]:
    """Each name, then its "Issue" form: a fresh-issue-only RHP (common on SME platforms) writes
    "Bid/Issue Opens On" where the catalog says "Bid/Offer Opens On". Matching only; the
    catalog (and so every prompt) is unchanged."""
    out: list[str] = []
    for n in names:
        out.append(n)
        if _OFFER_WORD.search(n):
            # Some variants are phrases no RHP writes ("Issue for Sale"); they never match, so
            # they cannot pass a quote that the "Offer" form would not.
            out.append(_OFFER_WORD.sub("Issue", n))
    return out


def _label_patterns(spec: FieldSpec) -> list[str]:
    senses = sorted(spec.other_senses, key=len, reverse=True)  # longest phrase first
    return _Patterns(
        dict.fromkeys(label_regex(a) for a in _with_issue_wording([spec.label, *spec.aliases, *spec.row_labels])),
        [label_regex(o) for o in senses],
    )


def _without_other_senses(t: str, patterns: list[str]) -> str:
    for x in getattr(patterns, "excludes", ()):
        t = re.sub(rf"(?<!\w)(?:{x})(?!\w)", " ", t)
    return t


def _names_field(text: str | None, patterns: list[str]) -> bool:
    if not text:
        return False
    t = _without_other_senses(normalise_text(text), patterns)
    return any(re.search(rf"(?<!\w)(?:{p})(?!\w)", t) for p in patterns)


def _word_number(text: str) -> Decimal | None:
    """The single number a word holds ("3,626.48", "(177.37)", "₹3,626.48", "956.26."), or None."""
    t = text.strip().rstrip("*#^,.;:")
    nums = parse_numbers(t)
    return nums[0] if len(nums) == 1 else None


def _amount_like(w: WordBox) -> bool:
    """A number that could be a table value: has a decimal point or digit grouping (years,
    day numbers and footnote digits do not)."""
    t = w.text.strip().rstrip("*#^,.;:")
    return _word_number(w.text) is not None and ("." in t or "," in t)


@dataclass
class _Spot:
    """Where one occurrence of the candidate's number sits."""

    word: WordBox
    label: str  # the row label: words left of it on its line, or the line above
    columns: list[Column] | None  # the header block of the table it is inside, if any


def _occurrences(
    words: list[WordBox], lines: list[Line], columns: list[Column], match
) -> list[_Spot]:
    blocks = header_blocks(columns) if columns else []
    ends = [block_end(lines, b, word_height(words)) for b in blocks]
    spots: list[_Spot] = []
    for i, ln in enumerate(lines):
        for w in ln.words:
            n = _word_number(w.text)
            if n is None or not match(n):
                continue
            left = [
                x for x in ln.words
                if x.x1 <= w.x0 + 0.1 and _word_number(x.text) is None and x.text.lower() not in NIL
            ]  # fmt: skip
            if not left and i > 0:
                left = [x for x in lines[i - 1].words if _word_number(x.text) is None]
            above = [(b, e) for b, e in zip(blocks, ends, strict=True) if b[0].y1 <= ln.y0 + 1]
            inside = above[-1][0] if above and ln.y0 < above[-1][1] - 0.5 else None
            if inside is not None and (w.x0 + w.x1) / 2 < min(c.x0 for c in inside):
                inside = None  # left of the value columns: in the label area, not a cell
            spots.append(_Spot(w, " ".join(x.text for x in left), inside))
    return spots


_SCALE_WORD = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*(millions?|mn|crores?|cr\.?|lakhs?|lacs?|thousands?)(?![a-z])"
)
_UNSCALED_UNITS = {Unit.INR_per_share, Unit.percent, Unit.ratio, Unit.count}


def _quote_scale(quote: str, target: Decimal, unit: Unit) -> str | None:
    """The scale the quote itself writes next to the value ("3,626.48 million"), or the unit
    statement inside it ("(₹ in million)"); None when it states neither for this value."""
    q = normalise_text(quote)
    for m in _SCALE_WORD.finditer(q):
        nums = parse_numbers(m[1])
        key = scale_key(m[2])
        if len(nums) == 1 and to_canonical(nums[0], key, unit) == target:  # type: ignore[arg-type]
            return key
    return unit_scale(quote)


def _scale_after_value(quote: str, target: Decimal, scale: str, unit: Unit) -> str | None:
    """The scale word written directly after the number the candidate read (the number that
    gives the value at the candidate's own scale), e.g. "12,500.00 lakhs"; None if none."""
    for m in _SCALE_WORD.finditer(normalise_text(quote)):
        nums = parse_numbers(m[1])
        if len(nums) == 1 and to_canonical(nums[0], scale, unit) == target:  # type: ignore[arg-type]
            return scale_key(m[2])
    return None


def _unit_check(candidate, spec: FieldSpec, hint: str | None, page_scale: str | None):
    """The scale the number is written in must be the one the quote writes right after it,
    else the one the row, page or quote states."""
    scale = candidate.scale or "none"
    if spec.unit in _UNSCALED_UNITS:
        if scale != "none":
            return ("unit", "fail", f"{spec.unit.value} values are never scaled ({scale})")
        return ("unit", "n/a", f"not checked for {spec.unit.value}")
    try:
        target = Decimal(candidate.value)
    except (InvalidOperation, TypeError):
        return ("unit", "fail", f"value {candidate.value!r} is not a number")
    after = _scale_after_value(candidate.quote or "", target, scale, spec.unit)
    if after is not None:  # the quote's own word next to the number decides, before anything
        ok = after == scale
        msg = f"quote writes {after} after the value, candidate says {scale}"
        return ("unit", "pass" if ok else "fail", msg)
    stated = _quote_scale(candidate.quote or "", target, spec.unit)
    if spec.unit is Unit.shares:  # tables state money units, not share-count units
        if scale == "none":
            return ("unit", "n/a", "share count as written")
        ok = stated == scale
        return ("unit", "pass" if ok else "fail", f"quote states {stated}, candidate says {scale}")
    # ₹ crore amounts
    if hint is None and page_scale is None:
        if stated is None:
            return ("unit", "fail", "no unit stated on the row, page or quote: scale unverifiable")
        ok = stated == scale
        return ("unit", "pass" if ok else "fail", f"quote states {stated}, candidate says {scale}")
    expected = row_scale(spec.unit, hint, page_scale)  # type: ignore[arg-type]
    if expected is None:
        return ("unit", "fail", f"row unit {hint!r} does not fit an amount")
    if expected != scale:
        return ("unit", "fail", f"table is in {expected}, candidate says {scale}")
    return ("unit", "pass", f"{expected}")


# Words that may stand between a field's name and its number in a prose sentence or a
# column-less row ("Revenue from operations for Fiscal 2026 was ₹ 3,626.48 million").
_CONNECTORS = frozenset([
    "was", "were", "is", "are", "of", "at", "stood", "amounted", "amounting", "to",
    "aggregating", "aggregated", "for", "the", "fiscal", "financial", "year", "years", "ended",
    "ending", "as", "on", "in", "rs", "inr", "million", "millions", "mn", "lakh", "lakhs",
    "crore", "crores", "cr", "thousand", "fy", "period", "three", "months", "month", "quarter",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december",
])  # fmt: skip


def _field_then_connectors(label: str, patterns: list[str]) -> bool:
    """The label names the field, and only connector words (or years / day numbers) follow
    the last mention before the number: "Revenue ... increased by" is not the revenue."""
    t = normalise_text(label)
    ends = [m.end() for p in patterns for m in re.finditer(rf"(?<!\w)(?:{p})(?!\w)", t)]
    if not ends:
        return False
    for tok in re.findall(r"[^\W\d_]+|\d+", t[max(ends) :]):
        if tok.isdigit():
            if len(tok) <= 2 or (len(tok) == 4 and tok[:2] in ("19", "20")):
                continue
            return False
        if tok not in _CONNECTORS:
            return False
    return True


# --- gate 3: point-in-time numbers in prose ------------------------------------------------

_TOKEN = re.compile(
    r"(?P<foot>\(\s*(?:\d{1,2}|[a-z])\s*\))"  # footnote marker "(2)", "(a)"
    r"|(?P<enum>(?<![\w.,])\d{1,2}[.)](?=\s|$))"  # list number "1." / "2)"
    r"|(?P<hold>\[\s*[●•*]\s*\])"  # an unfilled value "[●]"
    r"|(?P<cur>₹|(?<!\w)rs\.?|(?<!\w)inr(?!\w))"
    r"|(?P<num>\(?-?\d[\d,]*(?:\.\d+)?\)?)"
    r"|(?P<pct>%)"
    r"|(?P<word>[^\W\d_]+)"
    r"|(?P<brk>[,;]|\.(?=\s|$))"  # a clause or sentence ends
    r"|(?P<sym>\S)"
)
_SCALE_WORDS = frozenset(
    ["million", "millions", "mn", "lakh", "lakhs", "lac", "lacs", "crore", "crores", "cr",
     "thousand", "thousands"]
)  # fmt: skip
# Allowed between a field's name and its number (forward), besides _CONNECTORS.
_PIT_FORWARD = _CONNECTORS | {"up", "upto", "not", "more", "less", "than", "approximately",
                              "about", "aggregating"}  # fmt: skip
# Words that belong to a number of another kind being stepped over ("57,282,100 Equity
# Shares of face value of ₹2 each 114,564,200.00" for the capital amount).
_QUALIFIERS = frozenset(["equity", "shares", "share", "each", "per", "face", "value", "of"])
# Allowed between a number and the field's name after it ("50% of the Offer to QIBs").
_PIT_BACKWARD = frozenset(["to", "of", "the", "offer", "net", "shall", "be", "available",
                           "for", "allocation", "allotment", "reserved", "is"])  # fmt: skip
# Fields read as one end of an "X to Y" span after a name they share ("Price Band: ₹ 400 to
# ₹ 420"): lower is the first number, upper the second. Under a shared name a single number
# cannot say which end it is; under its own name ("Floor Price", "Cap Price") it can.
_PAIRS = {"issue.price_band_lower": 0, "issue.price_band_upper": 1}
_SHARED_PAIR_NAME = re.compile(r"price\s*band")
_KINDS = {
    Unit.shares: {"shares"},
    Unit.percent: {"percent"},
    Unit.INR_per_share: {"per_share", "plain"},
    Unit.INR_crore: {"plain"},
    Unit.count: {"plain"},
    Unit.ratio: {"plain"},
}


@dataclass
class _Tok:
    kind: str  # foot | enum | hold | cur | num | pct | word | brk | sym
    text: str
    start: int
    end: int
    value: Decimal | None = None


def _tokens(t: str) -> list[_Tok]:
    out: list[_Tok] = []
    for m in _TOKEN.finditer(t):
        kind = m.lastgroup or "sym"
        tok = _Tok(kind, m[0], m.start(), m.end())
        if kind == "num":
            nums = parse_numbers(m[0])
            if len(nums) != 1:
                tok.kind = "sym"
            else:
                tok.value = nums[0]
        out.append(tok)
    return out


def _number_kind(toks: list[_Tok], i: int) -> str:
    """percent / shares / per_share / plain, from the words after the number."""
    j = i + 1
    while j < len(toks) and toks[j].kind == "word" and toks[j].text in _SCALE_WORDS:
        j += 1
    nxt = [x.text for x in toks[j : j + 3] if x.kind in ("word", "pct")]
    if toks[j : j + 1] and toks[j].kind == "pct" or nxt[:2] in (["per", "cent"], ["percent"]):
        return "percent"
    if nxt[:1] == ["each"] or nxt[:1] == ["per"]:
        return "per_share"
    if nxt[:2] in (["equity", "shares"], ["equity", "share"]) or nxt[:1] == ["shares"]:
        return "shares"
    return "plain"


def _mentions(t: str, patterns: list[str]) -> list[re.Match]:
    ms = [m for p in patterns for m in re.finditer(rf"(?<!\w)(?:{p})(?!\w)", t)]
    return sorted(ms, key=lambda m: (m.start(), -m.end()))


def _forward(toks: list[_Tok], start: int, kinds: set[str]):
    """After a mention: the token of the first number of the field's kind, or (a, b) tokens
    for "a to b"; None when something else comes first."""
    stepping = False
    i = next((k for k, x in enumerate(toks) if x.start >= start), len(toks))
    while i < len(toks):
        x = toks[i]
        if x.kind in ("foot", "enum", "cur", "pct", "sym"):
            i += 1
            continue
        if x.kind == "brk":
            return None
        if x.kind == "word":
            if (
                x.text in _PIT_FORWARD
                or x.text in _SCALE_WORDS
                or (stepping and x.text in _QUALIFIERS)
            ):
                i += 1
                continue
            return None
        kind = _number_kind(toks, i)
        if x.kind == "hold":
            if kind in kinds:
                return None  # the field's own slot is unfilled
            stepping = True
            i += 1
            continue
        if kind not in kinds:
            stepping = True  # a number of another kind: step over it and its words
            i += 1
            continue
        j = i + 1
        while (
            j < len(toks)
            and toks[j].kind in ("cur", "pct")
            or (j < len(toks) and toks[j].kind == "word" and toks[j].text in _SCALE_WORDS)
        ):
            j += 1
        if j < len(toks) and (toks[j].text == "to" or toks[j].text in ("-", "–")):
            k = j + 1
            while k < len(toks) and toks[k].kind == "cur":
                k += 1
            if k < len(toks) and toks[k].kind == "num" and _number_kind(toks, k) in kinds:
                return (x, toks[k])
        return x
    return None


def _backward(toks: list[_Tok], end: int, kinds: set[str]):
    """Before a mention: the token of the nearest number of the field's kind with only
    allocation words between ("not less than 15% to Non-Institutional Bidders"); None
    otherwise."""
    i = max((k for k, x in enumerate(toks) if x.end <= end), default=-1)
    while i >= 0:
        x = toks[i]
        if x.kind in ("foot", "cur", "pct"):
            i -= 1
            continue
        if x.kind == "word" and x.text in _PIT_BACKWARD:
            i -= 1
            continue
        if x.kind == "num" and _number_kind(toks, i) in kinds:
            return x
        return None
    return None


def _pit_row(candidate, spec: FieldSpec, patterns: list[str]) -> tuple[str, Result, str]:
    """Point-in-time number: the quote (or the row label in front of it) names the field, and
    the value is the number of the field's kind right after the last mention (only connector,
    currency, scale words, footnote and list markers between; numbers of another kind are
    stepped over with their words), or right before the first mention ("50% of the Offer to
    QIBs"). If both directions give a number and they differ, or a non-pair field is followed
    by a range, the order is ambiguous: fail."""
    quote = candidate.quote or ""
    text = quote if _names_field(quote, patterns) else (
        f"{candidate.row_label} : {quote}" if _names_field(candidate.row_label, patterns) else ""
    )  # fmt: skip
    if not text:
        return ("row", "fail", "neither the quote nor the row label names the field")
    try:
        target = Decimal(candidate.value)
    except (InvalidOperation, TypeError):
        return ("row", "fail", f"value {candidate.value!r} is not a number")
    t = normalise_text(text)
    quals = _qualifiers(t)
    masked = t
    for _, qs, qe in quals:  # qualifier phrases are neither words nor numbers to the scan
        masked = masked[:qs] + " " * (qe - qs) + masked[qe:]
    toks = _tokens(masked)
    ms = _mentions(t, patterns)
    kinds = _KINDS.get(spec.unit, {"plain"})
    last = max(ms, key=lambda m: m.end())
    side = _field_side(spec)
    own = [q for q in quals if q[0] == side and q[1] >= last.start()]
    bound = [b for q in own if isinstance(b := _forward(toks, q[2], kinds), _Tok)]
    if side is not None and bound:
        # the field's own qualifier ("pre-Offer 65.23%") binds the number right after it
        found_toks = {id(x): x for x in bound}
        how = "value follows its own pre/post qualifier"
    else:
        fwd = _forward(toks, last.end(), kinds)
        back = _backward(toks, ms[0].start(), kinds)
        if isinstance(fwd, tuple):
            if spec.id not in _PAIRS:
                return ("row", "fail", "a range follows the field's name: which end is the value?")
            fwd = fwd[_PAIRS[spec.id]]
        elif fwd is not None and spec.id in _PAIRS and _SHARED_PAIR_NAME.fullmatch(last[0].strip()):
            return ("row", "fail", f"one number after {last[0]!r}: lower or upper end?")
        found_toks = {id(x): x for x in (fwd, back) if x is not None}
        how = f"value follows {last[0]!r}" if fwd is not None else "value precedes the field's name"
    if not found_toks:
        return ("row", "fail", "no number of the field's kind right after (or before) its name")
    if len({x.value for x in found_toks.values()}) > 1:
        return ("row", "fail", "several numbers could be the field's: order ambiguous")
    tok = next(iter(found_toks.values()))
    n = tok.value
    if to_canonical(n, candidate.scale or "none", spec.unit) != target:  # type: ignore[arg-type]
        return ("row", "fail", f"the field's number in the quote is {n}, not the value")
    if side is not None:
        ok, why = _binds_to(side, tok, toks, quals, kinds)
        if not ok:
            return ("row", "fail", why)
    return ("row", "pass", how)


_PRE_Q = re.compile(r"\bpre\s*-?\s*(?:offer|issue|ipo)\b|\bbefore\s+the\s+(?:offer|issue)\b")
_POST_Q = re.compile(
    r"\bpost\s*-?\s*(?:offer|issue|ipo)\b|\bafter\s+the\s+(?:offer|issue)\b|\bas\s+adjusted\b"
)
_SIDE = re.compile(r"\b(pre|post)[_\- ](?:issue|offer)\b")


def _field_side(spec: FieldSpec) -> str | None:
    """ "pre" / "post" when the field's id or label says pre-/post-issue (or -offer)."""
    m = _SIDE.search(spec.id) or _SIDE.search(normalise_text(spec.label))
    return m[1] if m else None


def _qualifiers(t: str) -> list[tuple[str, int, int]]:
    out = [("pre", m.start(), m.end()) for m in _PRE_Q.finditer(t)]
    out += [("post", m.start(), m.end()) for m in _POST_Q.finditer(t)]
    return sorted(out, key=lambda q: q[1])


def _binds_to(side: str, tok: _Tok, toks: list[_Tok], quals, kinds) -> tuple[bool, str]:
    """A pre/post field passes only when its own qualifier binds to the value: the nearest
    qualifier (the value's "%" and scale word count as part of it) is its own side, strictly
    nearer than any other-side one. A qualifier after the value that leads into another number
    of the field's kind ("... Post-Offer 48.10%") belongs to that number and is ignored. With no
    qualifier in the quote: fail (a row label never carries it)."""
    s, e = tok.start, tok.end
    i = toks.index(tok) + 1
    while i < len(toks) and (toks[i].kind == "pct" or toks[i].text in _SCALE_WORDS):
        e = toks[i].end
        i += 1
    live = []
    for q in quals:
        if q[1] >= e:
            nxt = _forward(toks, q[2], kinds)
            if isinstance(nxt, _Tok) and nxt is not tok:
                continue  # it qualifies the next number, not this one
        live.append(q)
    other_side = "post" if side == "pre" else "pre"
    if not live:  # a row label never supplies the qualifier: it must be bound in the quote
        return False, f"no {side}-offer qualifier binds the value"

    def dist(q) -> int:
        _, qs, qe = q
        return qs - e if qs >= e else s - qe if qe <= s else 0

    mine = min((dist(q) for q in live if q[0] == side), default=None)
    other = min((dist(q) for q in live if q[0] == other_side), default=None)
    if mine is None:
        return False, f"the value is bound to a {other_side}-offer qualifier"
    if other is None or mine < other:
        return True, ""
    if mine > other:
        return False, f"the value is bound to a {other_side}-offer qualifier"
    return False, "pre- and post-offer qualifiers are equally near the value: binding unclear"


_YEAR = re.compile(r"(?<![\d,.])(?:19|20)\d{2}(?![\d,.])")
_SPLIT = re.compile(r"(?<![\d\-])((?:19|20)\d{2})\s*-\s*(\d{2}|\d{4})(?![\d\-])")


def _quote_names_only(quote: str, period: str | None) -> tuple[bool, str]:
    """The quote names exactly this one period: `period_label` agrees and the quote holds a
    single year ("Fiscal 2026 and 2025" or "March 31, 2026 and 2025" name two)."""
    named = period_label(quote)
    if named != period:
        return False, f"the quote names {named}"
    t = normalise_text(quote)
    years = {m[1] for m in _SPLIT.finditer(t)}
    years |= set(_YEAR.findall(_SPLIT.sub(" ", t)))
    if len(years) != 1:
        return False, f"the quote names several years ({', '.join(sorted(years))})"
    return True, f"quote names {named}"


TEXT_QUOTE_MAX = 200  # characters: an LLM text read must be a short quote naming the field
DATE_QUOTE_MAX = 300  # a date quote may run longer when it holds exactly one date
_LEAD_IN = re.compile(r"(?<!\w)as follows(?!\w)|(?<!\w)(?:are|is)\s*:")
_LABEL_PREFIX = re.compile(r"^[^:]{1,40}:\s")  # "Registrar: KFin ...", "Company Name: ..."


class _WithRowLabel:
    """The candidate as gate 3 sees it: its row label replaced (None when not verified)."""

    def __init__(self, candidate: FieldCandidate, row_label: str | None) -> None:
        self._c = candidate
        self.row_label = row_label

    def __getattr__(self, name: str):
        return getattr(self._c, name)


def _verified_row_label(candidate: FieldCandidate, page: Page) -> str | None:
    """The model-supplied row label counts as evidence only if it occurs on the cited page
    (engine A's text on a scanned page; exact after normalisation, never fuzzy)."""
    rl = candidate.row_label
    if not rl or not rl.strip():
        return None
    return rl if quote_on_page(rl, page.text or "", ocr=False) else None


def _starts_with_prefix(norm: str, spec: FieldSpec | None) -> bool:
    """The value opens with one of the field's catalog `value_prefixes` ("Registrar KFin ...")
    followed by more text."""
    if spec is None:
        return False
    for pre in spec.value_prefixes:
        rx = label_regex(pre)
        if rx and re.match(rf"(?:(?:our|the|name of the)\s+)?(?:{rx})(?!\w)\W*\w", norm):
            return True
    return False


def _dirty_text_value(
    candidate: FieldCandidate, patterns: list[str], spec: FieldSpec | None = None
) -> str | None:
    """Why a text value is not a clean value (it carries the field's label or a lead-in such as
    "are as follows:", or it is the whole quote that names the field), or None."""
    value = candidate.value or ""
    norm = normalise_text(value)
    if (
        _names_field(value, patterns)
        or _LEAD_IN.search(norm)
        or _LABEL_PREFIX.match(norm)
        or _starts_with_prefix(norm, spec)
    ):
        return "value includes the label or lead-in text"
    quote = candidate.quote or ""
    if normalise_text(value) == normalise_text(quote) and _names_field(quote, patterns):
        return "value is the whole quote naming the field, not the part after the label"
    return None


def _dates_in(norm: str) -> list[tuple[int, int, tuple[int, int, int]]]:
    """(start, end, (year, month, day)) of each calendar date in a normalised quote, in order;
    a date matched by two patterns counts once."""
    found: list[tuple[int, int, tuple[int, int, int]]] = []
    for rx, order in ((_DMY_NAME, "dmy"), (_MDY_NAME, "mdy"), (_DMY_NUM, "num")):
        for m in rx.finditer(norm):
            if order == "dmy":
                key = (int(m[3]), _month_from_word(m[2]), int(m[1]))
            elif order == "mdy":
                key = (int(m[3]), _month_from_word(m[1]), int(m[2]))
            else:
                key = (int(m[3]), int(m[2]), int(m[1]))
            if key[1] is not None:
                found.append((m.start(), m.end(), key))  # type: ignore[arg-type]
    found.sort()
    out: list[tuple[int, int, tuple[int, int, int]]] = []
    for f in found:
        if not out or f[0] >= out[-1][1]:
            out.append(f)
    return out


def _without_other_senses_same_length(t: str, patterns: list[str]) -> str:
    for x in getattr(patterns, "excludes", ()):
        t = re.sub(rf"(?<!\w)(?:{x})(?!\w)", lambda m: " " * len(m[0]), t)
    return t


def _date_row_check(candidate: FieldCandidate, patterns: list[str]) -> tuple[Result, str]:
    """A date value needs the same row discipline as a text value: a short quote that names the
    field (or a row label verified on the page), and the value's date must be the quote's only
    date or the first one after the field's last mention."""
    quote = candidate.quote or ""
    if len(quote) > DATE_QUOTE_MAX:
        return "fail", f"{len(quote)}-character quote for a date field"
    if not (_names_field(quote, patterns) or _names_field(candidate.row_label, patterns)):
        return "fail", "neither the quote nor the row label names the field"
    norm = _without_other_senses_same_length(normalise_text(quote), patterns)
    dates = _dates_in(norm)
    if len(quote) > TEXT_QUOTE_MAX and len({k for _, _, k in dates}) != 1:
        return "fail", f"{len(quote)}-character quote for a date field with several dates"
    try:
        y, mth, d = (int(x) for x in (candidate.value or "").split("-"))
    except ValueError:
        return "fail", f"value {candidate.value!r} is not an ISO date"
    value = (y, mth, d)
    if not any(k == value for _, _, k in dates):
        return "fail", "the value's date is not in the quote"
    if len({k for _, _, k in dates}) == 1:
        return "pass", "the quote holds only this date and names the field"
    last = -1
    for p in patterns:
        for m in re.finditer(rf"(?<!\w)(?:{p})(?!\w)", norm):
            last = max(last, m.end())
    if last < 0:
        return "fail", "several dates in the quote and the field's label is not among them"
    after = [k for st, _, k in dates if st >= last]
    if after and after[0] == value:
        return "pass", "the value is the first date after the field's label"
    return "fail", "the value is not the first date after the field's label"


def gate3(candidate: FieldCandidate, page: Page | None, spec: FieldSpec) -> GateResult:
    """Right row, right period column, right unit (see the module docstring)."""
    if page is None:
        return GateResult(3, "fail", "cited page not found")
    candidate = _WithRowLabel(candidate, _verified_row_label(candidate, page))  # type: ignore[assignment]
    periodic = spec.periods != "point_in_time"
    checks: list[tuple[str, Result, str]] = []
    if not periodic and candidate.period is not None:
        checks.append(("period", "fail", f"{candidate.period} given for a point-in-time field"))
    if periodic and candidate.period is None:
        checks.append(("period", "fail", "no period for a period field"))
    patterns = _label_patterns(spec)
    if spec.unit in _NON_NUMERIC_UNITS:
        llm = (candidate.extractor or "").startswith("llm:")
        dirty = _dirty_text_value(candidate, patterns, spec) if spec.unit is Unit.text else None
        if dirty is not None:
            checks.append(("row", "fail", dirty))
        elif spec.unit is Unit.text and llm:
            q = candidate.quote or ""
            if len(q) > TEXT_QUOTE_MAX:
                checks.append(("row", "fail", f"{len(q)}-character quote for a text field"))
            elif _names_field(q, patterns) or _names_field(candidate.row_label, patterns):
                checks.append(("row", "pass", "the quote or row label names the field"))
            else:
                checks.append(
                    ("row", "fail", "neither the quote nor the row label names the field")
                )
        elif spec.unit is Unit.date:
            res, why = _date_row_check(candidate, patterns)
            checks.append(("row", res, why))
        else:
            checks.append(("row", "n/a", f"{spec.unit.value} field"))
        if periodic and candidate.period is not None:
            ok, why = _quote_names_only(candidate.quote or "", candidate.period)
            checks.append(("period", "pass" if ok else "fail", why))
        return _combine(3, checks)

    quote = candidate.quote or ""
    if len(quote) > LONG_QUOTE and not _names_field(candidate.row_label, patterns):
        msg = f"{len(quote)}-character quote and no row label naming the field"
        checks.append(("row", "fail", msg))
    page_scale = unit_scale(page.text or "")
    if not periodic:
        checks.append(_pit_row(candidate, spec, patterns))
        checks.append(_unit_check(candidate, spec, None, page_scale))
        return _combine(3, checks)
    if candidate.period is None:
        return _combine(3, checks)
    if CASH_FLOW_PAGE.search(normalise_text(page.text or "")) and spec.id not in CASH_FLOW_FIELDS:
        checks.append(("row", "fail", "a cash-flow statement page holds no such row"))
        return _combine(3, checks)
    return _combine(3, checks + _locate(candidate, page, spec, patterns, page_scale))


def _locate(candidate, page, spec, patterns, page_scale) -> list[tuple[str, Result, str]]:
    try:
        target = Decimal(candidate.value)
    except (InvalidOperation, TypeError):
        return [("row", "fail", f"value {candidate.value!r} is not a number")]
    scale = candidate.scale or "none"

    def match(n: Decimal) -> bool:
        return to_canonical(n, scale, spec.unit) == target  # type: ignore[arg-type]

    words = [WordBox(**w) for w in json.loads(page.words_json or "[]")]
    columns = find_period_columns(words, page.text or "")
    # 1. The field's own rows, as the rule extractor finds them.
    hits: list[tuple[str, str, str | None]] = []  # (period, row label, unit hint)
    if columns:
        for rx in patterns:
            for row in find_rows(words, rx, columns):
                for period, cell in row.cells.items():
                    n = _word_number(cell.text)
                    if n is not None and match(n):
                        hits.append((period, row.label, row.unit_hint))
    right = [h for h in hits if h[0] == candidate.period]
    if right:
        _, label, hint = right[0]
        return [
            ("row", "pass", f"{label!r}"),
            ("period", "pass", f"under the {candidate.period} column"),
            _unit_check(candidate, spec, hint, page_scale),
        ]
    if hits:
        where = ", ".join(sorted({h[0] for h in hits}))
        return [("row", "pass", f"{hits[0][1]!r}"),
                ("period", "fail", f"number sits under the {where} column, not {candidate.period}")]  # fmt: skip
    # 2. Wherever else the number is on the page.
    lines = group_lines(words)
    spots = _occurrences(words, lines, columns, match)
    if not spots:
        return [("row", "fail", "number not found among the page's words")]
    outcomes = [_judge(s, lines, candidate, spec, patterns, page_scale) for s in spots]
    for checks in outcomes:
        if all(r != "fail" for _, r, _ in checks):
            return checks
    return max(outcomes, key=lambda cs: sum(r != "fail" for _, r, _ in cs))


def _judge(spot, lines, candidate, spec, patterns, page_scale):
    """A number found outside the field's table cells. Inside a table it is never trusted
    (another row, or a cell the geometry refused as ambiguous). Outside any table (prose, or
    a table without period columns) its own line must name the field just before it, the
    quote must name exactly the candidate's period, and it must be the only amount on the line."""
    if spot.columns is not None:
        msg = f"number is in a table but not in a cell of the field's row (row {spot.label!r})"
        return [("row", "fail", msg)]
    if not _field_then_connectors(spot.label, patterns):
        return [("row", "fail", f"number is on {spot.label!r}, not the field's row")]
    _, hint = clean_label(spot.label)
    out: list[tuple[str, Result, str]] = [("row", "pass", f"{spot.label!r}")]
    line = next(ln for ln in lines if spot.word in ln.words)
    others = [w for w in line.words if w is not spot.word and _amount_like(w)]
    ok, why = _quote_names_only(candidate.quote or "", candidate.period)
    if others:
        out.append(("period", "fail", "several amounts on the line and no period columns"))
    elif not ok:
        out.append(("period", "fail", f"no period columns and {why}"))
    else:
        out.append(("period", "pass", why))
    out.append(_unit_check(candidate, spec, hint, page_scale))
    return out


# --- gate 4 ------------------------------------------------------------------------------


class Validator(BaseModel):
    """target = op(terms) [/ divide_by], within `tolerance` in the target's written scale."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    target: str = Field(pattern=r"^[a-z]+\.[a-z0-9_]+$")
    op: Literal["sum", "product"]
    terms: list[str] = Field(min_length=1)
    divide_by: str = "1"
    per_period: bool
    tolerance: str

    @field_validator("terms")
    @classmethod
    def _ids(cls, v: list[str]) -> list[str]:
        for t in v:
            if not re.fullmatch(r"[a-z]+\.[a-z0-9_]+", t):
                raise ValueError(f"bad field id {t!r}")
        return v

    @field_validator("divide_by", "tolerance")
    @classmethod
    def _decimal(cls, v: str) -> str:
        try:
            d = Decimal(v)
        except InvalidOperation:
            raise ValueError(f"{v!r} is not a decimal") from None
        if not d.is_finite() or d < 0:
            raise ValueError(f"{v!r} must be a finite non-negative decimal")
        return v

    def fields(self) -> list[str]:
        return [self.target, *self.terms]


def load_validators(path: Path | str) -> list[Validator]:
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("validators"), list):
        raise ValueError(f"{path}: expected a mapping with a 'validators' list")  # noqa: TRY004
    out = [Validator.model_validate(v) for v in raw["validators"]]
    ids = [v.id for v in out]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path}: duplicate validator id")
    return out


def unknown_fields(validators: list[Validator], catalog: FieldCatalog) -> set[str]:
    """Field ids the validators name that the catalog does not have (such rules stay n/a)."""
    known = catalog.ids()
    return {f for v in validators for f in v.fields() if f not in known}


def _holds(v: Validator, values: dict[str, Decimal], tol: Decimal) -> bool:
    with localcontext() as ctx:
        ctx.prec = 80
        terms = [values[t] for t in v.terms]
        rhs = sum(terms, Decimal(0)) if v.op == "sum" else _product(terms)
        rhs = rhs / Decimal(v.divide_by) if Decimal(v.divide_by) != 0 else rhs
        return abs(values[v.target] - rhs) <= tol


def _product(xs: list[Decimal]) -> Decimal:
    out = Decimal(1)
    for x in xs:
        out *= x
    return out


def gate4(candidate: FieldCandidate, peers: list, validators: list[Validator]) -> GateResult:
    """Apply every validator that names the candidate's field. `peers` are the other eligible
    candidates (gates 1-3 passed); per field, any of their values may be used. n/a when no
    validator names the field or a field of the rule has no peer value."""
    checks: list[tuple[str, Result, str]] = []
    for v in validators:
        if candidate.field_id not in v.fields():
            continue
        period = candidate.period if v.per_period else None
        choices: dict[str, list[tuple[Decimal, str, Unit]]] = {}
        missing = []
        for f in v.fields():
            if f == candidate.field_id:
                choices[f] = [(Decimal(candidate.value), candidate.scale or "none", candidate.unit)]
                continue
            vals = []
            for p in peers:
                if p is candidate or p.field_id != f or p.period != period or p.value is None:
                    continue
                try:
                    vals.append((Decimal(p.value), p.scale or "none", p.unit))
                except InvalidOperation:
                    continue
            if not vals:
                missing.append(f)
            choices[f] = list(dict.fromkeys(vals))
        if missing:
            checks.append((v.id, "n/a", f"no value for {', '.join(missing)}"))
            continue
        ok = False
        keys = v.fields()
        for combo in itertools.product(*(choices[k] for k in keys)):
            values = {k: c[0] for k, c in zip(keys, combo, strict=True)}
            _, tscale, tunit = combo[0]  # the target, as written
            tol = to_canonical(Decimal(v.tolerance), tscale, tunit)
            if _holds(v, values, tol):
                ok = True
                break
        checks.append((v.id, "pass" if ok else "fail", "" if ok else "arithmetic does not hold"))
    if not checks:
        return GateResult(4, "n/a", "no validator involves this field")
    return _combine(4, checks)


# --- gate 5 ------------------------------------------------------------------------------


_EXTRACTOR_SUFFIXES = ("+anchored", "+gap")


def _base_extractor(extractor: str | None) -> str:
    """The reader behind an extractor name: a gap-hunt or re-anchored read is the same model."""
    e = extractor or ""
    while e.endswith(_EXTRACTOR_SUFFIXES):
        e = e.rsplit("+", 1)[0]
    return e


def gate5(candidate: FieldCandidate, others: list[FieldCandidate]) -> GateResult:
    """Independent sources agree. `others` should be the eligible candidates (gates 1-3 passed);
    only those with the same field and period are compared. Fails if any of them holds a
    different value; passes if one from another extractor AND another (document, page) holds
    exactly the same canonical value; n/a otherwise (no other candidate, or agreement only
    from the same page or the same extractor: consistent, not independent)."""
    same = [
        o for o in others
        if o is not candidate and o.field_id == candidate.field_id and o.period == candidate.period
        and o.status == "found"
    ]  # fmt: skip
    unit = candidate.unit
    differ = [o for o in same if not same_value(o.value, candidate.value, unit)]
    if differ:
        shown = ", ".join(f"{o.value} ({o.extractor}, p.{o.page_no})" for o in differ[:3])
        return GateResult(5, "fail", f"disagrees with {shown}")
    indep = [
        o for o in same
        if _base_extractor(o.extractor) != _base_extractor(candidate.extractor)
        and (o.document_id, o.page_no) != (candidate.document_id, candidate.page_no)
    ]  # fmt: skip
    if indep:
        o = indep[0]
        return GateResult(5, "pass", f"agrees with {o.extractor} (document {o.document_id}, "
                                     f"p.{o.page_no})")  # fmt: skip
    if same:
        o = same[0]
        where = (
            "same page"
            if (o.document_id, o.page_no) == (candidate.document_id, candidate.page_no)
            else "same extractor"
        )
        return GateResult(5, "n/a", f"consistent with {o.extractor} ({where})")
    return GateResult(5, "n/a", "no other candidate")


__all__ = [
    "LONG_QUOTE",
    "GateResult",
    "Validator",
    "gate3",
    "gate4",
    "gate5",
    "load_validators",
    "same_value",
    "unknown_fields",
]
