from datetime import datetime

from sqlalchemy.orm import Session

from saakshya.audit import append_event
from saakshya.db import to_naive_utc
from saakshya.domain import IssueProfile, LifecycleStage
from saakshya.models import Case


def create_case(
    session: Session,
    *,
    slug: str,
    issuer_name: str,
    issue_profile: IssueProfile,
    lifecycle_stage: LifecycleStage,
    as_of: datetime,
    actor: str = "system",
) -> Case:
    """Insert a case and audit it. Raises IntegrityError on duplicate slug; caller commits."""
    case = Case(
        slug=slug,
        issuer_name=issuer_name,
        issue_profile=issue_profile,
        lifecycle_stage=lifecycle_stage,
        as_of=to_naive_utc(as_of),
    )
    session.add(case)
    session.flush()
    append_event(
        session,
        case_id=case.id,
        actor=actor,
        action="create_case",
        entity_type="case",
        entity_id=str(case.id),
        after={"slug": case.slug, "issuer_name": case.issuer_name},
    )
    return case
