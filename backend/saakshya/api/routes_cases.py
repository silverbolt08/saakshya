from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from saakshya.api.app import get_session
from saakshya.auth import CurrentUser, require
from saakshya.case_service import create_case as create_case_record
from saakshya.db import iso_utc
from saakshya.domain import IssueProfile, LifecycleStage
from saakshya.models import Case, Document

router = APIRouter(tags=["cases"])


class CaseIn(BaseModel):
    slug: str
    issuer_name: str
    issue_profile: IssueProfile
    lifecycle_stage: LifecycleStage
    as_of: AwareDatetime


def case_out(case: Case) -> dict:
    return {
        "id": case.id,
        "slug": case.slug,
        "issuer_name": case.issuer_name,
        "issue_profile": case.issue_profile.value,
        "lifecycle_stage": case.lifecycle_stage.value,
        "as_of": iso_utc(case.as_of),
        "created_at": iso_utc(case.created_at),
    }


@router.post("/cases", status_code=201)
def create_case(
    body: CaseIn,
    user: CurrentUser = Depends(require("run")),
    session: Session = Depends(get_session),
) -> dict:
    try:
        case = create_case_record(
            session,
            slug=body.slug,
            issuer_name=body.issuer_name,
            issue_profile=body.issue_profile,
            lifecycle_stage=body.lifecycle_stage,
            as_of=body.as_of,
            actor=user.username,
        )
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, f"Case '{body.slug}' already exists") from None
    session.commit()
    return case_out(case)


@router.get("/cases/{case_id}", dependencies=[Depends(require("read"))])
def get_case(case_id: int, session: Session = Depends(get_session)) -> dict:
    case = session.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    rows = session.execute(
        select(Document.parse_status, func.count())
        .where(Document.case_id == case_id)
        .group_by(Document.parse_status)
    ).all()
    return {**case_out(case), "document_counts": {status.value: n for status, n in rows}}


class WhatIfIn(BaseModel):
    bid_amount: str  # INR crore as a decimal string, never a float


@router.post("/cases/{slug}/what-if")
def what_if_route(
    slug: str,
    body: WhatIfIn,
    request: Request,
    user: CurrentUser = Depends(require("run")),
    session: Session = Depends(get_session),
) -> dict:
    from saakshya.pipeline.analyse_job import parse_bid, report_to_dict, what_if

    if user.clearance != "dcm_only":
        raise HTTPException(403, "what-if results are DCM-only")
    if session.scalar(select(Case.id).where(Case.slug == slug)) is None:
        raise HTTPException(404, "Case not found")
    try:
        bid = parse_bid(body.bid_amount)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    try:
        report = what_if(
            session, slug, bid, actor=user.username, settings=request.app.state.settings
        )
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from None
    return report_to_dict(report)
