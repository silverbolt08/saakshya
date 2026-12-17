"""Read endpoints of the reviewer workspace. Every analysis-backed payload goes through
`mask_analysis` for the caller's clearance; amounts are decimal strings, datetimes UTC ISO."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.access import (
    MASKED_TEXT,
    can_see,
    dcm_metric_ids,
    doc_tier,
    exception_is_dcm,
    mask_analysis,
    mask_audit_event,
)
from saakshya.analyse.admissibility import document_admissible, load_admissibility
from saakshya.analyse.facts import Alternative, Fact
from saakshya.analyse.metrics import MetricResult, MetricSpec, load_metrics
from saakshya.api.app import get_session
from saakshya.api.highlight import highlight_boxes
from saakshya.api.routes_cases import case_out
from saakshya.audit import verify_chain
from saakshya.auth import CurrentUser, require
from saakshya.catalog import FieldCatalog, load_field_catalog
from saakshya.db import iso_utc
from saakshya.models import (
    AuditEvent,
    Case,
    Document,
    ExceptionDismissal,
    FieldCandidate,
    OutputVersion,
    Page,
)
from saakshya.pipeline.analyse_job import (
    LoadedAnalysis,
    latest_analysis,
    load_analysis,
    report_to_dict,
)
from saakshya.policy.rules import PolicyRuleSet, load_policy_rules
from saakshya.render.style import doc_label
from saakshya.settings import Settings
from saakshya.verify.score import score_candidates
from saakshya.workflow import output_state

router = APIRouter(tags=["workspace"])
_PIPELINE = {
    "extraction_run_finished": "extraction.run_finished",
    "analysis_finished": "analysis.finished",
    "output_rendered": "output.rendered",
}


def _case_or_404(session: Session, slug: str) -> Case:
    case = session.scalar(select(Case).where(Case.slug == slug))
    if case is None:
        raise HTTPException(404, "Case not found")
    return case


def _catalog(settings: Settings) -> FieldCatalog:
    cfg = settings.config_dir
    return load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")


def _specs(settings: Settings, catalog: FieldCatalog) -> list[MetricSpec]:
    return load_metrics(settings.config_dir / "metrics.yaml", catalog)


def _masked_latest(
    session: Session, case: Case, settings: Settings, user: CurrentUser, catalog: FieldCatalog
) -> tuple[LoadedAnalysis | None, list[MetricSpec]]:
    run = latest_analysis(session, case.slug)
    specs = _specs(settings, catalog)
    if run is None:
        return None, specs
    return mask_analysis(load_analysis(session, run.id), specs, user.clearance), specs


# --- cases -------------------------------------------------------------------------------------


@router.get("/cases")
def list_cases(
    user: CurrentUser = Depends(require("read")), session: Session = Depends(get_session)
) -> list[dict]:
    out = []
    for case in session.scalars(select(Case).order_by(Case.id)):
        run = latest_analysis(session, case.slug)
        latest_ov = session.scalars(
            select(OutputVersion)
            .where(OutputVersion.case_id == case.id)
            .order_by(OutputVersion.version.desc())
        ).first()
        version = latest_ov.version if latest_ov else None
        out.append({
            "id": case.id,
            "slug": case.slug,
            "issuer_name": case.issuer_name,
            "issue_profile": case.issue_profile.value,
            "lifecycle_stage": case.lifecycle_stage.value,
            "as_of": iso_utc(case.as_of),
            "latest_analysis_id": run.id if run else None,
            "conclusion": run.conclusion if run else None,
            "provisional": run.provisional if run else None,
            "latest_version": version,
            "latest_state": output_state(session, latest_ov.id) if latest_ov else None,
            "pipeline": _pipeline_state(session, case.slug),
        })  # fmt: skip
    return out


def _pipeline_state(session: Session, slug: str) -> dict | None:
    from saakshya.pipeline.new_ipo import latest_job_for

    job = latest_job_for(session, slug)
    if job is None:
        return None
    stages = json.loads(job.stages_json)
    failed = next((s["name"] for s in stages if s["status"] in ("failed", "cancelled")), None)
    return {"job_id": job.id, "status": job.status, "failed_stage": failed}


@router.get("/cases/{slug}/summary")
def case_summary(
    slug: str,
    request: Request,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> dict:
    settings: Settings = request.app.state.settings
    case = _case_or_404(session, slug)
    docs = Counter(
        d.parse_status.value for d in session.scalars(select(Document).where(Document.case_id == case.id))
    )
    analysis, _ = _masked_latest(session, case, settings, user, _catalog(settings))
    facts = Counter(f.status for f in analysis.facts) if analysis else Counter()
    metrics = Counter(m.status for m in analysis.metrics) if analysis else Counter()
    by_category: dict[str, dict[str, int]] = {}
    hard = 0
    if analysis:
        dismissed = _dismissals(session, [i for i, _ in analysis.exceptions])
        for i, e in analysis.exceptions:
            sev = by_category.setdefault(e.category, {})
            sev[e.severity] = sev.get(e.severity, 0) + 1
            hard += e.hard_block and i not in dismissed
    pipeline = {}
    for key, action in _PIPELINE.items():
        ev = session.scalars(
            select(AuditEvent)
            .where(AuditEvent.case_id == case.id, AuditEvent.action == action)
            .order_by(AuditEvent.id.desc())
        ).first()
        pipeline[key] = None if ev is None else {"id": ev.id, "ts": iso_utc(ev.ts)}
    return {
        **case_out(case),
        "documents": dict(sorted(docs.items())),
        "facts": dict(sorted(facts.items())),
        "metrics": dict(sorted(metrics.items())),
        "exceptions": {"by_category": by_category, "open_hard_blocks": hard},
        "pipeline": pipeline,
    }


# --- facts -------------------------------------------------------------------------------------


class _FactView:
    """What building fact payloads needs: documents, candidate quotes and page words."""

    def __init__(self, session: Session, case: Case, analysis: LoadedAnalysis, user: CurrentUser):
        self.session, self.user = session, user
        self.docs = {
            d.id: d for d in session.scalars(select(Document).where(Document.case_id == case.id))
        }
        ids = {a.candidate_id for f in analysis.facts for a in f.alternatives}
        self.quotes = (
            dict(session.execute(select(FieldCandidate.id, FieldCandidate.quote)
                                 .where(FieldCandidate.id.in_(ids))).all())
            if ids else {}
        )  # fmt: skip
        self._pages: dict[tuple[int, int], Page | None] = {}

    def page(self, doc_id: int | None, page_no: int | None) -> Page | None:
        if doc_id is None or page_no is None:
            return None
        key = (doc_id, page_no)
        if key not in self._pages:
            self._pages[key] = self.session.scalars(
                select(Page).where(Page.document_id == doc_id, Page.page_no == page_no)
            ).first()
        return self._pages[key]

    def visible(self, doc_id: int | None) -> bool:
        if doc_id is None:
            return True
        doc = self.docs.get(doc_id)
        return doc is not None and can_see(self.user.clearance, doc_tier(doc))  # unknown: closed

    def highlight(self, doc_id: int | None, page_no: int | None, quote: str | None) -> list[dict]:
        page = self.page(doc_id, page_no)
        if page is None or not quote:
            return []
        return highlight_boxes(json.loads(page.words_json), quote)  # type: ignore[return-value]

    def alternative(self, a: Alternative) -> dict:
        quote = self.quotes.get(a.candidate_id)
        doc = self.docs.get(a.document_id)
        return {**asdict(a), "doc_label": doc_label(doc) if doc else None, "quote": quote,
                "highlight": self.highlight(a.document_id, a.page_no, quote)}  # fmt: skip


def _fact_item(f: Fact, spec, view: _FactView) -> dict:
    hidden = not view.visible(f.document_id)
    cite = None
    if f.document_id is not None and not hidden:
        doc = view.docs.get(f.document_id)
        cite = {
            "document_id": f.document_id,
            "page_no": f.page_no,
            "doc_label": doc_label(doc) if doc else None,
            "quote": f.quote,
        }
    return {
        "field_id": f.field_id,
        "label": spec.label if spec else f.field_id,
        "category": spec.category if spec else f.field_id.split(".", 1)[0],
        "period": f.period,
        "status": f.status,
        "value": MASKED_TEXT if hidden else f.value,
        "unit": f.unit.value,
        "basis": f.basis,
        "gates": [] if hidden else list(f.gates),
        "gates_passed": f.gates_passed,
        "citation": cite,
        "alternatives": [
            view.alternative(a) for a in f.alternatives if view.visible(a.document_id)
        ],
        "suggested_candidate_id": f.suggested_candidate_id,
        "reasons": [MASKED_TEXT] if hidden else list(f.reasons),
        "stale": f.stale,
        "retrieved_at": iso_utc(f.retrieved_at),
        "review_state": f.review_state,
        "override_id": f.override_id,
    }


def _facts_context(session, case, settings, user):
    catalog = _catalog(settings)
    analysis, _ = _masked_latest(session, case, settings, user, catalog)
    return catalog, analysis


@router.get("/cases/{slug}/facts")
def list_facts(
    slug: str,
    request: Request,
    status: str | None = None,
    category: str | None = None,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> list[dict]:
    case = _case_or_404(session, slug)
    catalog, analysis = _facts_context(session, case, request.app.state.settings, user)
    if analysis is None:
        return []
    specs = {s.id: s for s in catalog.for_profile(case.issue_profile)}
    view = _FactView(session, case, analysis, user)
    items = []
    for f in analysis.facts:
        spec = specs.get(f.field_id)
        if status and f.status != status:
            continue
        if category and (spec.category if spec else f.field_id.split(".", 1)[0]) != category:
            continue
        items.append(_fact_item(f, spec, view))
    return items


@router.get("/cases/{slug}/facts/{field_id}")
def fact_detail(
    slug: str,
    field_id: str,
    request: Request,
    period: str | None = None,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> dict:
    settings: Settings = request.app.state.settings
    case = _case_or_404(session, slug)
    catalog, analysis = _facts_context(session, case, settings, user)
    matches = [f for f in (analysis.facts if analysis else []) if f.field_id == field_id]
    fact = next((f for f in matches if f.period == period), None)
    if fact is None and period is None and len(matches) == 1:
        fact = matches[0]
    if fact is None or analysis is None:
        raise HTTPException(404, "Fact not found")
    specs = {s.id: s for s in catalog.for_profile(case.issue_profile)}
    view = _FactView(session, case, analysis, user)
    item = _fact_item(fact, specs.get(field_id), view)
    shown = item["citation"] is not None
    page = view.page(fact.document_id, fact.page_no) if shown else None
    return {
        **item,
        "page": None if page is None else {
            "width_pt": page.width_pt,
            "height_pt": page.height_pt,
            "printed_page_no": page.printed_page_no,
        },
        "highlight": view.highlight(fact.document_id, fact.page_no, fact.quote) if shown else [],
        "candidates": _candidates(session, case, analysis, fact, catalog, settings, view),
    }  # fmt: skip


def _candidates(session, case, analysis, fact, catalog, settings, view: _FactView) -> list[dict]:
    """Every candidate for the fact's (field, period) in the analysis's extraction run, with
    the gates scored over the admissible documents (the chosen one keeps the fact's gates)."""
    rows = list(session.scalars(
        select(FieldCandidate)
        .where(FieldCandidate.case_id == case.id,
               FieldCandidate.run_id == analysis.run.extraction_run_id,
               FieldCandidate.field_id == fact.field_id,
               FieldCandidate.period == fact.period)
        .order_by(FieldCandidate.id)
    ))  # fmt: skip
    rows = [c for c in rows if view.visible(c.document_id)]
    gates: dict[int, list[dict]] = {}
    if any(c.status == "found" for c in rows):
        rules = load_admissibility(settings.config_dir / "admissibility.yaml")
        admitted = {i for i, d in view.docs.items() if document_admissible(d, case, rules)[0]}
        scored = score_candidates(
            session, case.id, analysis.run.extraction_run_id, catalog, document_ids=admitted
        )
        for s in scored.get((fact.field_id, fact.period), []):
            gates[s.candidate.id] = [r.as_dict() for r in s.results]
    if fact.candidate_id is not None:
        gates[fact.candidate_id] = list(fact.gates)
    return [
        {
            "id": c.id,
            "extractor": c.extractor,
            "value": c.value,
            "document_id": c.document_id,
            "page_no": c.page_no,
            "quote": c.quote,
            "status": c.status,
            "gates": gates.get(c.id, []),
        }
        for c in rows
    ]


# --- metrics, policy, exceptions ---------------------------------------------------------------


def _metric_json(m: MetricResult, label: str | None) -> dict:
    return {
        "metric_id": m.metric_id,
        "label": label,
        "period": m.period,
        "status": m.status,
        "result": None if m.result is None else _dec(m.result),
        "display": m.display,
        "unit": m.unit.value,
        "formula": m.formula,
        "excel_hint": m.excel_hint,
        "inputs": [asdict(i) for i in m.inputs],
        "refusal_code": m.refusal_code,
        "reason": m.reason,
        "cross_check": None if m.cross_check is None else asdict(m.cross_check),
    }


def _dec(d: Decimal) -> str:
    return format(d, "f")


@router.get("/cases/{slug}/metrics")
def list_metrics(
    slug: str,
    request: Request,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> list[dict]:
    case = _case_or_404(session, slug)
    analysis, specs = _masked_latest(
        session, case, request.app.state.settings, user, _catalog(request.app.state.settings)
    )
    if analysis is None:
        return []
    labels = {s.id: s.label for s in specs}
    return [_metric_json(m, labels.get(m.metric_id)) for m in analysis.metrics]


@router.get("/cases/{slug}/policy")
def policy_report(
    slug: str,
    request: Request,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> dict:
    case = _case_or_404(session, slug)
    settings: Settings = request.app.state.settings
    run = latest_analysis(session, case.slug)
    if run is None:
        raise HTTPException(404, "No analysis for this case")
    full = load_analysis(session, run.id)
    specs = _specs(settings, _catalog(settings))
    analysis = mask_analysis(full, specs, user.clearance)
    cfg = settings.config_dir
    rules = load_policy_rules(cfg / "policy_rules.yaml", settings.data_dir / "cases" / slug, cfg)
    out = report_to_dict(analysis.policy)
    util = _utilisation(rules, full.metrics)
    dcm = can_see(user.clearance, "dcm_only")
    kinds = {r.id: r.kind for r in rules.rules}
    for r in out["results"]:
        rid = r["rule_id"]
        r["kind"] = kinds.get(rid)
        if not dcm and rid in util:
            r["utilisation_pct"] = MASKED_TEXT
        else:
            r["utilisation_pct"] = util.get(rid)
    return out


_PCT = Decimal("0.01")


def _utilisation(rules: PolicyRuleSet, metrics: list[MetricResult]) -> dict[str, str | None]:
    """Measure / limit x 100 (2 dp) for every `<=` limit test, keyed by rule id; None where the
    measure is not computed. The gauge on the Policy page renders this string as it is."""
    mmap = {m.metric_id: m for m in metrics if m.period is None}
    out: dict[str, str | None] = {}
    for rule in rules.rules:
        if rule.comparator != "<=" or rule.threshold is None:
            continue
        m = mmap.get((rule.measure or "").removeprefix("metric."))
        limit = Decimal(rule.threshold)
        if m is None or m.result is None or m.status not in ("OK", "REVIEW") or limit <= 0:
            out[rule.id] = None
            continue
        pct = (m.result / limit * 100).quantize(_PCT, rounding=ROUND_HALF_UP)
        out[rule.id] = _dec(pct)
    return out


def _dismissals(session: Session, ids: list[int]) -> dict[int, ExceptionDismissal]:
    if not ids:
        return {}
    return {
        d.exception_id: d
        for d in session.scalars(
            select(ExceptionDismissal).where(ExceptionDismissal.exception_id.in_(ids))
        )
    }


@router.get("/cases/{slug}/exceptions")
def list_exceptions(
    slug: str,
    request: Request,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> list[dict]:
    case = _case_or_404(session, slug)
    settings: Settings = request.app.state.settings
    analysis, specs = _masked_latest(session, case, settings, user, _catalog(settings))
    if analysis is None:
        return []
    dismissed = _dismissals(session, [i for i, _ in analysis.exceptions])
    dcm = dcm_metric_ids(specs)
    hide = not can_see(user.clearance, "dcm_only")
    return [
        {
            "id": i,
            "category": e.category,
            "severity": e.severity,
            "hard_block": e.hard_block,
            "entity_type": e.entity_type,
            "entity_id": e.entity_id,
            "period": e.period,
            "message": e.message,
            "dismissal": None if i not in dismissed else {
                "actor": dismissed[i].actor,
                "reason": MASKED_TEXT if hide and exception_is_dcm(e, dcm)
                else dismissed[i].reason,
                "ts": iso_utc(dismissed[i].ts),
                "carried_from": dismissed[i].carried_from,
            },
        }
        for i, e in analysis.exceptions
    ]  # fmt: skip


# --- audit -------------------------------------------------------------------------------------


def _event_json(e: AuditEvent) -> dict:
    return {
        "id": e.id,
        "ts": iso_utc(e.ts),
        "actor": e.actor,
        "action": e.action,
        "entity_type": e.entity_type,
        "entity_id": e.entity_id,
        "before": json.loads(e.before_json) if e.before_json else None,
        "after": json.loads(e.after_json) if e.after_json else None,
        "reason": e.reason,
        "version": e.version,
        "prev_hash": e.prev_hash,
        "hash": e.hash,
    }


@router.get("/cases/{slug}/audit")
def audit_events(
    slug: str,
    request: Request,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> list[dict]:
    case = _case_or_404(session, slug)
    events = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.case_id == case.id)
        .order_by(AuditEvent.id)
        .limit(limit)
        .offset(offset)
    )
    settings: Settings = request.app.state.settings
    dcm = dcm_metric_ids(_specs(settings, _catalog(settings)))
    hidden = frozenset(
        str(d.id)
        for d in session.scalars(select(Document).where(Document.case_id == case.id))
        if not can_see(user.clearance, doc_tier(d))
    )
    return [
        mask_audit_event(_event_json(e), user.clearance, dcm_metrics=dcm, hidden_doc_ids=hidden)
        for e in events
    ]


@router.get("/cases/{slug}/audit/verify", dependencies=[Depends(require("read"))])
def audit_verify(slug: str, session: Session = Depends(get_session)) -> dict:
    case = _case_or_404(session, slug)
    report = verify_chain(session, case.id)
    return {"ok": report.ok, "checked": report.checked, "first_bad_event_id": report.first_bad_event_id}
