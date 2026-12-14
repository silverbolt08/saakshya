"""Deterministic metrics: formulas from config/metrics.yaml evaluated over the fact layer.

Every result keeps its lineage (each input's value, status and source) and an Excel-style hint
of its formula. A metric is never shown as a number it should not be: it is REFUSED (division
by zero, negative denominator, mixed basis, stub vs annual, unit mismatch), BLOCKED (an input
is in CONFLICT), MISSING_INPUT, or REVIEW (a number, but an input needs a person).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from functools import cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from saakshya.analyse.dsl import (
    PRECISION,
    Node,
    Operand,
    Ref,
    Refusal,
    evaluate_detailed,
    parse,
    refs,
    to_text,
)
from saakshya.analyse.facts import Fact
from saakshya.catalog import FieldCatalog
from saakshya.domain import Unit

DOC_LABELS = {
    "rhp": "RHP",
    "anchor_filing": "Anchor filing",
    "exchange_filing": "NSE filing",
    "price_band_ad": "Price band ad",
    "rating_rationale": "Rating rationale",
    "market_snapshot": "Snapshot",
    "cme_summary": "CME summary",
}

MetricStatus = Literal["OK", "REVIEW", "BLOCKED", "MISSING_INPUT", "REFUSED", "MASKED"]
_THRESHOLD_RE = re.compile(r"^IP/EQ/\d+(\.\d+)*$")
_PROPOSAL_IDS = {"bid_amount"}
_USABLE = ("OK", "REVIEW")
_ZERO_DP = (Unit.count, Unit.shares)


class MetricSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1)
    formula: str = Field(min_length=1)
    unit: Unit
    periods: Literal["each", "latest_fy", "none"]
    stub: Literal["allow", "refuse"] = "allow"
    cross_check: str | None = None
    # "value": the result should equal the prospectus figure (a mismatch is REVIEW).
    # "method": alternative methods for one figure (RoNW); the prospectus uses exactly one.
    cross_check_mode: Literal["value", "method"] = "value"
    notes: str = ""

    @property
    def node(self) -> Node:
        return _parse_cached(self.formula)


@cache
def _parse_cached(formula: str) -> Node:
    return parse(formula)


@dataclass(frozen=True)
class CrossCheck:
    field_id: str
    computed: str
    extracted: str
    matches: bool
    source: str | None = None
    note: str = ""
    mismatch: bool = False  # the result was flagged REVIEW for differing from the prospectus


@dataclass(frozen=True)
class InputLineage:
    ref: str
    value: str | None
    status: str
    source: str | None


@dataclass(frozen=True)
class MetricResult:
    metric_id: str
    period: str | None
    status: MetricStatus
    result: Decimal | None
    display: str
    unit: Unit
    formula: str
    excel_hint: str
    inputs: tuple[InputLineage, ...] = ()
    refusal_code: str | None = None
    reason: str | None = None
    cross_check: CrossCheck | None = None


# --- loading ---------------------------------------------------------------------------------


def load_metrics(path: Path | str, catalog: FieldCatalog) -> list[MetricSpec]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("metrics"), list):
        raise ValueError(f"{path}: expected a mapping with a 'metrics' list")  # noqa: TRY004
    specs = [MetricSpec.model_validate(m) for m in raw["metrics"]]
    by_id: dict[str, MetricSpec] = {}
    for s in specs:
        if s.id in by_id:
            raise ValueError(f"duplicate metric id: {s.id}")
        by_id[s.id] = s
    deps: dict[str, set[str]] = {}
    for s in specs:
        try:
            node_refs = refs(s.node)
        except ValueError as exc:
            raise ValueError(f"metric {s.id}: {exc}") from exc
        deps[s.id] = set()
        for r in node_refs:
            _check_ref(s, r, catalog, by_id)
            if r.kind == "metric":
                deps[s.id].add(r.id)
        if s.cross_check:
            if s.cross_check not in catalog.ids():
                raise ValueError(f"metric {s.id}: unknown cross_check field {s.cross_check}")
            if catalog.get(s.cross_check).unit != s.unit:
                raise ValueError(f"metric {s.id}: cross_check unit differs from metric unit")
    _reject_cycles(deps)
    return specs


def _check_ref(s: MetricSpec, r: Ref, catalog: FieldCatalog, by_id: dict[str, MetricSpec]):
    where = f"metric {s.id}: {r}"
    if r.kind == "field":
        if r.id not in catalog.ids():
            raise ValueError(f"{where}: unknown field")
        pit = catalog.get(r.id).periods == "point_in_time"
        if pit and r.period:
            raise ValueError(f"{where}: point-in-time field takes no period")
        if pit and s.periods != "none":
            raise ValueError(f"{where}: point-in-time field in a per-period metric")
        if not pit and r.period is None and s.periods == "none":
            raise ValueError(f"{where}: annual field needs an explicit period (@latest_fy ...)")
    elif r.kind == "metric":
        if r.id not in by_id:
            raise ValueError(f"{where}: unknown metric")
        dep = by_id[r.id]
        if dep.periods == "none" and r.period:
            raise ValueError(f"{where}: {dep.id} has no periods")
        if dep.periods != "none" and r.period is None and s.periods == "none":
            raise ValueError(f"{where}: needs an explicit period")
    elif r.kind == "proposal":
        if r.id not in _PROPOSAL_IDS or r.period:
            raise ValueError(f"{where}: unknown proposal input")
    elif r.kind == "threshold":
        if not _THRESHOLD_RE.match(r.id) or r.period:
            raise ValueError(f"{where}: threshold must be a policy rule id (IP/EQ/...)")
    elif r.period:
        raise ValueError(f"{where}: cme inputs take no period")


def _reject_cycles(deps: dict[str, set[str]]) -> None:
    state: dict[str, int] = {}

    def visit(n: str, path: list[str]) -> None:
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            raise ValueError("metric dependency cycle: " + " -> ".join([*path, n]))
        state[n] = 1
        for d in sorted(deps[n]):
            visit(d, [*path, n])
        state[n] = 2

    for n in deps:
        visit(n, [])


# --- display ---------------------------------------------------------------------------------


def format_value(value: Decimal, unit: Unit) -> str:
    """Round only for display: 2 dp for money, percent, ratio; 0 dp for counts and shares."""
    places = Decimal(1) if unit in _ZERO_DP else Decimal("0.01")
    with localcontext() as ctx:
        ctx.prec = PRECISION
        q = value.quantize(places, rounding=ROUND_HALF_UP)
    if q == 0:
        q = abs(q)
    return format(q, "f")


def _canon(d: Decimal) -> str:
    return format(d.normalize(), "f") if d != 0 else "0"


def values_match_at_display(computed: Decimal, extracted: str, unit: Unit) -> bool:
    """Does the computed value equal the prospectus figure at display precision? Both are
    rounded half-up to the unit's display places, or to the extracted value's own places when
    it printed more. Canonical values drop trailing zeros ("20.20" is stored "20.2"), so the
    extracted precision alone must never widen the tolerance."""
    try:
        ext = Decimal(extracted)
    except InvalidOperation:
        return False
    ext = Decimal(format(ext, "f"))
    display = 0 if unit in _ZERO_DP else 2
    places = max(display, -min(ext.as_tuple().exponent, 0))
    q = Decimal(1).scaleb(-places)
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return computed.quantize(q, rounding=ROUND_HALF_UP) == ext.quantize(
            q, rounding=ROUND_HALF_UP
        )


# --- engine ----------------------------------------------------------------------------------


@dataclass
class _Meta:
    basis: str | None
    needs_basis: bool


def concrete_period(rp: str | None, current: str | None, periods: list[str]) -> str | None:
    """Resolve a symbolic period; "MISSING" when `prev` has no older period."""
    if rp is None:
        return current
    if rp == "prev":
        if current is None or current not in periods:
            return "MISSING"
        i = periods.index(current) + 1
        return periods[i] if i < len(periods) else "MISSING"
    if rp == "latest_fy":
        return next((p for p in periods if not p.startswith("Q")), "MISSING")
    return rp


def _name(kind: str, rid: str, period: str | None) -> str:
    return f"{kind}:{rid}" + (f"@{period}" if period else "")


def compute_metrics(
    specs: list[MetricSpec],
    facts: list[Fact],
    periods: list[str],
    *,
    cme: dict[str, Decimal] | None,
    bid: Decimal | None,
    thresholds: dict[str, Decimal],
    doc_labels: dict[int, str] | None = None,
    threshold_units: dict[str, Unit] | None = None,
) -> list[MetricResult]:
    """Evaluate every metric for every applicable period, in dependency order.

    `periods` is `case_periods` order (newest first); `@prev` is the next older entry.
    `threshold_units` must give the unit of every threshold passed (ValueError otherwise), so
    adding a percent threshold to a money metric is refused (UNIT_MISMATCH).
    """
    no_unit = sorted(set(thresholds) - set(threshold_units or {}))
    if no_unit:
        raise ValueError(f"thresholds given without units: {', '.join(no_unit)}")
    by_id = {s.id: s for s in specs}
    fact_map = {(f.field_id, f.period): f for f in facts}
    labels = doc_labels or {}
    memo: dict[tuple[str, str | None], MetricResult] = {}
    meta: dict[tuple[str, str | None], _Meta] = {}

    def source_of(f: Fact) -> str | None:
        if f.page_no is None or f.document_id is None:
            return None
        return f"{labels.get(f.document_id, f'doc {f.document_id}')} p.{f.page_no}"

    def get(mid: str, period: str | None) -> MetricResult:
        key = (mid, period)
        if key not in memo:
            memo[key] = _compute(by_id[mid], period)
        return memo[key]

    def _compute(spec: MetricSpec, period: str | None) -> MetricResult:
        node = spec.node
        concrete: dict[Ref, str | None] = {
            r: concrete_period(r.period, period, periods) if r.kind in ("field", "metric") else None
            for r in refs(node)
        }
        hint = to_text(
            node,
            lambda r: _name(r.kind, r.id, concrete[r])
            if concrete[r] != "MISSING"
            else str(r),
        )

        def done(status, result=None, code=None, reason=None, inputs=(), cc=None, display=None):
            if display is None:
                display = (
                    format_value(result, spec.unit) if result is not None else str(status)
                )
            return MetricResult(
                spec.id, period, status, result, display, spec.unit, spec.formula, hint,
                tuple(inputs), code, reason, cc,
            )  # fmt: skip

        operands: dict[Ref, Operand] = {}
        lineage: dict[str, InputLineage] = {}
        blocked: list[str] = []
        missing: list[str] = []
        review: list[str] = []
        for r in dict.fromkeys(refs(node)):
            cp = concrete[r]
            name = _name(r.kind, r.id, cp if cp != "MISSING" else r.period)
            if cp == "MISSING":
                why = (
                    "no full financial year available"
                    if r.period == "latest_fy"
                    else "no earlier period"
                )
                missing.append(f"{name}: {why}")
                lineage[name] = InputLineage(name, None, "MISSING", None)
                continue
            if r.kind == "field":
                f = fact_map.get((r.id, cp))
                if f is None or f.status == "MISSING":
                    missing.append(f"{name} missing")
                    lineage[name] = InputLineage(name, None, "MISSING", None)
                elif f.status == "NOT_APPLICABLE":
                    missing.append(f"{name} not applicable")
                    lineage[name] = InputLineage(name, None, "NOT_APPLICABLE", None)
                elif f.status == "CONFLICT":
                    blocked.append(f"conflict in {name}")
                    lineage[name] = InputLineage(name, None, "CONFLICT", None)
                elif f.status == "INADMISSIBLE" or f.value is None:
                    missing.append(f"{name} inadmissible")
                    lineage[name] = InputLineage(name, None, "INADMISSIBLE", None)
                else:
                    operands[r] = Operand(Decimal(f.value), f.unit, f.basis, cp is not None)
                    lineage[name] = InputLineage(name, f.value, f.status, source_of(f))
                    if f.status == "REVIEW":
                        review.append(f"{name} needs review")
            elif r.kind == "metric":
                m = get(r.id, None if by_id[r.id].periods == "none" else cp)
                lineage[name] = InputLineage(
                    name, m.display, m.status, f"Saakshya calculation ({m.metric_id})"
                )
                if m.status == "BLOCKED":
                    blocked.append(m.reason or f"{name} blocked")
                elif m.status in ("MISSING_INPUT", "REFUSED"):
                    why = m.reason if m.status == "MISSING_INPUT" else f"{name} refused"
                    missing.append(why or f"{name} missing")
                else:
                    mm = meta[(m.metric_id, m.period)]
                    operands[r] = Operand(m.result, m.unit, mm.basis, mm.needs_basis)  # type: ignore[arg-type]
                    if m.status == "REVIEW":
                        review.append(f"{name} needs review")
            elif r.kind == "proposal":
                if bid is None:
                    missing.append("no proposed bid")
                    lineage[name] = InputLineage(name, None, "MISSING", None)
                else:
                    operands[r] = Operand(bid, Unit.INR_crore)
                    lineage[name] = InputLineage(name, _canon(bid), "OK", "Proposal")
            elif r.kind == "cme":
                if cme is None or r.id not in cme:
                    missing.append(f"{name} not provided")
                    lineage[name] = InputLineage(name, None, "MISSING", None)
                else:
                    operands[r] = Operand(cme[r.id], Unit.INR_crore)
                    lineage[name] = InputLineage(name, _canon(cme[r.id]), "OK", "CME summary")
            else:  # threshold
                if r.id not in thresholds:
                    missing.append(f"{name} not provided")
                    lineage[name] = InputLineage(name, None, "MISSING", None)
                else:
                    unit = (threshold_units or {}).get(r.id)
                    operands[r] = Operand(thresholds[r.id], unit)
                    lineage[name] = InputLineage(
                        name, _canon(thresholds[r.id]), "OK", f"Policy {r.id}"
                    )
        inputs = tuple(lineage.values())
        if spec.stub == "refuse" and period is not None and period.startswith("Q"):
            return done("REFUSED", code="NON_COMPARABLE_PERIOD", reason="stub period vs annual",
                        inputs=inputs, display="N/M (NON_COMPARABLE_PERIOD)")  # fmt: skip
        if blocked:
            return done("BLOCKED", reason="; ".join(blocked), inputs=inputs,
                        display=f"Blocked \u2013 {'; '.join(blocked)}")  # fmt: skip
        if missing:
            return done("MISSING_INPUT", reason="; ".join(missing), inputs=inputs,
                        display=f"Not available \u2013 {'; '.join(missing)}")  # fmt: skip
        try:
            ev = evaluate_detailed(node, operands.__getitem__)
        except Refusal as exc:
            return done("REFUSED", code=exc.code, reason=exc.reason, inputs=inputs,
                        display=f"N/M ({exc.code})")  # fmt: skip
        names = {str(r): _name(r.kind, r.id, concrete[r]) for r in concrete}
        unknown = [f"basis unknown for {names.get(u, u)}" for u in ev.unknown_basis]
        cc = _cross_check(spec, period, ev.value, fact_map, source_of)
        if cc is not None and not cc.matches and spec.cross_check_mode == "value":
            review.append(f"differs from prospectus {cc.field_id} {cc.extracted}")
            cc = replace(cc, mismatch=True)
        reasons = [*review, *(unknown if ev.basis else [])]
        meta[(spec.id, period)] = _Meta(ev.basis, ev.basis is None and bool(ev.unknown_basis))
        return done("REVIEW" if reasons else "OK", result=ev.value, inputs=inputs, cc=cc,
                    reason="; ".join(reasons) or None)  # fmt: skip

    out: list[MetricResult] = []
    for spec in specs:
        if spec.periods == "none":
            plist: list[str | None] = [None]
        elif spec.periods == "latest_fy":
            plist = [next((p for p in periods if not p.startswith("Q")), None)]
        else:
            plist = list(periods)
        out.extend(get(spec.id, p) for p in plist)
    return _apply_method_pairs(specs, out, facts)


def _apply_method_pairs(specs, results: list[MetricResult], facts: list[Fact]):
    """Method-mode cross-checks are informational: say which method the prospectus uses; if
    neither reproduces it, every such result is REVIEW."""
    modes = {s.id for s in specs if s.cross_check_mode == "method"}
    if not modes:
        return results
    method = ronw_method(results, facts)
    out = []
    for r in results:
        if r.metric_id not in modes:
            out.append(r)
        elif method == "neither" and r.status in _USABLE:
            why = "neither RoNW method reproduces the prospectus"
            cc = None if r.cross_check is None else replace(r.cross_check, mismatch=True)
            out.append(replace(r, status="REVIEW", cross_check=cc,
                               reason="; ".join(x for x in (r.reason, why) if x)))  # fmt: skip
        elif r.cross_check is not None and method in ("average", "closing"):
            note = f"prospectus uses the {method} method"
            r = replace(r, cross_check=replace(r.cross_check, note=note))
            if r.metric_id.endswith(method) and not r.cross_check.matches and r.status in _USABLE:
                why = f"differs from prospectus {r.cross_check.field_id} {r.cross_check.extracted}"
                r = replace(
                    r, status="REVIEW", reason="; ".join(x for x in (r.reason, why) if x),
                    cross_check=replace(r.cross_check, mismatch=True),
                )  # fmt: skip
            out.append(r)
        else:
            out.append(r)
    return out


def _cross_check(spec, period, value: Decimal, fact_map, source_of) -> CrossCheck | None:
    if not spec.cross_check:
        return None
    f = fact_map.get((spec.cross_check, period))
    if f is None or f.status not in _USABLE or f.value is None:
        return None
    return CrossCheck(
        spec.cross_check, _canon(value), f.value, values_match_at_display(value, f.value, spec.unit), source_of(f)
    )


# --- RoNW method -----------------------------------------------------------------------------


def ronw_method(
    results: list[MetricResult], facts: list[Fact]
) -> Literal["average", "closing", "neither", "undetermined"]:
    """Which net-worth basis does the prospectus's own RoNW use? Compared over the periods
    where both our methods and the extracted `financial.ronw` exist."""
    ext = {
        f.period: f.value
        for f in facts
        if f.field_id == "financial.ronw" and f.status in _USABLE and f.value is not None
    }
    avg = {r.period: r for r in results if r.metric_id == "ronw_average" and r.status in _USABLE}
    clo = {r.period: r for r in results if r.metric_id == "ronw_closing" and r.status in _USABLE}
    common = [p for p in ext if p in avg and p in clo]
    if not common:
        return "undetermined"
    a = sum(values_match_at_display(avg[p].result, ext[p], Unit.percent) for p in common)  # type: ignore[arg-type]
    c = sum(values_match_at_display(clo[p].result, ext[p], Unit.percent) for p in common)  # type: ignore[arg-type]
    if a == 0 and c == 0:
        return "neither"
    if a > c:
        return "average"
    if c > a:
        return "closing"
    return "undetermined"
