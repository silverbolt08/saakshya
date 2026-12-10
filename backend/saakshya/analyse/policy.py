"""The policy engine: every rule of config/policy_rules.yaml against the facts, the computed
metrics and the bank's current exposure.

A rule is PASS or FAIL only when every input is evidenced (a fact with status OK, a metric
with status OK). Anything missing, in conflict, awaiting review, unconfirmed or needing a
person's judgement is MANUAL_REVIEW, and any MANUAL_REVIEW makes the whole conclusion BLOCKED
(a FAIL is still listed in its reasons). Comparators run on the unrounded Decimal.
"""

import operator
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from saakshya.analyse.cme import CmeInputs, cme_values
from saakshya.analyse.facts import Fact
from saakshya.analyse.metrics import (
    InputLineage,
    MetricResult,
    MetricSpec,
    compute_metrics,
    format_value,
)
from saakshya.domain import Unit
from saakshya.policy.rules import PolicyRule, PolicyRuleSet

RuleStatus = Literal["PASS", "FAIL", "MANUAL_REVIEW", "CONDITIONAL"]
RATING_SCALE = [
    "AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-",
    "BB+", "BB", "BB-", "B+", "B", "B-", "C", "D",
]  # fmt: skip
_OPS = {">=": operator.ge, ">": operator.gt, "<": operator.lt, "<=": operator.le}
_RATING_RE = re.compile(
    r"(?<![A-Za-z0-9])(AAA|AA|A|BBB|BB|B|C|D)\s*([+\-\u2212\u2013])?(?![A-Za-z0-9])"
    r"(?=(?i:\s*(?:$|[/,;(\[]|stable\b|negative\b|positive\b|developing\b|outlook\b|with\b)))"
)
_NEAR_LIMIT = Decimal("0.1")
_UNUSABLE = ("MISSING", "INADMISSIBLE", "CONFLICT")


class CaseAnalysisConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cme_issuer_label: str
    bank_industry: str
    industry_mapping_confirmed_by: str | None = None
    rating_licence_cleared: bool = False


def load_case_config(path: Path | str) -> CaseAnalysisConfig:
    return CaseAnalysisConfig.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


@dataclass(frozen=True)
class RuleResult:
    rule_id: str
    title: str
    status: RuleStatus
    measure_display: str | None
    threshold: str | None
    comparator: str
    reasons: tuple[str, ...] = ()
    inputs: tuple[InputLineage, ...] = ()
    near_limit: bool = False


@dataclass(frozen=True)
class PolicyReport:
    results: tuple[RuleResult, ...]
    conclusion: Literal["CLEAR", "BREACH", "BLOCKED"]
    provisional: bool
    reasons: tuple[str, ...] = ()
    interim_loss: str | None = None


def policy_thresholds(rules: PolicyRuleSet) -> tuple[dict[str, Decimal], dict[str, Unit]]:
    """Numeric thresholds by rule id and their units, for compute_metrics."""
    thr: dict[str, Decimal] = {}
    units: dict[str, Unit] = {}
    for r in rules.rules:
        if r.threshold is not None and r.comparator != "rating_at_least":
            thr[r.id] = Decimal(r.threshold)
            units[r.id] = r.unit
    return thr, units


def analyse_policy(
    rules: PolicyRuleSet,
    specs: list[MetricSpec],
    facts: list[Fact],
    periods: list[str],
    cme: CmeInputs | None,
    bid: Decimal | None,
    case_cfg: CaseAnalysisConfig,
    as_of: datetime,
    *,
    doc_labels: dict[int, str] | None = None,
) -> PolicyReport:
    """Compute the metrics for this bid, then evaluate the rules."""
    thr, units = policy_thresholds(rules)
    metrics = compute_metrics(
        specs, facts, periods,
        cme=cme_values(cme) if cme else None,
        bid=bid, thresholds=thr, doc_labels=doc_labels, threshold_units=units,
    )  # fmt: skip
    return evaluate_policy(rules, facts, metrics, cme, case_cfg, as_of)


# --- helpers ---------------------------------------------------------------------------------


def _fact_line(f: Fact | None, fid: str) -> InputLineage:
    name = f"field:{fid}" + (f"@{f.period}" if f is not None and f.period else "")
    if f is None:
        return InputLineage(name, None, "MISSING", None)
    src = f"doc {f.document_id} p.{f.page_no}" if f.page_no is not None else None
    return InputLineage(name, f.value, f.status, src)


def _fact_problem(f: Fact | None, label: str) -> str | None:
    if f is None or f.status == "MISSING":
        return f"{label} missing"
    if f.status == "CONFLICT":
        return f"conflict in {label}"
    if f.status == "INADMISSIBLE":
        return f"{label} inadmissible"
    if f.status == "REVIEW":
        return f"{label} needs review"
    return None


def _parse_rating(text: str) -> str | None:
    m = _RATING_RE.search(text)
    if not m:
        return None
    grade = m.group(1) + (m.group(2) or "").replace("\u2212", "-").replace("\u2013", "-")
    return grade if grade in RATING_SCALE else None


