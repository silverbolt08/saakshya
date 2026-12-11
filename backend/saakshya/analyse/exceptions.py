"""The exception list: everything in an analysis that a person has to look at.

`build_exceptions` is a pure mapping from facts, metrics, the policy report and the excluded
documents to `ExceptionItem`s (the table is in the Phase 3 plan, Task 6). Severity and
`hard_block` come from the mapping alone. A hard block cannot be dismissed in bulk and needs a
written reason; every dismissal is audited. Dismissals never edit an exception row.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.analyse.facts import Fact
from saakshya.analyse.metrics import MetricResult
from saakshya.analyse.policy import PolicyReport
from saakshya.audit import append_event
from saakshya.catalog import FieldCatalog
from saakshya.domain import IssueProfile
from saakshya.models import AnalysisException, AnalysisRun, ExceptionDismissal

EntityType = Literal["field", "metric", "rule", "document"]


@dataclass(frozen=True)
class ExceptionItem:
    category: str
    severity: str
    hard_block: bool
    entity_type: EntityType
    entity_id: str
    period: str | None
    message: str


class BulkDismissError(ValueError):
    """A bulk dismissal included a hard-block exception; nothing was dismissed."""


def _where(entity_id: str, period: str | None) -> str:
    return f"{entity_id}@{period}" if period else entity_id


def build_exceptions(
    facts: list[Fact],
    metrics: list[MetricResult],
    policy: PolicyReport,
    inadmissible_docs: list[tuple[int, str]],
    catalog: FieldCatalog,
    profile: IssueProfile,
) -> list[ExceptionItem]:
    critical = {s.id for s in catalog.for_profile(profile) if s.mandatory == "critical"}
    out: list[ExceptionItem] = []

    def add(category, severity, hard, etype, eid, period, message):
        out.append(ExceptionItem(category, severity, hard, etype, eid, period, message))

    for f in facts:
        w = _where(f.field_id, f.period)
        why = "; ".join(f.reasons)
        is_critical = f.field_id in critical
        if f.status in ("MISSING", "INADMISSIBLE"):
            what = "missing" if f.status == "MISSING" else "only in an inadmissible document"
            msg = f"{w} {what}" + (f" ({why})" if why else "")
            if is_critical:
                add("missing_field", "high", True, "field", f.field_id, f.period,
                    f"critical field {msg}")  # fmt: skip
            else:
                add("missing_field", "low", False, "field", f.field_id, f.period, msg)
        elif f.status == "CONFLICT":
            add("conflict", "high", True, "field", f.field_id, f.period,
                f"{w}: {why or 'sources disagree'}")  # fmt: skip
        elif f.status == "REVIEW":
            add("low_confidence", "medium", False, "field", f.field_id, f.period,
                f"{w} needs review" + (f": {why}" if why else ""))  # fmt: skip
        if f.stale:
            add("stale_data", "medium", False, "field", f.field_id, f.period,
                f"{w} is stale" + (f" ({why})" if why else ""))  # fmt: skip

    for doc_id, reason in inadmissible_docs:
        add("stale_data", "low", False, "document", str(doc_id),
            None, f"document {doc_id} not used: {reason}")  # fmt: skip

    for m in metrics:
        w = _where(m.metric_id, m.period)
        if m.status == "REFUSED":
            add("unsupported_calculation", "medium", False, "metric", m.metric_id, m.period,
                f"{w} refused: {m.reason or m.display}")  # fmt: skip
        elif (
            m.cross_check is not None and m.cross_check.mismatch and m.status in ("OK", "REVIEW")
        ):
            # the calculation is supported; it disagrees with the prospectus's own figure
            add("low_confidence", "medium", False, "metric", m.metric_id, m.period,
                f"{w}: {m.reason}")  # fmt: skip

    for r in policy.results:
        if r.status == "FAIL":
            add("policy_breach", "high", True, "rule", r.rule_id, None,
                f"{r.rule_id} FAIL: {'; '.join(r.reasons)}")  # fmt: skip
        elif r.status == "MANUAL_REVIEW":
            add("policy_breach", "medium", False, "rule", r.rule_id, None,
                f"{r.rule_id} needs manual review: {'; '.join(r.reasons)}")  # fmt: skip
    if policy.conclusion == "BLOCKED":
        add("policy_breach", "high", True, "rule", "conclusion", None,
            "policy conclusion is BLOCKED: " + (" | ".join(policy.reasons) or "rules need review"))  # fmt: skip
    if policy.interim_loss:
        # a disclosure flag for the reviewer, not a breach: low_confidence is the category
        # closest to "needs reviewer attention"; medium and never a hard block
        add("low_confidence", "medium", False, "rule", "interim_loss", None,
            f"interim loss: {policy.interim_loss}")  # fmt: skip
    return out


def dismiss_exceptions(
    session: Session, exception_ids: list[int], *, actor: str, reason: str
) -> list[ExceptionDismissal]:
    """Dismiss exceptions, one audit event each. The caller commits.

    ValueError: no ids, duplicate ids, an unknown or already dismissed id, or a hard block with
    a blank reason. BulkDismissError (a ValueError): two or more ids and any of them a hard
    block. Everything is checked before anything is written.
    """
    if not exception_ids:
        raise ValueError("no exceptions given")
    if len(set(exception_ids)) != len(exception_ids):
        raise ValueError("duplicate exception ids")
    rows = {
        e.id: e
        for e in session.scalars(
            select(AnalysisException).where(AnalysisException.id.in_(exception_ids))
        )
    }
    missing = sorted(set(exception_ids) - set(rows))
    if missing:
        raise ValueError(f"unknown exceptions: {missing}")
    done = sorted(
        session.scalars(
            select(ExceptionDismissal.exception_id).where(
                ExceptionDismissal.exception_id.in_(exception_ids)
            )
        )
    )
    if done:
        raise ValueError(f"already dismissed: {done}")
    hard = sorted(i for i, e in rows.items() if e.hard_block)
    if hard and len(exception_ids) > 1:
        raise BulkDismissError(
            f"hard-block exceptions {hard} cannot be dismissed in bulk; dismiss each one with a reason"
        )
    if hard and not reason.strip():
        raise ValueError("a hard-block exception needs a written reason")
    out: list[ExceptionDismissal] = []
    for eid in exception_ids:
        exc = rows[eid]
        d = ExceptionDismissal(exception_id=eid, actor=actor, reason=reason.strip())
        session.add(d)
        session.flush()
        case_id = session.scalar(
            select(AnalysisRun.case_id).where(AnalysisRun.id == exc.analysis_id)
        )
        append_event(
            session, case_id=case_id, actor=actor, action="exception.dismissed",
            entity_type="analysis_exception", entity_id=eid,
            after={"category": exc.category, "severity": exc.severity,
                   "hard_block": exc.hard_block, "entity": exc.entity_id,
                   "period": exc.period},
            reason=d.reason or None,
        )  # fmt: skip
        out.append(d)
    return out
