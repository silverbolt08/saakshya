"""One analysis of a case: facts, metrics, policy and exceptions, persisted in one transaction.

`run_analysis` resolves the facts of an extraction run (latest finished one unless named),
applies the case's reviewer overrides (`saakshya.analyse.overrides`), computes every metric
and evaluates the policy for the bid, builds the exception list, then writes the `AnalysisRun`
(already complete, never updated) with all its rows and the `analysis.finished` audit event in
a single commit. Dismissals of identical exceptions of the previous analysis are carried over
in the same transaction (`saakshya.review.carry_dismissals`). `analysis.started` is committed
first so a failure leaves a trace: on any error the rows are rolled back and one
`analysis.failed` event is written. `what_if` recomputes the bid-dependent metrics and the
policy from a persisted analysis for another bid; it only appends one `policy.what_if` audit
event.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.analyse.admissibility import document_admissible, load_admissibility
from saakshya.analyse.cme import CmeInputs, cme_values, read_cme
from saakshya.analyse.exceptions import ExceptionItem, build_exceptions
from saakshya.analyse.facts import Alternative, Fact, resolve_facts
from saakshya.analyse.materiality import load_materiality
from saakshya.analyse.metrics import (
    DOC_LABELS,
    CrossCheck,
    InputLineage,
    MetricResult,
    compute_metrics,
    load_metrics,
)
from saakshya.analyse.overrides import apply_overrides
from saakshya.analyse.policy import (
    CaseAnalysisConfig,
    PolicyReport,
    RuleResult,
    analyse_policy,
    evaluate_policy,
    flagged_reasons,
    interim_loss,
    load_case_config,
    policy_thresholds,
)
from saakshya.audit import append_event
from saakshya.case_config import case_config_path
from saakshya.catalog import load_field_catalog
from saakshya.db import utc_now
from saakshya.domain import DocType
from saakshya.eval.extraction import finished_runs
from saakshya.extract.llm_extract import case_periods
from saakshya.models import (
    AnalysisException,
    AnalysisRun,
    AuditEvent,
    Case,
    Document,
    FactRow,
    FieldCandidate,
    FieldOverride,
    MetricRow,
    PolicyRow,
)
from saakshya.policy.rules import load_policy_rules
from saakshya.review import carry_dismissals
from saakshya.settings import Settings, get_settings

log = logging.getLogger(__name__)
ACTOR = "cli"


@dataclass
class LoadedAnalysis:
    run: AnalysisRun
    facts: list[Fact]
    metrics: list[MetricResult]
    policy: PolicyReport
    exceptions: list[tuple[int, ExceptionItem]]


_BID_RE = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,2})?")  # ASCII digits only, used with fullmatch


class UnknownRunError(ValueError):
    """The named extraction run does not exist or never finished (an input error)."""


def parse_bid(value: object) -> Decimal:
    """A bid in INR crore: a plain decimal string (at most 6 integer and 2 fraction digits, so
    999999.99 at most), greater than zero. A Decimal is accepted through its plain text; a
    float or anything else is not."""
    if isinstance(value, Decimal):
        text = format(value, "f") if value.is_finite() else str(value)
    elif isinstance(value, str):
        text = value
    else:
        raise ValueError(f"bid must be a decimal string, not {type(value).__name__}")  # noqa: TRY004
    if not _BID_RE.fullmatch(text):
        raise ValueError(
            f"bid {text!r} must be a plain number of crore like 10 or 15.5 (up to 6 digits, 2 decimals)"
        )
    bid = Decimal(text)
    if bid <= 0:
        raise ValueError(f"bid must be greater than zero, got {text}")
    return bid


def _bid_text(bid: Decimal | None) -> str | None:
    return None if bid is None else format(bid, "f")


@dataclass
class _Context:
    case: Case
    settings: Settings
    catalog: object
    specs: list
    rules: object
    case_cfg: CaseAnalysisConfig
    periods: list[str]
    cme: CmeInputs | None
    labels: dict[int, str]
    docs: list[Document]


def _context(session: Session, settings: Settings, case: Case) -> _Context:
    cfg = settings.config_dir
    case_dir = settings.data_dir / "cases" / case.slug
    catalog = load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")
    docs = list(session.scalars(select(Document).where(Document.case_id == case.id).order_by(Document.id)))
    cme_doc = next((d for d in docs if d.doc_type == DocType.cme_summary and d.duplicate_of is None), None)
    case_cfg = load_case_config(case_config_path(settings, case.slug))
    cme = None
    if cme_doc is not None:
        path = Path(settings.storage_abs(cme_doc.storage_path))
        cme = read_cme(
            path, issuer_label=case_cfg.cme_issuer_label, bank_industry=case_cfg.bank_industry
        )
    return _Context(
        case=case,
        settings=settings,
        catalog=catalog,
        specs=load_metrics(cfg / "metrics.yaml", catalog),
        rules=load_policy_rules(cfg / "policy_rules.yaml", case_dir, cfg),
        case_cfg=case_cfg,
        periods=case_periods(session, case.id),
        cme=cme,
        labels={d.id: DOC_LABELS.get(d.doc_type.value, d.doc_type.value) for d in docs},
        docs=docs,
    )


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


CME_KEYS = ("cme_document_id", "cme_sha256", "cme_as_on")


def inputs_fingerprint(ctx: _Context) -> dict:
    """What an analysis depended on besides the facts: the CME file, the policy rules, the
    metric definitions and the case's analysis settings (file bytes hashed)."""
    cfg = ctx.settings.config_dir
    cme_doc = next(
        (d for d in ctx.docs if d.doc_type == DocType.cme_summary and d.duplicate_of is None), None
    )
    return {
        "cme_document_id": None if ctx.cme is None or cme_doc is None else cme_doc.id,
        "cme_sha256": None if ctx.cme is None or cme_doc is None
        else _sha(ctx.settings.storage_abs(cme_doc.storage_path)),
        "cme_as_on": None if ctx.cme is None else str(ctx.cme.as_on),
        "policy_rules_sha256": _sha(cfg / "policy_rules.yaml"),
        "policy_signed_off": ctx.rules.signed_off_by is not None,
        "metrics_sha256": _sha(cfg / "metrics.yaml"),
        "analysis_cfg_sha256": _sha(case_config_path(ctx.settings, ctx.case.slug)),
    }  # fmt: skip


