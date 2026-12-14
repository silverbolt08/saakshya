"""Reviewer actions: overrides, comments and dismissals carried into a new analysis.

Each action writes one append-only row and one audit event. The caller commits. Every check
runs before anything is written, so a refused action leaves no row and no event. Errors:
LookupError for an unknown case, field or (field, period), which the API maps to 404, and
ValueError for invalid input, which it maps to 422.
"""

from __future__ import annotations

import json
import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.analyse.overrides import OVERRIDE_ACTIONS
from saakshya.audit import append_event
from saakshya.catalog import load_field_catalog
from saakshya.domain import Unit
from saakshya.models import (
    AnalysisException,
    AnalysisRun,
    Case,
    Comment,
    Document,
    ExceptionDismissal,
    FactRow,
    FieldCandidate,
    FieldOverride,
    Page,
)
from saakshya.settings import Settings, get_settings
from saakshya.verify.gates import SCALE_FACTOR, quote_on_page, value_in_quote

COMMENT_ENTITY_TYPES = ("field", "metric", "rule", "note_section", "exception", "output")
CARRY_ACTOR = "system"
_DECIMAL_RE = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
_NUMERIC = {Unit.INR_crore, Unit.INR_per_share, Unit.shares, Unit.percent, Unit.ratio, Unit.count}


def _case(session: Session, slug: str) -> Case:
    case = session.scalar(select(Case).where(Case.slug == slug))
    if case is None:
        raise LookupError(f"unknown case {slug!r}")
    return case


def _where(field_id: str, period: str | None) -> str:
    return f"{field_id}@{period}" if period else field_id


def _check_value(value: str | None, unit: Unit) -> str:
    if value is None or not value.strip():
        raise ValueError("a value is required")
    value = value.strip()
    if unit in _NUMERIC:
        if not _DECIMAL_RE.fullmatch(value):
            raise ValueError(f"value {value!r} must be a plain decimal string like 852.18")
    elif unit is Unit.date:
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"value {value!r} must be an ISO date like 2026-10-14") from None
        if len(value) != 10:
            raise ValueError(f"value {value!r} must be an ISO date like 2026-10-14")
    return value


def _check_citation(
    session: Session, case: Case, unit: Unit, value: str | None, scale: str,
    document_id: int | None, page_no: int | None, quote: str | None,
) -> str:  # fmt: skip
    """Gates 1-2 on a reviewer's own value and citation; returns the cleaned value."""
    if document_id is None or page_no is None or quote is None or not quote.strip():
        raise ValueError("a corrected value needs value, document_id, page_no and quote")
    value = _check_value(value, unit)
    doc = session.get(Document, document_id)
    if doc is None or doc.case_id != case.id:
        raise ValueError(f"document {document_id} is not a document of case {case.slug!r}")
    page = session.scalar(
        select(Page).where(Page.document_id == document_id, Page.page_no == page_no)
    )
    if page is None:
        raise ValueError(f"document {document_id} has no page {page_no}")
    if not quote_on_page(quote, page.text, ocr=page.is_scanned):
        raise ValueError(f"the quote is not on page {page_no} of document {document_id}")
    if not value_in_quote(value, unit, quote, scale):  # type: ignore[arg-type]
        raise ValueError(f"value {value} (scale {scale}) is not in the quote")
    return value


def _fact_row(session: Session, analysis_id: str, field_id: str, period: str | None) -> FactRow:
    q = select(FactRow).where(FactRow.analysis_id == analysis_id, FactRow.field_id == field_id)
    q = q.where(FactRow.period.is_(None) if period is None else FactRow.period == period)
    row = session.scalars(q).first()
    if row is None:
        raise LookupError(f"no fact {_where(field_id, period)} in analysis {analysis_id}")
    return row


