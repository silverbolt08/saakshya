"""Gates 3-5: right row / period column / unit, the arithmetic holds, independent sources agree.

Pure functions over candidates and pages, no I/O except `load_validators`. A gate that cannot
apply returns "n/a" (it counts as passed, spec §0 A2). Every check is fail-closed: when the
geometry cannot place a number, the answer is "fail", never a guess.

Gate 3 (one result, from three checks; any fail -> fail, else any pass -> pass, else n/a):

- **Row.** n/a for text and date fields, and for point-in-time numbers (prose quotes such as
  "Offer for Sale of up to 12,174,046 Equity Shares" have no row). It fails when the quote is
  longer than 400 characters and the row label does not name the field (a paragraph cannot
  locate a row). For period fields the number itself must sit on the field's row, not merely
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
from saakshya.extract.rules import _CASH_FLOW_FIELDS, _CASH_FLOW_PAGE, _label_regex, _row_scale
from saakshya.extract.tables import (
    _NIL,
    Column,
    Line,
    _block_end,
    _blocks,
    _height,
    _scale_key,
    clean_label,
    find_period_columns,
    find_rows,
    group_lines,
    period_label,
    unit_scale,
)
from saakshya.models import FieldCandidate, Page
from saakshya.parse.types import WordBox
from saakshya.verify.gates import normalise_text, parse_numbers, to_canonical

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


def _label_patterns(spec: FieldSpec) -> list[str]:
    return list(dict.fromkeys(_label_regex(a) for a in [spec.label, *spec.aliases]))


def _names_field(text: str | None, patterns: list[str]) -> bool:
    if not text:
        return False
    t = normalise_text(text)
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
    blocks = _blocks(columns) if columns else []
    ends = [_block_end(lines, b, _height(words)) for b in blocks]
    spots: list[_Spot] = []
    for i, ln in enumerate(lines):
        for w in ln.words:
            n = _word_number(w.text)
            if n is None or not match(n):
                continue
            left = [
                x for x in ln.words
                if x.x1 <= w.x0 + 0.1 and _word_number(x.text) is None and x.text.lower() not in _NIL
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
        key = _scale_key(m[2])
        if len(nums) == 1 and to_canonical(nums[0], key, unit) == target:  # type: ignore[arg-type]
            return key
    return unit_scale(quote)


def _unit_check(candidate, spec: FieldSpec, hint: str | None, page_scale: str | None):
    """The scale the number is written in must be the one the row, page or quote states."""
    scale = candidate.scale or "none"
    if spec.unit in _UNSCALED_UNITS:
        if scale != "none":
            return ("unit", "fail", f"{spec.unit.value} values are never scaled ({scale})")
        return ("unit", "n/a", f"not checked for {spec.unit.value}")
    try:
        target = Decimal(candidate.value)
    except (InvalidOperation, TypeError):
        return ("unit", "fail", f"value {candidate.value!r} is not a number")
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
    expected = _row_scale(spec.unit, hint, page_scale)  # type: ignore[arg-type]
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


def gate3(candidate: FieldCandidate, page: Page | None, spec: FieldSpec) -> GateResult:
    """Right row, right period column, right unit (see the module docstring)."""
    if page is None:
        return GateResult(3, "fail", "cited page not found")
    periodic = spec.periods != "point_in_time"
    checks: list[tuple[str, Result, str]] = []
    if not periodic and candidate.period is not None:
        checks.append(("period", "fail", f"{candidate.period} given for a point-in-time field"))
    if periodic and candidate.period is None:
        checks.append(("period", "fail", "no period for a period field"))
    if spec.unit in _NON_NUMERIC_UNITS:
        checks.append(("row", "n/a", f"{spec.unit.value} field"))
        if periodic and candidate.period is not None:
            named = period_label(candidate.quote or "")
            ok = named == candidate.period
            checks.append(("period", "pass" if ok else "fail", f"quote names {named}"))
        return _combine(3, checks or [("all", "n/a", "")])

    patterns = _label_patterns(spec)
    quote = candidate.quote or ""
    if len(quote) > LONG_QUOTE and not _names_field(candidate.row_label, patterns):
        msg = f"{len(quote)}-character quote and no row label naming the field"
        checks.append(("row", "fail", msg))
    page_scale = unit_scale(page.text or "")
    if not periodic:
        checks.append(("row", "n/a", "point-in-time value"))
        checks.append(_unit_check(candidate, spec, None, page_scale))
        return _combine(3, checks)
    if candidate.period is None:
        return _combine(3, checks)
    if _CASH_FLOW_PAGE.search(normalise_text(page.text or "")) and spec.id not in _CASH_FLOW_FIELDS:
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
    named = period_label(candidate.quote or "")
    if others:
        out.append(("period", "fail", "several amounts on the line and no period columns"))
    elif named != candidate.period:
        out.append(("period", "fail", f"no period columns and the quote names {named}"))
    else:
        out.append(("period", "pass", f"quote names {named}"))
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


def gate5(candidate: FieldCandidate, others: list[FieldCandidate]) -> GateResult:
    """Independent sources agree. `others` should be the eligible candidates (gates 1-3 passed);
    only those with the same field and period are compared. Fails if any of them holds a
    different value; passes if one from another extractor or another document holds exactly
    the same canonical value; n/a otherwise (no other candidate, or only the same extractor on
    the same document)."""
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
        if o.extractor != candidate.extractor or o.document_id != candidate.document_id
    ]  # fmt: skip
    if indep:
        o = indep[0]
        return GateResult(5, "pass", f"agrees with {o.extractor} (document {o.document_id}, "
                                     f"p.{o.page_no})")  # fmt: skip
    if same:
        return GateResult(5, "n/a", "only the same extractor on the same document")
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