def _case(session: Session, slug: str) -> Case:
    case = session.scalar(select(Case).where(Case.slug == slug))
    if case is None:
        raise ValueError(f"unknown case {slug!r}")
    return case


def _new_analysis_id(session: Session) -> str:
    base = f"{utc_now():%Y%m%dT%H%M%SZ}-analysis"
    run_id, n = base, 1
    while session.get(AnalysisRun, run_id) is not None:
        n += 1
        run_id = f"{base}-{n}"
    return run_id


def _counts(items, key) -> dict[str, int]:
    return dict(sorted(Counter(key(i) for i in items).items()))


def run_analysis(
    session: Session,
    case_slug: str,
    *,
    extraction_run: str | None = None,
    bid: Decimal | None = None,
    actor: str = ACTOR,
    settings: Settings | None = None,
) -> AnalysisRun:
    settings = settings or get_settings()
    case = _case(session, case_slug)
    runs = finished_runs(session, case_slug)
    if extraction_run is None:
        if not runs:
            raise ValueError(f"case {case_slug!r} has no finished extraction run; run extract first")
        extraction_run = runs[-1]
    elif extraction_run not in runs:
        raise UnknownRunError(f"case {case_slug!r} has no finished extraction run {extraction_run!r}")
    if bid is not None:
        bid = parse_bid(bid)
    case_id, as_of, stage = case.id, case.as_of, case.lifecycle_stage
    analysis_id = _new_analysis_id(session)
    append_event(
        session, case_id=case_id, actor=actor, action="analysis.started",
        entity_type="analysis", entity_id=analysis_id,
        after={"extraction_run": extraction_run, "bid_amount": _bid_text(bid)},
    )  # fmt: skip
    session.commit()
    try:
        ctx = _context(session, settings, case)
        cfg = settings.config_dir
        facts = resolve_facts(
            session, case_id, extraction_run, ctx.catalog,
            admissibility=load_admissibility(cfg / "admissibility.yaml"),
            materiality=load_materiality(cfg / "materiality.yaml"),
            offer_structure=ctx.case_cfg.offer_structure,
        )  # fmt: skip
        overrides = list(session.scalars(
            select(FieldOverride).where(FieldOverride.case_id == case_id).order_by(FieldOverride.id)
        ))  # fmt: skip
        chosen_ids = {o.chosen_candidate_id for o in overrides if o.chosen_candidate_id}
        chosen = (
            {c.id: c for c in session.scalars(
                select(FieldCandidate).where(FieldCandidate.id.in_(chosen_ids)))}
            if chosen_ids else {}
        )  # fmt: skip
        facts = apply_overrides(facts, overrides, chosen)
        applied = sorted({f.override_id for f in facts if f.override_id is not None})
        thr, units = policy_thresholds(ctx.rules)
        metrics = compute_metrics(
            ctx.specs, facts, ctx.periods,
            cme=cme_values(ctx.cme) if ctx.cme else None, bid=bid,
            thresholds=thr, doc_labels=ctx.labels, threshold_units=units,
        )  # fmt: skip
        policy = evaluate_policy(ctx.rules, facts, metrics, ctx.cme, ctx.case_cfg, as_of)
        adm = load_admissibility(cfg / "admissibility.yaml")
        inadmissible = [
            (d.id, why)
            for d in ctx.docs
            for ok, why in [document_admissible(d, case, adm)]
            if not ok
        ]
        items = build_exceptions(facts, metrics, policy, inadmissible, ctx.catalog, case.issue_profile)
        fingerprint = inputs_fingerprint(ctx)
        run = AnalysisRun(
            id=analysis_id, case_id=case_id, extraction_run_id=extraction_run,
            lifecycle_stage=stage, as_of=as_of, bid_amount=_bid_text(bid),
            conclusion=policy.conclusion, provisional=policy.provisional,
        )  # fmt: skip
        session.add(run)
        session.flush()
        session.add_all(_fact_row(analysis_id, f) for f in facts)
        session.add_all(_metric_row(analysis_id, m) for m in metrics)
        session.add_all(_policy_row(analysis_id, i, r) for i, r in enumerate(policy.results))
        session.add_all(_exception_row(analysis_id, e) for e in items)
        session.flush()
        carried = carry_dismissals(session, analysis_id)
        append_event(
            session, case_id=case_id, actor=actor, action="analysis.finished",
            entity_type="analysis", entity_id=analysis_id,
            after={
                "extraction_run": extraction_run, "bid_amount": _bid_text(bid),
                "conclusion": policy.conclusion, "provisional": policy.provisional,
                "inputs": fingerprint,
                "overrides_applied": applied,
                "dismissals_carried": carried,
                "facts": _counts(facts, lambda f: f.status),
                "metrics": _counts(metrics, lambda m: m.status),
                "rules": _counts(policy.results, lambda r: r.status),
                "exceptions": _counts(items, lambda e: f"{e.category}/{e.severity}"),
            },
        )  # fmt: skip
        session.commit()
    except BaseException as exc:
        try:
            session.rollback()
            append_event(
                session, case_id=case_id, actor=actor, action="analysis.failed",
                entity_type="analysis", entity_id=analysis_id,
                after={"error": f"{type(exc).__name__}: {exc}"[:500]},
            )  # fmt: skip
            session.commit()
        except Exception:
            log.exception("could not record analysis.failed for %s", analysis_id)
            session.rollback()
        raise
    return run