def create_override(
    session: Session,
    case_slug: str,
    *,
    field_id: str,
    period: str | None,
    action: str,
    actor: str,
    reason: str,
    value: str | None = None,
    scale: str = "none",
    candidate_id: int | None = None,
    document_id: int | None = None,
    page_no: int | None = None,
    quote: str | None = None,
    settings: Settings | None = None,
) -> FieldOverride:
    """Record a reviewer's decision on one fact of the latest analysis (see module docstring).
    It takes effect at the next analysis. Writes one `field.override` event."""
    from saakshya.pipeline.analyse_job import latest_analysis

    if reason is None or not reason.strip():
        raise ValueError("a written reason is required")
    if action not in OVERRIDE_ACTIONS:
        raise ValueError(f"unknown action {action!r}; expected one of {', '.join(OVERRIDE_ACTIONS)}")
    if scale not in SCALE_FACTOR:
        raise ValueError(f"unknown scale {scale!r}")
    settings = settings or get_settings()
    case = _case(session, case_slug)
    cfg = settings.config_dir
    catalog = load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")
    spec = next((s for s in catalog.for_profile(case.issue_profile) if s.id == field_id), None)
    if spec is None:
        raise LookupError(f"field {field_id!r} is not in the catalog for case {case_slug!r}")
    run = latest_analysis(session, case_slug)
    if run is None:
        raise LookupError(f"case {case_slug!r} has no analysis; run analyse first")
    fact = _fact_row(session, run.id, field_id, period)
    where = _where(field_id, period)
    chosen: FieldCandidate | None = None
    if action == "verify":
        if fact.status not in ("OK", "REVIEW") or fact.value is None:
            raise ValueError(f"only an OK or REVIEW fact can be verified; {where} is {fact.status}")
        value, scale, document_id, page_no, quote = None, "none", None, None, None
    elif action == "correct":
        value = _check_citation(session, case, spec.unit, value, scale, document_id, page_no, quote)
    elif action == "resolve":
        if fact.status != "CONFLICT":
            raise ValueError(f"only a CONFLICT can be resolved; {where} is {fact.status}")
        if candidate_id is not None:
            if any(x is not None for x in (value, document_id, page_no, quote)):
                raise ValueError("give either candidate_id or a value with its citation, not both")
            alts = {a["candidate_id"] for a in json.loads(fact.alternatives_json)}
            if candidate_id not in alts:
                raise ValueError(f"candidate {candidate_id} is not an alternative of {where}")
            chosen = session.get(FieldCandidate, candidate_id)
            if chosen is None or chosen.case_id != case.id:
                raise ValueError(f"candidate {candidate_id} is not an alternative of {where}")
            value, scale = chosen.value, chosen.scale
            document_id, page_no, quote = chosen.document_id, chosen.page_no, chosen.quote
        else:
            value = _check_citation(
                session, case, spec.unit, value, scale, document_id, page_no, quote
            )
    else:  # reject
        value, scale, document_id, page_no, quote = None, "none", None, None, None
    o = FieldOverride(
        case_id=case.id, field_id=field_id, period=period, action=action, value=value,
        unit=spec.unit, scale=scale, replaced_value=fact.value, replaced_status=fact.status,
        chosen_candidate_id=chosen.id if chosen is not None else None,
        document_id=document_id, page_no=page_no, quote=quote, reason=reason.strip(),
        actor=actor, based_on_analysis_id=run.id,
    )  # fmt: skip
    session.add(o)
    session.flush()
    citation = (
        None if document_id is None
        else {"document_id": document_id, "page_no": page_no, "quote": quote}
    )  # fmt: skip
    append_event(
        session, case_id=case.id, actor=actor, action="field.override",
        entity_type="field_override", entity_id=o.id,
        before={"field_id": field_id, "period": period, "value": fact.value,
                "status": fact.status},
        after={"action": action, "field_id": field_id, "period": period, "value": value,
               "scale": scale, "candidate_id": o.chosen_candidate_id, "citation": citation,
               "based_on_analysis_id": run.id},
        reason=o.reason,
    )  # fmt: skip
    return o


def add_comment(
    session: Session,
    case_slug: str,
    *,
    entity_type: str,
    entity_id: str,
    period: str | None,
    body: str,
    actor: str,
) -> Comment:
    """Append a comment. Writes one `comment.added` event (the body is the event's reason)."""
    if entity_type not in COMMENT_ENTITY_TYPES:
        raise ValueError(
            f"unknown entity_type {entity_type!r}; expected one of {', '.join(COMMENT_ENTITY_TYPES)}"
        )
    if entity_id is None or not entity_id.strip():
        raise ValueError("entity_id is required")
    if body is None or not body.strip():
        raise ValueError("a comment body is required")
    case = _case(session, case_slug)
    c = Comment(case_id=case.id, entity_type=entity_type, entity_id=entity_id.strip(),
                period=period, body=body.strip(), actor=actor)  # fmt: skip
    session.add(c)
    session.flush()
    append_event(
        session, case_id=case.id, actor=actor, action="comment.added",
        entity_type="comment", entity_id=c.id,
        after={"entity_type": c.entity_type, "entity_id": c.entity_id, "period": period},
        reason=c.body,
    )  # fmt: skip
    return c


