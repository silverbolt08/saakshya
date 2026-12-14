"""What changed between two output versions of a case, and which override caused each change.

Both versions' analyses go through `mask_analysis` (and hidden-document masking) for the
caller's clearance before anything is compared, so a diff never shows more than the caller's
own view of either version. Values are strings; nothing is computed here.
"""

from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.access import (
    MASKED_TEXT,
    can_see,
    doc_tier,
    mask_analysis,
    mask_hidden_documents,
)
from saakshya.analyse.metrics import load_metrics
from saakshya.catalog import load_field_catalog
from saakshya.models import Document, FieldOverride
from saakshya.pipeline.analyse_job import LoadedAnalysis, load_analysis
from saakshya.render.working import text_for
from saakshya.settings import Settings, get_settings
from saakshya.workflow import get_version


def _view(
    session: Session, analysis_id: str, specs, clearance: str, hidden: frozenset[int]
) -> LoadedAnalysis:
    a = load_analysis(session, analysis_id)
    return mask_hidden_documents(mask_analysis(a, specs, clearance), hidden)


def _fact_side(f) -> dict | None:
    return None if f is None else {"status": f.status, "value": f.value}


def _exc_key(e) -> tuple:
    return (e.category, e.entity_type, e.entity_id, e.period)


def _exc_json(e) -> dict:
    return {
        "category": e.category, "severity": e.severity, "hard_block": e.hard_block,
        "entity_type": e.entity_type, "entity_id": e.entity_id, "period": e.period,
        "message": e.message,
    }  # fmt: skip


def _exceptions(a: LoadedAnalysis, b: LoadedAnalysis) -> dict:
    """Matched by (category, entity_type, entity_id, period), as multisets."""
    left = Counter(_exc_key(e) for _, e in a.exceptions)
    right = Counter(_exc_key(e) for _, e in b.exceptions)
    added, removed = [], []
    seen_b: Counter = Counter()
    for _, e in b.exceptions:
        k = _exc_key(e)
        seen_b[k] += 1
        if seen_b[k] > left.get(k, 0):
            added.append(_exc_json(e))
    seen_a: Counter = Counter()
    for _, e in a.exceptions:
        k = _exc_key(e)
        seen_a[k] += 1
        if seen_a[k] > right.get(k, 0):
            removed.append(_exc_json(e))
    return {"added": added, "removed": removed}


def diff_versions(
    session: Session,
    case_slug: str,
    a: int,
    b: int,
    *,
    clearance: str,
    settings: Settings | None = None,
) -> dict:
    """Changes from version `a` to version `b` (see the module docstring). LookupError for an
    unknown case or version."""
    settings = settings or get_settings()
    case, ov_a = get_version(session, case_slug, a)
    _, ov_b = get_version(session, case_slug, b)
    cfg = settings.config_dir
    catalog = load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")
    specs = load_metrics(cfg / "metrics.yaml", catalog)
    hidden = frozenset(
        d.id
        for d in session.scalars(select(Document).where(Document.case_id == case.id))
        if not can_see(clearance, doc_tier(d))
    )
    va = _view(session, ov_a.analysis_id, specs, clearance, hidden)
    vb = _view(session, ov_b.analysis_id, specs, clearance, hidden)

    fa = {(f.field_id, f.period): f for f in va.facts}
    fb = {(f.field_id, f.period): f for f in vb.facts}
    facts = []
    for key in sorted(set(fa) | set(fb), key=lambda k: (k[0], k[1] or "")):
        x, y = fa.get(key), fb.get(key)
        before, after = _fact_side(x), _fact_side(y)
        if before == after:
            continue
        oa = x.override_id if x else None
        ob = y.override_id if y else None
        facts.append({
            "field_id": key[0], "period": key[1], "before": before, "after": after,
            "cause": ob if ob is not None and ob != oa else None,
        })  # fmt: skip

    ma = {(m.metric_id, m.period): text_for(m) for m in va.metrics}
    mb = {(m.metric_id, m.period): text_for(m) for m in vb.metrics}
    metrics = [
        {"metric_id": k[0], "period": k[1], "before": ma.get(k), "after": mb.get(k)}
        for k in sorted(set(ma) | set(mb), key=lambda k: (k[0], k[1] or ""))
        if ma.get(k) != mb.get(k)
    ]

    def rule_side(r) -> dict | None:
        return None if r is None else {"status": r.status, "measure": r.measure_display}

    ra = {r.rule_id: r for r in va.policy.results}
    rb = {r.rule_id: r for r in vb.policy.results}
    rules = []
    for rid in [*ra, *(r for r in rb if r not in ra)]:
        before, after = rule_side(ra.get(rid)), rule_side(rb.get(rid))
        if before != after:
            rules.append({"rule_id": rid, "before": before, "after": after})

    dcm = can_see(clearance, "dcm_only")
    applied_a = {f.override_id for f in va.facts if f.override_id is not None}
    new_ids = sorted({f.override_id for f in vb.facts if f.override_id is not None} - applied_a)
    causes = []
    if new_ids:
        for o in session.scalars(
            select(FieldOverride).where(FieldOverride.id.in_(new_ids)).order_by(FieldOverride.id)
        ):
            causes.append({
                "id": o.id, "action": o.action, "field_id": o.field_id, "period": o.period,
                "actor": o.actor,
                "reason": MASKED_TEXT if o.document_id in hidden else o.reason,
            })  # fmt: skip
    return {
        "case": case_slug,
        "from": a,
        "to": b,
        "analyses": {"before": ov_a.analysis_id, "after": ov_b.analysis_id},
        "facts": facts,
        "metrics": metrics,
        "rules": rules,
        "conclusion": {
            "before": {"conclusion": va.policy.conclusion, "provisional": va.policy.provisional},
            "after": {"conclusion": vb.policy.conclusion, "provisional": vb.policy.provisional},
        },
        "exceptions": _exceptions(va, vb),
        "bid": {
            "before": va.run.bid_amount if dcm else MASKED_TEXT,
            "after": vb.run.bid_amount if dcm else MASKED_TEXT,
        },
        "causes": causes,
    }
