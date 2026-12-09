import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pramaan.db import utc_now
from pramaan.models import AuditEvent

GENESIS_HASH = "0" * 64
_MAX_ATTEMPTS = 5


def _tail_hash(session: Session) -> str:
    last = session.scalar(select(AuditEvent.hash).order_by(AuditEvent.id.desc()).limit(1))
    return last or GENESIS_HASH


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    checked: int
    first_bad_event_id: int | None


def _canonical_json(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def _compute_hash(e: AuditEvent) -> str:
    payload = {
        "case_id": e.case_id,
        "actor": e.actor,
        "action": e.action,
        "entity_type": e.entity_type,
        "entity_id": e.entity_id,
        "before_json": e.before_json,
        "after_json": e.after_json,
        "reason": e.reason,
        "version": e.version,
        "ts": e.ts.isoformat(),  # naive UTC, round-trips through the DB
    }
    return hashlib.sha256((e.prev_hash + _canonical_json(payload)).encode("utf-8")).hexdigest()


def append_event(
    session: Session,
    *,
    case_id: int | None,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: str | int,
    before: dict | None = None,
    after: dict | None = None,
    reason: str | None = None,
    version: int | None = None,
) -> AuditEvent:
    """Append to the global hash chain and flush; the caller commits.

    The unique constraint on prev_hash rejects a forked append (two writers that read the
    same tail); the insert runs in a savepoint and is retried against the fresh tail.
    """
    for attempt in range(_MAX_ATTEMPTS):
        event = AuditEvent(
            case_id=case_id,
            actor=actor,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id),
            before_json=None if before is None else _canonical_json(before),
            after_json=None if after is None else _canonical_json(after),
            reason=reason,
            version=version,
            ts=utc_now(),
            prev_hash=_tail_hash(session),
        )
        event.hash = _compute_hash(event)
        try:
            with session.begin_nested():
                session.add(event)
                session.flush()
        except IntegrityError:
            if attempt == _MAX_ATTEMPTS - 1:
                raise
            continue
        return event
    raise AssertionError("unreachable")


def verify_chain(session: Session, case_id: int | None = None) -> ChainReport:
    """Walk the whole (global) chain; `case_id` only filters which events are counted."""
    prev = GENESIS_HASH
    checked = 0
    for e in session.scalars(select(AuditEvent).order_by(AuditEvent.id)):
        if e.prev_hash != prev or e.hash != _compute_hash(e):
            return ChainReport(ok=False, checked=checked, first_bad_event_id=e.id)
        prev = e.hash
        if case_id is None or e.case_id == case_id:
            checked += 1
    return ChainReport(ok=True, checked=checked, first_bad_event_id=None)
