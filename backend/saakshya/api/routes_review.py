"""Reviewer write routes: overrides, comments and exception dismissal.

Every refusal rolls back, so a refused request writes no row and no event. The mapping is
LookupError to 404, BulkDismissError to 409 and any other ValueError to 422. Values are
strings, never JSON numbers.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.access import (
    MASKED_TEXT,
    can_see,
    comment_is_dcm,
    dcm_metric_ids,
    doc_tier,
)
from saakshya.analyse.exceptions import BulkDismissError, dismiss_exceptions
from saakshya.analyse.metrics import load_metrics
from saakshya.api.app import get_session
from saakshya.auth import CurrentUser, require
from saakshya.catalog import load_field_catalog
from saakshya.db import iso_utc
from saakshya.models import (
    AnalysisException,
    AnalysisRun,
    Case,
    Comment,
    Document,
    ExceptionDismissal,
    FieldOverride,
)
from saakshya.review import add_comment, create_override
from saakshya.settings import Settings

router = APIRouter(tags=["review"])


def _case_or_404(session: Session, slug: str) -> Case:
    case = session.scalar(select(Case).where(Case.slug == slug))
    if case is None:
        raise HTTPException(404, "Case not found")
    return case


def _hidden_doc_ids(session: Session, case: Case, user: CurrentUser) -> set[int]:
    return {
        d.id
        for d in session.scalars(select(Document).where(Document.case_id == case.id))
        if not can_see(user.clearance, doc_tier(d))
    }


def _dcm_metrics(settings: Settings) -> frozenset[str]:
    cfg = settings.config_dir
    catalog = load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")
    return dcm_metric_ids(load_metrics(cfg / "metrics.yaml", catalog))


# --- overrides ---------------------------------------------------------------------------------


class OverrideIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_id: StrictStr
    period: StrictStr | None = None
    action: Literal["verify", "correct", "reject", "resolve"]
    reason: StrictStr
    value: StrictStr | None = None
    scale: Literal["none", "thousand", "lakh", "million", "crore"] = "none"
    candidate_id: StrictInt | None = None
    document_id: StrictInt | None = None
    page_no: StrictInt | None = None
    quote: StrictStr | None = None


def override_json(o: FieldOverride, *, hidden: bool = False) -> dict:
    """An override as the API shows it. `hidden`: the cited document is above the caller's
    clearance, so the values, quote and reason are masked."""
    mask = (lambda v: None if v is None else MASKED_TEXT) if hidden else (lambda v: v)
    return {
        "id": o.id,
        "field_id": o.field_id,
        "period": o.period,
        "action": o.action,
        "value": mask(o.value),
        "unit": None if o.unit is None else o.unit.value,
        "scale": o.scale,
        "replaced_value": mask(o.replaced_value),
        "replaced_status": o.replaced_status,
        "chosen_candidate_id": o.chosen_candidate_id,
        "citation": None if o.document_id is None else {
            "document_id": o.document_id, "page_no": o.page_no, "quote": mask(o.quote),
        },
        "reason": MASKED_TEXT if hidden else o.reason,
        "actor": o.actor,
        "based_on_analysis_id": o.based_on_analysis_id,
        "created_at": iso_utc(o.created_at),
    }  # fmt: skip


@router.post("/cases/{slug}/overrides", status_code=201)
def post_override(
    slug: str,
    body: OverrideIn,
    request: Request,
    user: CurrentUser = Depends(require("review")),
    session: Session = Depends(get_session),
) -> dict:
    try:
        o = create_override(
            session, slug, actor=user.username, settings=request.app.state.settings,
            **body.model_dump(),
        )  # fmt: skip
        session.commit()
    except LookupError as exc:
        session.rollback()
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        session.rollback()
        raise HTTPException(422, str(exc)) from None
    return override_json(o)


@router.get("/cases/{slug}/overrides")
def list_overrides(
    slug: str,
    field_id: str | None = None,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> list[dict]:
    case = _case_or_404(session, slug)
    q = select(FieldOverride).where(FieldOverride.case_id == case.id)
    if field_id is not None:
        q = q.where(FieldOverride.field_id == field_id)
    hidden = _hidden_doc_ids(session, case, user)
    return [
        override_json(o, hidden=o.document_id in hidden)
        for o in session.scalars(q.order_by(FieldOverride.id))
    ]


# --- comments ----------------------------------------------------------------------------------


class CommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_type: Literal["field", "metric", "rule", "note_section", "exception", "output"]
    entity_id: StrictStr
    period: StrictStr | None = None
    body: StrictStr


def comment_json(c: Comment, *, masked: bool = False) -> dict:
    return {
        "id": c.id,
        "entity_type": c.entity_type,
        "entity_id": c.entity_id,
        "period": c.period,
        "body": MASKED_TEXT if masked else c.body,
        "actor": c.actor,
        "created_at": iso_utc(c.created_at),
    }


@router.post("/cases/{slug}/comments", status_code=201)
def post_comment(
    slug: str,
    body: CommentIn,
    user: CurrentUser = Depends(require("comment")),
    session: Session = Depends(get_session),
) -> dict:
    try:
        c = add_comment(session, slug, actor=user.username, **body.model_dump())
        session.commit()
    except LookupError as exc:
        session.rollback()
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        session.rollback()
        raise HTTPException(422, str(exc)) from None
    return comment_json(c)


@router.get("/cases/{slug}/comments")
def list_comments(
    slug: str,
    request: Request,
    entity_type: str | None = None,
    entity_id: str | None = None,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> list[dict]:
    case = _case_or_404(session, slug)
    q = select(Comment).where(Comment.case_id == case.id)
    if entity_type is not None:
        q = q.where(Comment.entity_type == entity_type)
    if entity_id is not None:
        q = q.where(Comment.entity_id == entity_id)
    rows = list(session.scalars(q.order_by(Comment.id)))
    if can_see(user.clearance, "dcm_only"):
        return [comment_json(c) for c in rows]
    dcm = _dcm_metrics(request.app.state.settings)
    return [comment_json(c, masked=comment_is_dcm(c.entity_type, c.entity_id, dcm)) for c in rows]


# --- exception dismissal -----------------------------------------------------------------------


class DismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exception_ids: list[StrictInt]
    reason: StrictStr


def dismissal_json(d: ExceptionDismissal) -> dict:
    return {
        "id": d.id,
        "exception_id": d.exception_id,
        "actor": d.actor,
        "reason": d.reason,
        "carried_from": d.carried_from,
        "ts": iso_utc(d.ts),
    }


@router.post("/cases/{slug}/exceptions/dismiss", status_code=201)
def post_dismiss(
    slug: str,
    body: DismissIn,
    user: CurrentUser = Depends(require("review")),
    session: Session = Depends(get_session),
) -> list[dict]:
    case = _case_or_404(session, slug)
    ids = set(body.exception_ids)
    if ids:
        owned = set(
            session.scalars(
                select(AnalysisException.id)
                .join(AnalysisRun, AnalysisRun.id == AnalysisException.analysis_id)
                .where(AnalysisException.id.in_(ids), AnalysisRun.case_id == case.id)
            )
        )
        if ids - owned:
            raise HTTPException(404, f"unknown exceptions for case {slug!r}: {sorted(ids - owned)}")
    try:
        out = dismiss_exceptions(session, body.exception_ids, actor=user.username, reason=body.reason)
        session.commit()
    except BulkDismissError as exc:
        session.rollback()
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        session.rollback()
        raise HTTPException(422, str(exc)) from None
    return [dismissal_json(d) for d in out]
