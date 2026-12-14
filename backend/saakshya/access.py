"""Data tiers and masking: the one place that decides what a caller may see (spec A9).

Tiers are `public` < `internal` < `dcm_only`; a user's clearance is `internal` (viewer) or
`dcm_only` (everyone else). DCM-only data is everything that comes from the bank's CME file,
a proposal (the bid) or a policy threshold, and anything computed from them. Masking builds
new objects on a detached copy; nothing here touches an ORM row.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from saakshya.analyse.dsl import refs
from saakshya.analyse.exceptions import ExceptionItem
from saakshya.analyse.metrics import MetricResult, MetricSpec
from saakshya.analyse.policy import PolicyReport, RuleResult
from saakshya.domain import Confidentiality, LifecycleStage
from saakshya.models import Document

if TYPE_CHECKING:
    from saakshya.pipeline.analyse_job import LoadedAnalysis

Tier = Literal["public", "internal", "dcm_only"]
Clearance = Literal["internal", "dcm_only"]
MASKED_TEXT = "Masked \u2013 DCM-only"
MASKED_AUDIT = {"masked": "DCM-only"}
_RANK: dict[str, int] = {"public": 0, "internal": 1, "dcm_only": 2}
_TIER_OF = {
    Confidentiality.public: "public",
    Confidentiality.internal: "internal",
    Confidentiality.confidential: "dcm_only",
}
_DCM_KINDS = frozenset({"cme", "proposal", "threshold"})


def doc_tier(doc: Document) -> Tier:
    return _TIER_OF[doc.confidentiality]  # type: ignore[return-value]


def can_see(clearance: str, tier: str) -> bool:
    return _RANK[clearance] >= _RANK[tier]


def dcm_metric_ids(specs: list[MetricSpec]) -> frozenset[str]:
    """Metrics with a `cme:`, `proposal:` or `threshold:` ref, directly or through other metrics."""
    direct: dict[str, set[str]] = {}
    dcm: set[str] = set()
    for s in specs:
        rs = refs(s.node)
        if any(r.kind in _DCM_KINDS for r in rs):
            dcm.add(s.id)
        direct[s.id] = {r.id for r in rs if r.kind == "metric"}
    changed = True
    while changed:
        changed = False
        for mid, deps in direct.items():
            if mid not in dcm and deps & dcm:
                dcm.add(mid)
                changed = True
    return frozenset(dcm)


@dataclass(frozen=True)
class RunView:
    """A detached, read-only copy of an `AnalysisRun` row (masking never edits the row)."""

    id: str
    case_id: int
    extraction_run_id: str
    lifecycle_stage: LifecycleStage
    as_of: datetime
    bid_amount: str | None
    conclusion: str | None
    provisional: bool
    created_at: datetime

    @classmethod
    def of(cls, run) -> RunView:
        return cls(run.id, run.case_id, run.extraction_run_id, run.lifecycle_stage, run.as_of,
                   run.bid_amount, run.conclusion, run.provisional, run.created_at)  # fmt: skip


def _mask_metric(m: MetricResult) -> MetricResult:
    return replace(m, status="MASKED", result=None, display=MASKED_TEXT, inputs=(),
                   reason=None, cross_check=None)  # fmt: skip


def _mask_rule(r: RuleResult) -> RuleResult:
    return replace(r, measure_display=MASKED_TEXT, threshold=MASKED_TEXT,
                   reasons=(MASKED_TEXT,), inputs=(), near_limit=False)  # fmt: skip


def _status_word(e: ExceptionItem) -> str:
    if e.category == "policy_breach":
        if e.message.startswith("policy conclusion is BLOCKED"):
            return "BLOCKED"
        if " FAIL:" in e.message:
            return "FAIL"
        if "needs manual review" in e.message:
            return "needs manual review"
        return "flagged"
    return e.category.replace("_", " ")


def exception_is_dcm(e: ExceptionItem, dcm: frozenset[str]) -> bool:
    """An exception whose message (and any dismissal reason) is DCM-only."""
    return e.category == "policy_breach" or (e.entity_type == "metric" and e.entity_id in dcm)


def comment_is_dcm(entity_type: str, entity_id: str, dcm: frozenset[str]) -> bool:
    """A comment whose body is DCM-only. It fails closed: only a comment on a field, or on a
    metric that does not depend on DCM data, is shown below `dcm_only`. A rule, an exception, a
    note section or an output can carry DCM numbers."""
    if entity_type == "field":
        return False
    return not (entity_type == "metric" and entity_id not in dcm)


def _mask_exception(e: ExceptionItem) -> ExceptionItem:
    return replace(e, message=f"{e.entity_id} {_status_word(e)} \u2013 details masked (DCM-only)")


def mask_analysis(
    analysis: LoadedAnalysis, specs: list[MetricSpec], clearance: str
) -> LoadedAnalysis:
    """A new analysis with every DCM-only value masked (see module docstring); the input is
    returned unchanged for a `dcm_only` clearance."""
    if can_see(clearance, "dcm_only"):
        return analysis
    dcm = dcm_metric_ids(specs)
    metrics = [_mask_metric(m) if m.metric_id in dcm else m for m in analysis.metrics]
    policy = PolicyReport(
        results=tuple(_mask_rule(r) for r in analysis.policy.results),
        conclusion=analysis.policy.conclusion,
        provisional=analysis.policy.provisional,
        reasons=(MASKED_TEXT,),
        interim_loss=analysis.policy.interim_loss,
    )
    exceptions = [
        (
            i,
            _mask_exception(e)
            if exception_is_dcm(e, dcm)
            else e,
        )
        for i, e in analysis.exceptions
    ]
    run = replace(RunView.of(analysis.run), bid_amount=None)
    return type(analysis)(run, analysis.facts, metrics, policy, exceptions)  # type: ignore[arg-type]


def mask_hidden_documents(analysis: LoadedAnalysis, hidden_doc_ids: frozenset[int]) -> LoadedAnalysis:
    """A new analysis in which every fact citing a document above the caller's clearance
    (`hidden_doc_ids`) shows `MASKED_TEXT` for its value, quote and reasons, alternatives from
    hidden documents are dropped, and every metric fed by such a fact, at any depth, is masked
    like a DCM-only one. Nothing changes when no fact cites a hidden document."""
    hidden_facts = {
        (f.field_id, f.period) for f in analysis.facts if f.document_id in hidden_doc_ids
    }
    if not hidden_facts and not any(
        a.document_id in hidden_doc_ids for f in analysis.facts for a in f.alternatives
    ):
        return analysis
    facts = [
        replace(
            f,
            value=MASKED_TEXT if (f.field_id, f.period) in hidden_facts and f.value is not None
            else f.value,
            quote=MASKED_TEXT if (f.field_id, f.period) in hidden_facts and f.quote else f.quote,
            reasons=(MASKED_TEXT,) if (f.field_id, f.period) in hidden_facts and f.reasons
            else f.reasons,
            gates=() if (f.field_id, f.period) in hidden_facts else f.gates,
            alternatives=tuple(a for a in f.alternatives if a.document_id not in hidden_doc_ids),
        )
        for f in analysis.facts
    ]  # fmt: skip
    tainted = {f"field:{fid}" + (f"@{p}" if p else "") for fid, p in hidden_facts}
    masked_ids: set[tuple[str, str | None]] = set()
    changed = True
    while changed:  # a metric fed by a hidden fact, or by a metric that is
        changed = False
        for m in analysis.metrics:
            key = (m.metric_id, m.period)
            if key not in masked_ids and any(ln.ref in tainted for ln in m.inputs):
                masked_ids.add(key)
                tainted.add(f"metric:{m.metric_id}" + (f"@{m.period}" if m.period else ""))
                tainted.add(f"metric:{m.metric_id}")
                changed = True
    metrics = [_mask_metric(m) if (m.metric_id, m.period) in masked_ids else m
               for m in analysis.metrics]  # fmt: skip
    return type(analysis)(analysis.run, facts, metrics, analysis.policy, analysis.exceptions)  # type: ignore[arg-type]


def _mask_bid_keys(obj):
    if isinstance(obj, dict):
        return {
            k: (MASKED_TEXT if k == "bid_amount" and v is not None else _mask_bid_keys(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_mask_bid_keys(v) for v in obj]
    return obj


def mask_audit_event(
    d: dict,
    clearance: str,
    *,
    dcm_metrics: frozenset[str] = frozenset(),
    hidden_doc_ids: frozenset[str] = frozenset(),
) -> dict:
    """An audit event dict (`before`/`after` already decoded) as `clearance` may see it: a
    what-if event's before/after are replaced whole; a `bid_amount` key anywhere is masked;
    the reason of a dismissal of a DCM-only exception is masked; the hash and file name in a
    registration event of a hidden document (`hidden_doc_ids`, as strings) are masked; the
    body (reason) of a comment on a DCM-only entity (`comment_is_dcm`) is masked; and an
    override citing a hidden document has its values, quote and reason masked."""
    if can_see(clearance, "dcm_only"):
        return d
    out = copy.deepcopy(d)
    after = out.get("after") if isinstance(out.get("after"), dict) else {}
    if out.get("action") == "exception.dismissed" and (
        after.get("category") == "policy_breach" or after.get("entity") in dcm_metrics
    ):
        out["reason"] = MASKED_TEXT
    if out.get("action") == "comment.added" and comment_is_dcm(
        str(after.get("entity_type")), str(after.get("entity_id")), dcm_metrics
    ):
        out["reason"] = MASKED_TEXT
    cite = after.get("citation") if isinstance(after.get("citation"), dict) else {}
    if out.get("action") == "field.override" and str(cite.get("document_id")) in hidden_doc_ids:
        out["reason"] = MASKED_TEXT
        after["value"] = MASKED_TEXT
        cite["quote"] = MASKED_TEXT
        before = out.get("before") if isinstance(out.get("before"), dict) else {}
        if "value" in before:
            before["value"] = MASKED_TEXT
    if out.get("entity_type") == "document" and str(out.get("entity_id")) in hidden_doc_ids:
        for k in ("sha256", "file_name"):
            if k in after:
                after[k] = MASKED_TEXT
    if out.get("action") == "policy.what_if":
        for k in ("before", "after"):
            if out.get(k) is not None:
                out[k] = dict(MASKED_AUDIT)
        return out
    for k in ("before", "after"):
        if out.get(k) is not None:
            out[k] = _mask_bid_keys(out[k])
    return out
