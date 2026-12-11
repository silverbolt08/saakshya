"""One analysis of a case: facts, metrics, policy and exceptions, persisted in one transaction.

`run_analysis` resolves the facts of an extraction run (latest finished one unless named),
computes every metric and evaluates the policy for the bid, builds the exception list, then
writes the `AnalysisRun` (already complete, never updated) with all its rows and the
`analysis.finished` audit event in a single commit. `analysis.started` is committed first so a
failure leaves a trace: on any error the rows are rolled back and one `analysis.failed` event is
written. `what_if` recomputes the bid-dependent metrics and the policy from a persisted
analysis for another bid; it only appends one `policy.what_if` audit event.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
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
from saakshya.catalog import load_field_catalog
from saakshya.db import utc_now
from saakshya.domain import DocType
from saakshya.eval.extraction import finished_runs
from saakshya.extract.llm_extract import case_periods
from saakshya.models import (
    AnalysisException,
    AnalysisRun,
    Case,
    Document,
    FactRow,
    FieldCandidate,
    MetricRow,
    PolicyRow,
)
from saakshya.policy.rules import load_policy_rules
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


def parse_bid(value: object) -> Decimal:
    """A bid in INR crore: a positive, finite Decimal given as str or Decimal (never a float)."""
    if isinstance(value, Decimal):
        bid = value
    elif isinstance(value, str):
        try:
            bid = Decimal(value.strip())
        except InvalidOperation:
            raise ValueError(f"bid {value!r} is not a number") from None
    else:
        raise ValueError(f"bid must be a decimal string, not {type(value).__name__}")  # noqa: TRY004
    if not bid.is_finite() or bid <= 0:
        raise ValueError(f"bid must be a positive number of crore, got {bid}")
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
    case_cfg = load_case_config(case_dir / "analysis.yaml")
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
        raise ValueError(f"case {case_slug!r} has no finished extraction run {extraction_run!r}")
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
        )  # fmt: skip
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
        append_event(
            session, case_id=case_id, actor=actor, action="analysis.finished",
            entity_type="analysis", entity_id=analysis_id,
            after={
                "extraction_run": extraction_run, "bid_amount": _bid_text(bid),
                "conclusion": policy.conclusion, "provisional": policy.provisional,
                "facts": _counts(facts, lambda f: f.status),
                "metrics": _counts(metrics, lambda m: m.status),
                "rules": _counts(policy.results, lambda r: r.status),
                "exceptions": _counts(items, lambda e: f"{e.category}/{e.severity}"),
            },
        )  # fmt: skip
        session.commit()
    except BaseException as exc:
        session.rollback()
        append_event(
            session, case_id=case_id, actor=actor, action="analysis.failed",
            entity_type="analysis", entity_id=analysis_id,
            after={"error": f"{type(exc).__name__}: {exc}"[:500]},
        )  # fmt: skip
        session.commit()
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


def latest_analysis(session: Session, case_slug: str) -> AnalysisRun | None:
    case = _case(session, case_slug)
    return session.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.case_id == case.id)
        .order_by(AnalysisRun.created_at.desc(), AnalysisRun.id.desc())
        .limit(1)
    ).first()


def _lines(text: str) -> tuple[InputLineage, ...]:
    return tuple(InputLineage(**d) for d in json.loads(text))


def load_analysis(session: Session, analysis_id: str) -> LoadedAnalysis:
    run = session.get(AnalysisRun, analysis_id)
    if run is None:
        raise ValueError(f"no analysis {analysis_id!r}")
    quotes = dict(
        session.execute(
            select(FieldCandidate.id, FieldCandidate.quote).where(
                FieldCandidate.id.in_(
                    select(FactRow.candidate_id).where(
                        FactRow.analysis_id == analysis_id, FactRow.candidate_id.is_not(None)
                    )
                )
            )
        ).all()
    )
    facts = [
        Fact(
            r.field_id, r.period, r.status, r.value, r.unit,  # type: ignore[arg-type]
            basis=r.basis, basis_source=r.basis_source,  # type: ignore[arg-type]
            candidate_id=r.candidate_id, document_id=r.document_id, page_no=r.page_no,
            quote=quotes.get(r.candidate_id), retrieved_at=r.retrieved_at, stale=r.stale,
            gates_passed=r.gates_passed,
            alternatives=tuple(Alternative(**a) for a in json.loads(r.alternatives_json)),
            suggested_candidate_id=r.suggested_candidate_id,
            reasons=tuple(json.loads(r.reasons_json)),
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
    append_event(
        session, case_id=case.id, actor=actor, action="policy.what_if",
        entity_type="analysis", entity_id=run.id,
        after={
            "bid_amount": _bid_text(bid),
            "statuses": {r.rule_id: r.status for r in report.results},
            "conclusion": report.conclusion,
        },
    )  # fmt: skip
    session.commit()
    return report


def report_to_dict(report: PolicyReport) -> dict:
    return asdict(report)