# --- dismissals carried into a new analysis ----------------------------------------------------


def root_dismissal(session: Session, d: ExceptionDismissal) -> ExceptionDismissal:
    """The human dismissal a carried one stands for (itself if it was not carried)."""
    seen: set[int] = set()
    while d.carried_from is not None and d.id not in seen:
        seen.add(d.id)
        nxt = session.get(ExceptionDismissal, d.carried_from)
        if nxt is None:
            break
        d = nxt
    return d


def effective_dismisser(session: Session, d: ExceptionDismissal) -> str:
    """Who really dismissed the exception: a carried dismissal's actor is `system`, so follow
    `carried_from` back to the person."""
    return root_dismissal(session, d).actor


def _key(e: AnalysisException) -> tuple:
    return (e.category, e.entity_type, e.entity_id, e.period, e.message)


def _previous_analysis(session: Session, new: AnalysisRun) -> AnalysisRun | None:
    from saakshya.pipeline.analyse_job import analysis_order_key

    runs = session.scalars(
        select(AnalysisRun).where(AnalysisRun.case_id == new.case_id, AnalysisRun.id != new.id)
    ).all()
    earlier = [r for r in runs if analysis_order_key(r) < analysis_order_key(new)]
    return max(earlier, key=analysis_order_key, default=None)


def carry_dismissals(session: Session, new_analysis_id: str) -> int:
    """Dismiss again, as `system`, each exception of the new analysis that exactly matches
    (category, entity, period, message) a dismissed exception of the case's previous analysis.
    Each carried dismissal points at the original human dismissal (`carried_from`) and writes
    one `exception.dismissed` event. The caller commits. Returns the count."""
    new = session.get(AnalysisRun, new_analysis_id)
    if new is None:
        raise LookupError(f"no analysis {new_analysis_id!r}")
    prev = _previous_analysis(session, new)
    if prev is None:
        return 0
    old_rows = session.execute(
        select(AnalysisException, ExceptionDismissal)
        .join(ExceptionDismissal, ExceptionDismissal.exception_id == AnalysisException.id)
        .where(AnalysisException.analysis_id == prev.id)
        .order_by(AnalysisException.id)
    ).all()
    pool: dict[tuple, list[tuple[AnalysisException, ExceptionDismissal]]] = {}
    for e, d in old_rows:
        pool.setdefault(_key(e), []).append((e, d))
    if not pool:
        return 0
    done = set(
        session.scalars(
            select(ExceptionDismissal.exception_id)
            .join(AnalysisException, AnalysisException.id == ExceptionDismissal.exception_id)
            .where(AnalysisException.analysis_id == new.id)
        )
    )
    count = 0
    for e in session.scalars(
        select(AnalysisException)
        .where(AnalysisException.analysis_id == new.id)
        .order_by(AnalysisException.id)
    ):
        matches = pool.get(_key(e))
        if e.id in done or not matches:
            continue
        old_e, old_d = matches.pop(0)
        root = root_dismissal(session, old_d)
        d = ExceptionDismissal(
            exception_id=e.id, actor=CARRY_ACTOR,
            reason=f"carried from exception {old_e.id}: {root.reason}", carried_from=root.id,
        )  # fmt: skip
        session.add(d)
        session.flush()
        append_event(
            session, case_id=new.case_id, actor=CARRY_ACTOR, action="exception.dismissed",
            entity_type="analysis_exception", entity_id=e.id,
            after={"category": e.category, "severity": e.severity, "hard_block": e.hard_block,
                   "entity": e.entity_id, "period": e.period, "carried_from": root.id,
                   "carried_from_exception": old_e.id, "dismissed_by": root.actor},
            reason=d.reason,
        )  # fmt: skip
        count += 1
    return count