def _rating_rule(rule: PolicyRule, fmap, case_cfg) -> RuleResult:
    rf = fmap.get(("rating.rating", None))
    of = fmap.get(("rating.rating_outlook", None))
    af = fmap.get(("rating.rating_agency", None))
    lines = (
        _fact_line(rf, "rating.rating"),
        _fact_line(of, "rating.rating_outlook"),
        _fact_line(af, "rating.rating_agency"),
    )
    mr: list[str] = []
    if rf is None or rf.status in ("MISSING", "INADMISSIBLE"):
        mr.append("no rating")
    elif rf.status == "CONFLICT":
        mr.append("conflict in rating.rating")
    elif rf.status == "REVIEW":
        mr.append("rating.rating needs review")
    grade = _parse_rating(rf.value) if rf is not None and rf.value else None
    if rf is not None and rf.value and grade is None:
        mr.append("rating not parseable")
    outlook_text = (of.value if of is not None and of.status != "MISSING" else None) or (
        rf.value if rf is not None and rf.value else ""
    )
    low = outlook_text.casefold()
    stable = "stable" in low
    if not any(w in low for w in ("stable", "negative", "developing", "watch")):
        mr.append("rating outlook not available")
    if of is not None and of.status == "REVIEW":
        mr.append("rating.rating_outlook needs review")
    if not case_cfg.rating_licence_cleared:
        mr.append("rating licence not cleared")
    display = (rf.value if rf is not None else None) or None
    base = {
        "rule_id": rule.id, "title": rule.title, "measure_display": display,
        "threshold": rule.threshold, "comparator": rule.comparator, "inputs": lines,
    }  # fmt: skip
    if mr:
        return RuleResult(status="MANUAL_REVIEW", reasons=tuple(mr), **base)
    assert grade is not None
    ok = RATING_SCALE.index(grade) <= RATING_SCALE.index(rule.threshold or "BBB-") and stable
    reasons = (
        (f"{grade} with a Stable outlook meets {rule.threshold} or better",)
        if ok
        else (
            f"{grade} / {outlook_text.strip()} does not meet {rule.threshold} or better with a Stable outlook",
        )
    )
    return RuleResult(status="PASS" if ok else "FAIL", reasons=reasons, **base)


def _fy_key(period: str) -> int:
    return int(period[2:])


def _profit_rule(rule: PolicyRule, facts: list[Fact]) -> RuleResult:
    pats = {f.period: f for f in facts if f.field_id == "financial.pat" and f.period}
    fys = sorted((p for p in pats if p.startswith("FY")), key=_fy_key, reverse=True)[:3]
    lines = tuple(_fact_line(pats[p], "financial.pat") for p in fys)
    base = {
        "rule_id": rule.id, "title": rule.title, "threshold": rule.threshold, "comparator": rule.comparator,
        "inputs": lines,
    }  # fmt: skip
    if len(fys) < 3:
        return RuleResult(
            status="MANUAL_REVIEW", measure_display=None,
            reasons=("fewer than three complete restated financial years available",), **base,
        )  # fmt: skip
    mr = [p for p in (_fact_problem(pats[y], f"financial.pat@{y}") for y in fys) if p]
    shown = "; ".join(
        f"{y} {format_value(Decimal(pats[y].value), Unit.INR_crore)}"
        for y in fys
        if pats[y].value is not None
    )
    if mr:
        return RuleResult(
            status="MANUAL_REVIEW", measure_display=shown or None, reasons=tuple(mr), **base
        )
    bad = [y for y in fys if Decimal(pats[y].value) <= 0]  # type: ignore[arg-type]
    if bad:
        return RuleResult(
            status="FAIL", measure_display=shown,
            reasons=(f"restated PAT not above zero in {', '.join(bad)}",), **base,
        )  # fmt: skip
    return RuleResult(
        status="PASS", measure_display=shown,
        reasons=(f"restated PAT above zero in {', '.join(sorted(fys, key=_fy_key))}",), **base,
    )  # fmt: skip


def _interim_loss(facts: list[Fact]) -> str | None:
    stubs = [
        f for f in facts
        if f.field_id == "financial.pat" and f.period and f.period.startswith("Q")
        and f.value is not None and f.status in ("OK", "REVIEW")
    ]  # fmt: skip
    for f in sorted(stubs, key=lambda x: x.period or "", reverse=True):
        v = Decimal(f.value)  # type: ignore[arg-type]
        if v < 0:
            return f"{f.period}: {format_value(v, Unit.INR_crore)} crore"
    return None


def _line_value(m: MetricResult, prefix: str) -> str | None:
    for i in m.inputs:
        if i.ref.startswith(prefix) and i.value is not None:
            return i.value
    return None


