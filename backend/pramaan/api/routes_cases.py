from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pramaan.api.app import get_session
from pramaan.audit import append_event
from pramaan.db import to_naive_utc
from pramaan.domain import IssueProfile, LifecycleStage
from pramaan.models import Case, Document

router = APIRouter(tags=["cases"])


class CaseIn(BaseModel):
    slug: str
    issuer_name: str
    issue_profile: IssueProfile
    lifecycle_stage: LifecycleStage
    as_of: datetime


def case_out(case: Case) -> dict:
    return {
        "id": case.id,
        "slug": case.slug,
        "issuer_name": case.issuer_name,
        "issue_profile": case.issue_profile.value,
        "lifecycle_stage": case.lifecycle_stage.value,
        "as_of": case.as_of.isoformat(),
        "created_at": case.created_at.isoformat(),
    }


@router.post("/cases", status_code=201)
def create_case(body: CaseIn, session: Session = Depends(get_session)) -> dict:
    case = Case(
        slug=body.slug,
        issuer_name=body.issuer_name,
        issue_profile=body.issue_profile,
        lifecycle_stage=body.lifecycle_stage,
        as_of=to_naive_utc(body.as_of),
    )
    session.add(case)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, f"Case '{body.slug}' already exists") from None
    append_event(
        session,
        case_id=case.id,
        actor="system",
        action="create_case",
        entity_type="case",
        entity_id=str(case.id),
        after={"slug": case.slug, "issuer_name": case.issuer_name},
    )
    session.commit()
    return case_out(case)


@router.get("/cases/{case_id}")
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
