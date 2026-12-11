"""Which documents an analysis may use, and when market data is too old.

A document is admissible if its type is admitted at the case's lifecycle stage and nothing
about it post-dates the case's `as_of` (retrieval time, document date). All comparisons are in
naive UTC, as stored. Market data (the `changeable_categories`) older than `stale_after_hours`
at `as_of` is flagged stale; it is still shown, never silently refreshed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from saakshya.domain import DocType, LifecycleStage, ParseStatus
from saakshya.models import Case, Document


@dataclass(frozen=True)
class AdmissibilityRules:
    stage_doc_types: dict[LifecycleStage, set[DocType]]
    changeable_categories: set[str]
    stale_after_hours: int


def load_admissibility(path: Path) -> AdmissibilityRules:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    missing = {s.value for s in LifecycleStage} - set(raw["stage_doc_types"])
    if missing:
        raise ValueError(f"admissibility config lacks lifecycle stages: {sorted(missing)}")
    return AdmissibilityRules(
        stage_doc_types={
            LifecycleStage(stage): {DocType(t) for t in types}
            for stage, types in raw["stage_doc_types"].items()
        },
        changeable_categories=set(raw["changeable_categories"]),
        stale_after_hours=int(raw["stale_after_hours"]),
    )


def document_admissible(
    doc: Document, case: Case, rules: AdmissibilityRules
) -> tuple[bool, str | None]:
    """(ok, reason): reason is None when admissible."""
    reasons: list[str] = []
    if doc.duplicate_of is not None:
        reasons.append(f"duplicate of document {doc.duplicate_of}")
    if doc.parse_status != ParseStatus.parsed:
        reasons.append("not parsed")
    if doc.retrieved_at is not None and doc.retrieved_at > case.as_of:
        reasons.append(
            f"retrieved after as_of ({doc.retrieved_at:%Y-%m-%d %H:%M} > "
            f"{case.as_of:%Y-%m-%d %H:%M} UTC)"
        )
    if doc.doc_date is not None and doc.doc_date > case.as_of.date():
        reasons.append(f"dated after as_of ({doc.doc_date} > {case.as_of:%Y-%m-%d})")
    stage = case.lifecycle_stage
    if doc.doc_type not in rules.stage_doc_types.get(stage, set()):
        reasons.append(f"{doc.doc_type.value} documents are not admitted at stage {stage.value}")
    return (False, "; ".join(reasons)) if reasons else (True, None)


def is_stale(
    retrieved_at: datetime | None, as_of: datetime, rules: AdmissibilityRules
) -> tuple[bool, str | None]:
    if retrieved_at is None:
        return True, "retrieval time unknown"
    age = as_of - retrieved_at
    if age > timedelta(hours=rules.stale_after_hours):
        hours = age.total_seconds() / 3600
        return True, f"retrieved {hours:.1f} h before as_of (limit {rules.stale_after_hours} h)"
    return False, None
