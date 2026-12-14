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
from datetime import date, datetime
from decimal import Decimal
from itertools import pairwise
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
from saakshya.catalog import OfferStructure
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
    cme_max_age_days: int = 92  # the CME is quarterly
    offer_structure: OfferStructure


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
    if f.status == "NOT_APPLICABLE":
        return f"{label} not applicable"
    if f.status == "CONFLICT":
        return f"conflict in {label}"
    if f.status == "INADMISSIBLE":
        return f"{label} inadmissible"
    if f.status == "REVIEW":
        return f"{label} needs review"
    return None


def _norm(text: str) -> str:
    return text.replace("\u2212", "-").replace("\u2013", "-").replace("\u2010", "-")


_GRADE_RE = re.compile(r"(?<![A-Za-z0-9])(AAA|AA|A|BBB|BB|B|C|D)\s*([+-])?(?![A-Za-z0-9])")
_OUTLOOK_RE = re.compile(r"\b(stable|negative|positive|developing)\b", re.IGNORECASE)
_WATCH_RE = re.compile(r"\bwatch\b", re.IGNORECASE)


def _parse_rating(text: str) -> str | None:
    m = _RATING_RE.search(_norm(text))
    if not m:
        return None
    grade = m.group(1) + (m.group(2) or "")
    return grade if grade in RATING_SCALE else None


def rating_grade(text: str | None) -> str | None:
    """The one rating grade in a rating text (e.g. "BBB+"), or None when no grade or more than
    one grade parses."""
    rtext = _norm(text or "")
    if not rtext or len(_GRADE_RE.findall(rtext)) > 1:
        return None
    return _parse_rating(rtext)


def _rating_rule(rule: PolicyRule, fmap, case_cfg, as_of: datetime) -> RuleResult:
    rf = fmap.get(("rating.rating", None))
    of = fmap.get(("rating.rating_outlook", None))
    af = fmap.get(("rating.rating_agency", None))
    df = fmap.get(("rating.rating_date", None))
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
    rtext = _norm(rf.value) if rf is not None and rf.value else ""
    grade = _parse_rating(rtext) if rtext else None
    if len(_GRADE_RE.findall(rtext)) > 1:
        mr.append("more than one rating in rating.rating")
        grade = None
    elif rtext and grade is None:
        mr.append("rating not parseable")
    # The outlook comes from its own fact; the rating text is a fallback only when that fact
    # is absent (MISSING), never when it exists but is in conflict, under review or excluded.
    if of is not None and of.status != "MISSING":
        problem = _fact_problem(of, "rating.rating_outlook")
        if problem:
            mr.append(problem)
        otext = of.value or ""
    else:
        otext = rtext
    found = {w.casefold() for w in _OUTLOOK_RE.findall(otext)}
    if _WATCH_RE.search(otext) or _WATCH_RE.search(rtext):
        mr.append("rating on watch")
    if len(found) != 1:
        mr.append("rating outlook not available or ambiguous")
    stable = found == {"stable"}
    if af is None or af.status == "MISSING":
        mr.append("rating agency not available")
    else:
        problem = _fact_problem(af, "rating.rating_agency")
        if problem:
            mr.append(problem)
    if not case_cfg.rating_licence_cleared:
        mr.append("rating licence not cleared")
    elif df is not None and df.status == "OK" and df.value:
        try:
            age = (as_of.date() - date.fromisoformat(df.value)).days
        except ValueError:
            mr.append("rating date not parseable")
        else:
            if age < 0:
                mr.append("rating date after as_of")
            elif age > 365:
                mr.append("rating rationale older than 12 months on the IC date")
    elif df is not None and df.status != "MISSING":
        mr.append(_fact_problem(df, "rating.rating_date") or "rating date not usable")
    else:
        mr.append("rating date not available")
    # The measure is the parsed grade, never the raw (possibly long) rating text.
    shown = rating_grade(rtext)
    display = None if not rtext else (shown or "unparsed rating text (see exception)")
    base = {
        "rule_id": rule.id, "title": rule.title, "measure_display": display,
        "threshold": rule.threshold, "comparator": rule.comparator, "inputs": lines,
    }  # fmt: skip
    if mr:
        return RuleResult(status="MANUAL_REVIEW", reasons=tuple(mr), **base)
    assert grade is not None
    floor = _norm(rule.threshold or "BBB-")
    ok = RATING_SCALE.index(grade) <= RATING_SCALE.index(floor) and stable
    reasons = (
        (f"{grade} with a Stable outlook meets {floor} or better",)
        if ok
        else (f"{grade} / {otext.strip()} does not meet {floor} or better with a Stable outlook",)
    )
    return RuleResult(status="PASS" if ok else "FAIL", reasons=reasons, **base)


def _fy_key(period: str) -> int:
    return int(period[2:])