# --- row mapping -----------------------------------------------------------------------------


def _fact_row(aid: str, f: Fact) -> FactRow:
    return FactRow(
        analysis_id=aid, field_id=f.field_id, period=f.period, status=f.status, value=f.value,
        unit=f.unit, basis=f.basis, basis_source=f.basis_source, candidate_id=f.candidate_id,
        document_id=f.document_id, page_no=f.page_no, retrieved_at=f.retrieved_at, stale=f.stale,
        gates_passed=f.gates_passed,
        alternatives_json=json.dumps([asdict(a) for a in f.alternatives]),
        suggested_candidate_id=f.suggested_candidate_id,
        reasons_json=json.dumps(list(f.reasons)),
        gates_json=json.dumps(list(f.gates), ensure_ascii=False), quote=f.quote,
        override_id=f.override_id, review_state=f.review_state,
    )  # fmt: skip


def _lineage_json(lines) -> str:
    return json.dumps([asdict(i) for i in lines])


def _metric_row(aid: str, m: MetricResult) -> MetricRow:
    return MetricRow(
        analysis_id=aid, metric_id=m.metric_id, period=m.period, status=m.status,
        result=None if m.result is None else str(m.result), display=m.display, unit=m.unit,
        formula=m.formula, excel_hint=m.excel_hint, inputs_json=_lineage_json(m.inputs),
        refusal_code=m.refusal_code, reason=m.reason,
        cross_check_json=None if m.cross_check is None else json.dumps(asdict(m.cross_check)),
    )  # fmt: skip


