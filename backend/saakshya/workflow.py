"""The review workflow of an output version: draft -> in_review -> changes_requested / approved.

The state of a version is the `to_state` of its latest `OutputTransition` (append-only), or
`draft`. Maker-checker is enforced here, on the server: whoever made anything that went into a
version (rendered it, wrote an override applied in its analysis, dismissed one of its
exceptions, or submitted it) cannot approve it. Every check runs before anything is written; a
transition writes one row and one `output.<action>` audit event, and the caller commits.
Errors: LookupError (unknown case or version, 404), PermissionError (403), StateError and
MakerCheckerError (409), ValueError (422).
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saakshya.audit import append_event
from saakshya.auth import CurrentUser
from saakshya.models import (
    AnalysisException,
    AuditEvent,
    Case,
    ExceptionDismissal,
    FactRow,
    FieldOverride,
    OutputTransition,
    OutputVersion,
)
from saakshya.review import CARRY_ACTOR, effective_dismisser

OutputState = Literal["draft", "in_review", "changes_requested", "approved"]
Action = Literal["submit", "return", "approve"]
# action -> (states it may start from, state it ends in, permission it needs)
MOVES: dict[str, tuple[tuple[str, ...], str, str]] = {
    "submit": (("draft", "changes_requested"), "in_review", "submit"),
    "return": (("in_review",), "changes_requested", "approve"),
    "approve": (("in_review",), "approved", "approve"),
}
MAKER_KINDS = ("render", "override", "dismissal", "submit")


class StateError(ValueError):
    """The move is not allowed from the version's current state, or the version is superseded."""


class MakerCheckerError(ValueError):
    """The approver made something that went into this version."""


def output_entity(case_slug: str, version: int) -> str:
    return f"{case_slug}/v{version}"


def transitions(session: Session, output_version_id: int) -> list[OutputTransition]:
    return list(
        session.scalars(
            select(OutputTransition)
            .where(OutputTransition.output_version_id == output_version_id)
            .order_by(OutputTransition.id)
        )
    )


def output_state(session: Session, output_version_id: int) -> OutputState:
    last = session.scalars(
        select(OutputTransition)
        .where(OutputTransition.output_version_id == output_version_id)
        .order_by(OutputTransition.id.desc())
    ).first()
    return "draft" if last is None else last.to_state  # type: ignore[return-value]


def maker_kinds(session: Session, ov: OutputVersion) -> dict[str, set[str]]:
    """username -> the kinds of maker they are for this version (see `MAKER_KINDS`)."""
    out: dict[str, set[str]] = {}

    def add(who: str | None, kind: str) -> None:
        if who and who != CARRY_ACTOR:
            out.setdefault(who, set()).add(kind)

    slug = session.scalar(select(Case.slug).where(Case.id == ov.case_id))
    for actor in session.scalars(
        select(AuditEvent.actor).where(
            AuditEvent.case_id == ov.case_id,
            AuditEvent.action == "output.rendered",
            AuditEvent.entity_id == output_entity(str(slug), ov.version),
        )
    ):
        add(actor, "render")
    for actor in session.scalars(
        select(FieldOverride.actor)
        .join(FactRow, FactRow.override_id == FieldOverride.id)
        .where(FactRow.analysis_id == ov.analysis_id)
    ):
        add(actor, "override")
    for d in session.scalars(
        select(ExceptionDismissal)
        .join(AnalysisException, AnalysisException.id == ExceptionDismissal.exception_id)
        .where(AnalysisException.analysis_id == ov.analysis_id)
    ):
        add(effective_dismisser(session, d), "dismissal")
    for t in transitions(session, ov.id):
        if t.action == "submit":
            add(t.actor, "submit")
    return out


def makers(session: Session, ov: OutputVersion) -> set[str]:
    """Everyone who made something that went into this version: its renderer, the authors of
    the overrides applied in its analysis, the people behind its exceptions' dismissals (a
    carried dismissal counts for the person who first dismissed it) and its submitters."""
    return set(maker_kinds(session, ov))


_KIND_TEXT = {
    "render": "rendered this version",
    "override": "authored an override applied in its analysis",
    "dismissal": "dismissed one of its exceptions",
    "submit": "submitted it",
}


def get_version(session: Session, case_slug: str, version: int) -> tuple[Case, OutputVersion]:
    case = session.scalar(select(Case).where(Case.slug == case_slug))
    if case is None:
        raise LookupError(f"unknown case {case_slug!r}")
    ov = session.scalar(
        select(OutputVersion).where(
            OutputVersion.case_id == case.id, OutputVersion.version == version
        )
    )
    if ov is None:
        raise LookupError(f"case {case_slug!r} has no output version v{version}")
    return case, ov


def transition(
    session: Session,
    case_slug: str,
    version: int,
    action: str,
    *,
    user: CurrentUser,
    reason: str | None,
) -> OutputTransition:
    """Move version `version` of the case by `action` (see the module docstring)."""
    if action not in MOVES:
        raise ValueError(f"unknown action {action!r}; expected one of {', '.join(MOVES)}")
    sources, target, permission = MOVES[action]
    case, ov = get_version(session, case_slug, version)
    if not user.can(permission):  # type: ignore[arg-type]
        raise PermissionError(f"role {user.role.value} lacks permission {permission}")
    latest = session.scalar(
        select(func.max(OutputVersion.version)).where(OutputVersion.case_id == case.id)
    )
    if latest != version:
        raise StateError(f"v{version} is superseded by v{latest}")
    state = output_state(session, ov.id)
    if state not in sources:
        raise StateError(f"cannot {action} v{version}: it is {state}")
    reason = reason.strip() if reason is not None else None
    if action == "return" and not reason:
        raise ValueError("a written reason is required to return a version")
    if action == "approve":
        kinds = maker_kinds(session, ov).get(user.username)
        if kinds:
            what = "; ".join(_KIND_TEXT[k] for k in MAKER_KINDS if k in kinds)
            raise MakerCheckerError(
                f"{user.username} cannot approve v{version}: they {what} "
                f"(maker: {', '.join(k for k in MAKER_KINDS if k in kinds)})"
            )
    t = OutputTransition(
        output_version_id=ov.id, action=action, from_state=state, to_state=target,
        actor=user.username, reason=reason or None,
    )  # fmt: skip
    session.add(t)
    session.flush()
    append_event(
        session, case_id=case.id, actor=user.username, action=f"output.{action}",
        entity_type="output_version", entity_id=output_entity(case.slug, version),
        before={"state": state},
        after={"state": target, "version": version, "transition_id": t.id},
        reason=reason or None, version=version,
    )  # fmt: skip
    return t