def _profit_rule(rule: PolicyRule, facts: list[Fact]) -> RuleResult:
    groups: dict[str, list[Fact]] = {}
    for f in facts:
        if f.field_id == "financial.pat" and f.period and f.period.startswith("FY"):
            groups.setdefault(f.period, []).append(f)
    fys = sorted(groups, key=_fy_key, reverse=True)[:3]
    lines = tuple(_fact_line(groups[p][0], "financial.pat") for p in fys)
    base = {
        "rule_id": rule.id, "title": rule.title, "threshold": rule.threshold,
        "comparator": rule.comparator, "inputs": lines,
    }  # fmt: skip

    def review(reasons, shown=None):
        return RuleResult(
            status="MANUAL_REVIEW", measure_display=shown, reasons=tuple(reasons), **base
        )

    if len(fys) < 3:
        return review(["fewer than three complete restated financial years available"])
    mr: list[str] = [f"duplicate financial.pat facts for {p}" for p in fys if len(groups[p]) > 1]
    keys = [_fy_key(p) for p in fys]
    if any(a - b != 1 for a, b in pairwise(keys)):
        mr.append(f"the three most recent years are not consecutive ({', '.join(fys)})")
    if mr:
        return review(mr)
    pats = {p: groups[p][0] for p in fys}
    mr = [x for x in (_fact_problem(pats[y], f"financial.pat@{y}") for y in fys) if x]
    shown = "; ".join(
        f"{y} {format_value(Decimal(pats[y].value), Unit.INR_crore)}"
        for y in fys
        if pats[y].value is not None
    )
    if mr:
        return review(mr, shown or None)
    # 4.2.3 is a sign test (restated PAT above zero in each year), so a mixed or unknown
    # basis does not change the answer; it is reported, never blocking.
    notes: list[str] = []
    chrono = sorted(fys, key=_fy_key)
    unknown = [y for y in chrono if pats[y].basis is None]
    if unknown:
        notes.append(f"basis unknown for {', '.join(unknown)}")
    known = [y for y in chrono if pats[y].basis is not None]
    if len({pats[y].basis for y in known}) > 1:
        runs: list[list[str]] = []
        for y in known:
            if runs and pats[runs[-1][-1]].basis == pats[y].basis:
                runs[-1].append(y)
            else:
                runs.append([y])
        detail = ", ".join(
            (r[0] if len(r) == 1 else f"{r[0]}\u2013{r[-1]}") + f" {pats[r[0]].basis}" for r in runs
        )
        notes.append(f"basis: {detail} (sign test unaffected)")
    loss = interim_loss(facts)
    if loss:
        notes.append(f"interim loss {loss} (stub period; outside the full-year test)")
    bad = [y for y in fys if Decimal(pats[y].value) <= 0]  # type: ignore[arg-type]
    if bad:
        return RuleResult(
            status="FAIL", measure_display=shown,
            reasons=(f"restated PAT not above zero in {', '.join(bad)}", *notes), **base,
        )  # fmt: skip
    return RuleResult(
        status="PASS", measure_display=shown,
        reasons=(f"restated PAT above zero in {', '.join(chrono)}", *notes), **base,
    )  # fmt: skip


def interim_loss(facts: list[Fact]) -> str | None:
    """The latest stub-period loss as text, or None (the report's interim-loss flag)."""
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


def _metric_rule(
    rule: PolicyRule, mmap, cme, case_cfg, effective_problem, cme_problem=None
) -> RuleResult:
    mid = (rule.measure or "").removeprefix("metric.")
    m = mmap.get(mid)
    mr: list[str] = []
    if effective_problem:
        mr.append(effective_problem)
    if cme_problem and any(i.startswith("cme.") for i in rule.inputs):
        mr.append(cme_problem)
    if rule.id == "IP/EQ/4.3.1" and not case_cfg.industry_mapping_confirmed_by:
        mr.append("industry mapping to the Bank's taxonomy not confirmed")
    if rule.id == "IP/EQ/4.2.5" and (
        cme is None or not cme.confirmed.get("issuer_existing_holding")
    ):
        mr.append("existing holding of the Bank in this issuer not confirmed in the CME statement")
        if cme is not None and "possible" in cme.sources.get("issuer_existing_holding", ""):
            mr.append(cme.sources["issuer_existing_holding"])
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


def flagged_reasons(results) -> tuple[str, ...]:
    """The report's reasons: every FAIL and MANUAL_REVIEW rule with its own reasons."""
    return tuple(
        f"{r.rule_id} {r.status}: {'; '.join(r.reasons)}"
        for r in results
        if r.status in ("MANUAL_REVIEW", "FAIL")
    )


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
    cme_problem = "CME summary not registered" if cme is None else None
    if cme is not None:
        if cme.as_on > as_of.date():
            cme_problem = "CME dated after as_of"
        elif (as_of.date() - cme.as_on).days > case_cfg.cme_max_age_days:
            cme_problem = f"CME as on {cme.as_on} older than {case_cfg.cme_max_age_days} days"
    results: list[RuleResult] = []
    for rule in rules.rules:
        if rule.comparator == "rating_at_least":
            r = _rating_rule(rule, fmap, case_cfg, as_of)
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
            r = _metric_rule(rule, mmap, cme, case_cfg, effective_problem, cme_problem)
        results.append(r)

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
        reasons=flagged_reasons(results),
        interim_loss=interim_loss(facts),
    )