def _metric_rule(rule: PolicyRule, mmap, cme, case_cfg, effective_problem) -> RuleResult:
    mid = (rule.measure or "").removeprefix("metric.")
    m = mmap.get(mid)
    mr: list[str] = []
    if effective_problem:
        mr.append(effective_problem)
    if rule.id == "IP/EQ/4.3.1" and not case_cfg.industry_mapping_confirmed_by:
        mr.append("industry mapping to the Bank's taxonomy not confirmed")
    if rule.id == "IP/EQ/4.2.5" and (
        cme is None or not cme.confirmed.get("issuer_existing_holding")
    ):
        mr.append("existing holding of the Bank in this issuer not confirmed in the CME statement")
    if (
        cme is not None
        and rule.id in cme.limits
        and rule.threshold is not None
        and cme.limits[rule.id] != Decimal(rule.threshold)
    ):
        mr.append(f"CME limit differs from policy ({cme.limits[rule.id]} vs {rule.threshold})")
    lines = m.inputs if m is not None else ()
    value: Decimal | None = None
    display: str | None = None
    if m is None:
        mr.append(f"metric {mid} not computed")
    elif m.status in ("OK", "REVIEW"):
        value, display = m.result, m.display
        if m.status == "REVIEW":
            mr.append(f"needs review: {m.reason}")
    else:
        mr.append(m.reason or m.display)
    base = {
        "rule_id": rule.id, "title": rule.title, "measure_display": display, "threshold": rule.threshold,
        "comparator": rule.comparator, "inputs": tuple(lines),
    }  # fmt: skip
    if rule.status == "CONDITIONAL" and not effective_problem:
        return RuleResult(
            status="CONDITIONAL", reasons=tuple(rule.conditional_when) or ("applies after allotment",),
            **base,
        )  # fmt: skip
    if mr or value is None:
        return RuleResult(status="MANUAL_REVIEW", reasons=tuple(mr), **base)
    assert m is not None and rule.threshold is not None
    thr = Decimal(rule.threshold)
    ok = _OPS[rule.comparator](value, thr)
    unit = "crore" if m.unit == Unit.INR_crore else ("%" if m.unit == Unit.percent else "")
    existing = _line_value(m, "cme:")
    bid = _line_value(m, "proposal:")
    sum_text = (
        f"existing {existing} + bid {bid} = {display} "
        if m.unit == Unit.INR_crore and existing is not None and bid is not None
        else f"{display} "
    )
    near = False
    if ok:
        reasons = (
            f"{sum_text}within the {rule.comparator} {rule.threshold} {unit} test".replace(
                "  ", " "
            ),
        )
        if rule.comparator == "<=" and (rule.kind == "limit" or rule.id == "IP/EQ/4.3.1"):
            headroom = thr - value
            near = headroom < thr * _NEAR_LIMIT
            reasons = (*reasons, f"headroom {format_value(headroom, m.unit)} {unit}".strip())
            if near:
                reasons = (*reasons, "close to the limit (headroom under 10% of the limit)")
    else:
        verb = "exceeds the limit of" if rule.comparator == "<=" else f"fails {rule.comparator}"
        reasons = (f"{sum_text}{verb} {rule.threshold} {unit}".replace("  ", " "),)
    return RuleResult(status="PASS" if ok else "FAIL", reasons=reasons, near_limit=near, **base)


def evaluate_policy(
    rules: PolicyRuleSet,
    facts: list[Fact],
    metrics: list[MetricResult],
    cme: CmeInputs | None,
    case_cfg: CaseAnalysisConfig,
    as_of: datetime,
) -> PolicyReport:
    fmap = {(f.field_id, f.period): f for f in facts}
    mmap = {m.metric_id: m for m in metrics if m.period is None}
    effective_problem = (
        f"policy v{rules.version} takes effect on {rules.effective_date}, after {as_of.date()}"
        if rules.effective_date > as_of.date()
        else None
    )
    results: list[RuleResult] = []
    for rule in rules.rules:
        if rule.comparator == "rating_at_least":
            r = _rating_rule(rule, fmap, case_cfg)
            if effective_problem and r.status != "MANUAL_REVIEW":
                r = RuleResult(
                    **{**r.__dict__, "status": "MANUAL_REVIEW", "reasons": (effective_problem,)}
                )
            elif effective_problem:
                r = RuleResult(**{**r.__dict__, "reasons": (effective_problem, *r.reasons)})
        elif rule.comparator == "all_positive":
            r = _profit_rule(rule, facts)
            if effective_problem:
                r = RuleResult(
                    **{
                        **r.__dict__,
                        "status": "MANUAL_REVIEW",
                        "reasons": (effective_problem, *r.reasons),
                    }
                )
        else:
            r = _metric_rule(rule, mmap, cme, case_cfg, effective_problem)
        results.append(r)

    flagged = [r for r in results if r.status in ("MANUAL_REVIEW", "FAIL")]
    if any(r.status == "MANUAL_REVIEW" for r in results):
        conclusion = "BLOCKED"
    elif any(r.status == "FAIL" for r in results):
        conclusion = "BREACH"
    else:
        conclusion = "CLEAR"
    return PolicyReport(
        results=tuple(results),
        conclusion=conclusion,
        provisional=rules.signed_off_by is None,
        reasons=tuple(f"{r.rule_id} {r.status}: {'; '.join(r.reasons)}" for r in flagged),
        interim_loss=_interim_loss(facts),
    )
