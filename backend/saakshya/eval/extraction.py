"""Score a run's field values against the gold set.

Definitions (per gold entry, compared with the run's `field_values` row for that field+period):
- gold `found`: correct iff status is usable/review and the value equals gold (exact Decimal for
  numbers, `same_text_value` for text, exact for dates). A usable/review value that differs is
  WRONG (the dangerous number). Exception rows are FLAGGED (not correct, not wrong). A missing
  status or an absent row is MISSED.
- gold `missing` / `not_applicable`: correct iff the status is missing (or no row). A usable or
  review value is WRONG; an exception is flagged.
`wrong` is also split into usable-wrong and review-wrong: a review value is not trusted without
a human, so only usable-wrong is a silent error.
"""

import json
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.domain import Unit
from saakshya.groundtruth import GroundTruth, GroundTruthEntry, same_text_value
from saakshya.models import AuditEvent, Case, FieldValue

_NUMERIC = {Unit.INR_crore, Unit.INR_per_share, Unit.shares, Unit.percent, Unit.ratio, Unit.count}


@dataclass
class WrongRow:
    field_id: str
    period: str | None
    status: str
    got: str | None
    expected: str | None


@dataclass
class ExtractionScore:
    run_id: str
    n: int = 0
    correct: int = 0
    wrong: int = 0
    wrong_usable: int = 0
    wrong_review: int = 0
    flagged: int = 0
    missed: int = 0
    # per trust tier: how many scored entries ended in that status, and how many were right
    usable_n: int = 0
    usable_correct: int = 0
    review_n: int = 0
    review_correct: int = 0
    by_category: dict[str, dict[str, int]] = field(default_factory=dict)
    wrong_rows: list[WrongRow] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return self.correct / self.n if self.n else 0.0


def _case_id(session: Session, slug: str) -> int:
    cid = session.scalar(select(Case.id).where(Case.slug == slug))
    if cid is None:
        raise ValueError(f"unknown case {slug!r}")
    return cid


def finished_runs(session: Session, case_slug: str) -> list[str]:
    """Run ids with an `extraction.run_finished` audit event, oldest first (ids sort by time)."""
    cid = _case_id(session, case_slug)
    ids = session.scalars(
        select(AuditEvent.entity_id).where(
            AuditEvent.case_id == cid, AuditEvent.action == "extraction.run_finished"
        )
    )
    return sorted(set(ids))


def latest_finished_run(session: Session, case_slug: str) -> str | None:
    runs = finished_runs(session, case_slug)
    return runs[-1] if runs else None


def run_seconds(session: Session, case_slug: str, run_id: str) -> float | None:
    """The `seconds` recorded in the run's run_finished audit event, if any."""
    cid = _case_id(session, case_slug)
    ev = session.scalars(
        select(AuditEvent).where(
            AuditEvent.case_id == cid,
            AuditEvent.action == "extraction.run_finished",
            AuditEvent.entity_id == run_id,
        )
    ).first()
    if ev is None or not ev.after_json:
        return None
    sec = json.loads(ev.after_json).get("seconds")
    return float(sec) if sec is not None else None


def _equal(entry: GroundTruthEntry, got: str | None, got_unit: Unit | None = None) -> bool:
    if got is None or entry.value is None:
        return False
    if got_unit is not None and got_unit != entry.unit:
        return False  # a number in another unit is never silently equal
    if entry.unit in _NUMERIC:
        try:
            return Decimal(got) == Decimal(entry.value)
        except InvalidOperation:
            return False
    if entry.unit is Unit.date:
        return got.strip() == entry.value
    return same_text_value(got, entry.value)


def score_extraction(
    session: Session,
    case_slug: str,
    run_id: str | None,
    gold: GroundTruth,
    *,
    include_unverified: bool,
) -> ExtractionScore:
    cid = _case_id(session, case_slug)
    if run_id is None:
        run_id = latest_finished_run(session, case_slug)
        if run_id is None:
            raise ValueError(f"no finished extraction run for {case_slug!r}")
    rows = {
        (v.field_id, v.period): v
        for v in session.scalars(
            select(FieldValue).where(FieldValue.case_id == cid, FieldValue.run_id == run_id)
        )
    }
    score = ExtractionScore(run_id=run_id)
    entries = gold.entries if include_unverified else gold.scorable()
    for e in entries:
        v = rows.get((e.field_id, e.period))
        status = v.status if v is not None else "missing"
        got = v.value if v is not None else None
        cat = score.by_category.setdefault(
            e.field_id.split(".")[0], {"n": 0, "correct": 0, "wrong": 0, "flagged": 0, "missed": 0}
        )
        score.n += 1
        cat["n"] += 1
        outcome: str
        if status == "exception":
            outcome = "flagged"
        elif e.expected_status == "found":
            if status == "missing":
                outcome = "missed"
            else:
                outcome = (
                    "correct" if _equal(e, got, v.unit if v is not None else None) else "wrong"
                )
        else:
            outcome = "correct" if status == "missing" else "wrong"
        if status in ("usable", "review"):
            setattr(score, f"{status}_n", getattr(score, f"{status}_n") + 1)
            if outcome == "correct":
                setattr(score, f"{status}_correct", getattr(score, f"{status}_correct") + 1)
        if outcome == "wrong":
            score.wrong += 1
            if status == "usable":
                score.wrong_usable += 1
            else:
                score.wrong_review += 1
            score.wrong_rows.append(WrongRow(e.field_id, e.period, status, got, e.value))
        else:
            setattr(score, outcome, getattr(score, outcome) + 1)
        cat[outcome] += 1
    return score