def _policy_row(aid: str, ordinal: int, r: RuleResult) -> PolicyRow:
    return PolicyRow(
        analysis_id=aid, ordinal=ordinal, rule_id=r.rule_id, title=r.title, status=r.status,
        measure_display=r.measure_display, threshold=r.threshold, comparator=r.comparator,
        reasons_json=json.dumps(list(r.reasons)), inputs_json=_lineage_json(r.inputs),
        near_limit=r.near_limit,
    )  # fmt: skip


def _exception_row(aid: str, e: ExceptionItem) -> AnalysisException:
    return AnalysisException(analysis_id=aid, **asdict(e))


# --- reading back ------------------------------------------------------------------------------


_SUFFIX_RE = re.compile(r"-(\d+)$")


def _id_number(analysis_id: str) -> int:
    m = _SUFFIX_RE.search(analysis_id)
    return int(m.group(1)) if m else 1


def analysis_order_key(r: AnalysisRun) -> tuple:
    """Creation time; ties (same second) go to the higher numeric id suffix."""
    return (r.created_at, r.id.split("-")[0], _id_number(r.id))


def latest_analysis(session: Session, case_slug: str) -> AnalysisRun | None:
    """Newest by creation time; ties (same second) go to the higher numeric id suffix."""
    case = _case(session, case_slug)
    runs = session.scalars(select(AnalysisRun).where(AnalysisRun.case_id == case.id)).all()
    return max(runs, key=analysis_order_key, default=None)


def _lines(text: str) -> tuple[InputLineage, ...]:
    return tuple(InputLineage(**d) for d in json.loads(text))


def load_analysis(session: Session, analysis_id: str) -> LoadedAnalysis:
    run = session.get(AnalysisRun, analysis_id)
    if run is None:
        raise ValueError(f"no analysis {analysis_id!r}")
    facts = [
        Fact(
            r.field_id, r.period, r.status, r.value, r.unit,  # type: ignore[arg-type]
            basis=r.basis, basis_source=r.basis_source,  # type: ignore[arg-type]
            candidate_id=r.candidate_id, document_id=r.document_id, page_no=r.page_no,
            quote=r.quote, retrieved_at=r.retrieved_at, stale=r.stale,
            gates_passed=r.gates_passed,
            alternatives=tuple(Alternative(**a) for a in json.loads(r.alternatives_json)),
            suggested_candidate_id=r.suggested_candidate_id,
            reasons=tuple(json.loads(r.reasons_json)),
            gates=tuple(json.loads(r.gates_json)),
            override_id=r.override_id, review_state=r.review_state,  # type: ignore[arg-type]
        )
        for r in session.scalars(
            select(FactRow).where(FactRow.analysis_id == analysis_id).order_by(FactRow.id)
        )
    ]  # fmt: skip
    metrics = [
        MetricResult(
            r.metric_id, r.period, r.status, None if r.result is None else Decimal(r.result),  # type: ignore[arg-type]
            r.display, r.unit, r.formula, r.excel_hint, inputs=_lines(r.inputs_json),
            refusal_code=r.refusal_code, reason=r.reason,
            cross_check=None if r.cross_check_json is None
            else CrossCheck(**json.loads(r.cross_check_json)),
        )
        for r in session.scalars(
            select(MetricRow).where(MetricRow.analysis_id == analysis_id).order_by(MetricRow.id)
        )
    ]  # fmt: skip
    results = tuple(
        RuleResult(
            r.rule_id, r.title, r.status, r.measure_display, r.threshold, r.comparator,  # type: ignore[arg-type]
            reasons=tuple(json.loads(r.reasons_json)), inputs=_lines(r.inputs_json),
            near_limit=r.near_limit,
        )
        for r in session.scalars(
            select(PolicyRow).where(PolicyRow.analysis_id == analysis_id).order_by(PolicyRow.ordinal)
        )
    )  # fmt: skip
    policy = PolicyReport(
        results=results, conclusion=run.conclusion,  # type: ignore[arg-type]
        provisional=run.provisional, reasons=flagged_reasons(results),
        interim_loss=interim_loss(facts),
    )  # fmt: skip
    exceptions = [
        (
            e.id,
            ExceptionItem(e.category, e.severity, e.hard_block, e.entity_type,  # type: ignore[arg-type]
                          e.entity_id, e.period, e.message),
        )
        for e in session.scalars(
            select(AnalysisException)
            .where(AnalysisException.analysis_id == analysis_id)
            .order_by(AnalysisException.id)
        )
    ]  # fmt: skip
    return LoadedAnalysis(run, facts, metrics, policy, exceptions)


# --- what-if -----------------------------------------------------------------------------------


def what_if(
    session: Session,
    case_slug: str,
    bid: Decimal | str,
    *,
    actor: str,
    settings: Settings | None = None,
) -> PolicyReport:
    """Recompute the bid-dependent metrics and the policy for `bid` from the latest persisted
    analysis. Nothing is stored except one `policy.what_if` audit event (committed); the
    analysis itself is not touched. The CME file is read again."""
    bid = parse_bid(bid)
    settings = settings or get_settings()
    case = _case(session, case_slug)
    run = latest_analysis(session, case_slug)
    if run is None:
        raise LookupError(f"case {case_slug!r} has no analysis; run analyse first")
    loaded = load_analysis(session, run.id)
    ctx = _context(session, settings, case)
    report = analyse_policy(
        ctx.rules, ctx.specs, loaded.facts, ctx.periods, ctx.cme, bid, ctx.case_cfg, run.as_of,
        doc_labels=ctx.labels,
    )  # fmt: skip
    now = inputs_fingerprint(ctx)
    then = _analysis_fingerprint(session, run.id)
    changed = sorted(k for k in now if then is None or then.get(k) != now[k])
    if changed:
        report = _flag_changed_inputs(report, ctx.rules, run.id, changed)
    append_event(
        session, case_id=case.id, actor=actor, action="policy.what_if",
        entity_type="analysis", entity_id=run.id,
        after={
            "bid_amount": _bid_text(bid),
            "statuses": {r.rule_id: r.status for r in report.results},
            "conclusion": report.conclusion,
            "inputs": now,
            "inputs_changed": changed,
        },
    )  # fmt: skip
    session.commit()
    return report


def _analysis_fingerprint(session: Session, analysis_id: str) -> dict | None:
    ev = session.scalars(
        select(AuditEvent).where(
            AuditEvent.action == "analysis.finished", AuditEvent.entity_id == analysis_id
        )
    ).first()
    if ev is None or not ev.after_json:
        return None
    return json.loads(ev.after_json).get("inputs")


def _flag_changed_inputs(report: PolicyReport, rules, analysis_id: str, changed: list[str]):
    """The inputs differ from those the analysis used: the affected rules cannot be trusted, so
    they become MANUAL_REVIEW (a CME change touches the rules that read the CME; a change to
    the rules, metrics or settings touches every rule)."""
    why = f"inputs changed since analysis {analysis_id}: {', '.join(changed)}"
    only_cme = all(k in CME_KEYS for k in changed)
    cme_rules = {r.id for r in rules.rules if any(i.startswith("cme.") for i in r.inputs)}
    results = tuple(
        replace(r, status="MANUAL_REVIEW", reasons=(why, *r.reasons))
        if (not only_cme or r.rule_id in cme_rules)
        else r
        for r in report.results
    )
    return PolicyReport(
        results=results,
        conclusion="BLOCKED",
        provisional=report.provisional,
        reasons=(why, *flagged_reasons(results)),
        interim_loss=report.interim_loss,
    )


def report_to_dict(report: PolicyReport) -> dict:
    return asdict(report)


