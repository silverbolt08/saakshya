"""Reviewer overrides applied to the facts of a new analysis (a pure step).

It runs between `resolve_facts` and `compute_metrics`. The latest override (by id) per
(field, period) wins:

- **verify:** status OK and the value is kept.
- **correct:** status OK, with the value and citation from the override.
- **reject:** status MISSING with no value.
- **resolve:** status OK, with the value and citation of the chosen candidate or the override.

Every applied override sets `override_id` and adds the reason `"<action> by <actor>: <reason>"`.

A verify or resolve only confirms what the reviewer saw. It applies while the fact is still
what was replaced: for verify the same value, and for resolve still a CONFLICT (holding the
chosen value among its alternatives, when a candidate was chosen). Otherwise the override is
stale and is not applied. An OK fact drops to REVIEW, and the fact gives a reason that names
the stale override. Fact rows are never edited: the result is a new list of new `Fact`s.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Literal

from saakshya.analyse.facts import Fact, basis_map
from saakshya.models import FieldCandidate, FieldOverride
from saakshya.verify.gates_345 import same_value

OverrideAction = Literal["verify", "correct", "reject", "resolve"]
OVERRIDE_ACTIONS: tuple[str, ...] = ("verify", "correct", "reject", "resolve")


def _latest(overrides: list[FieldOverride]) -> dict[tuple[str, str | None], FieldOverride]:
    out: dict[tuple[str, str | None], FieldOverride] = {}
    for o in sorted(overrides, key=lambda o: o.id):
        out[(o.field_id, o.period)] = o
    return out


def _same(a: str | None, b: str | None, unit) -> bool:
    if a is None or b is None:
        return a is b
    return same_value(a, b, unit)


def _stale_why(f: Fact, o: FieldOverride, chosen: FieldCandidate | None) -> str | None:
    """Why a verify/resolve no longer fits the fact, or None if it still applies."""
    if o.action == "verify" and not _same(f.value, o.replaced_value, f.unit):
        return f"value changed since (was {o.replaced_value}, now {f.value})"
    if o.action == "resolve":
        if f.status != "CONFLICT":
            return f"no longer a conflict (now {f.status} {f.value})"
        if chosen is not None and not any(
            _same(a.value, chosen.value, f.unit) for a in f.alternatives
        ):
            shown = ", ".join(a.value for a in f.alternatives)
            return f"chosen value {chosen.value} is not among the sources now ({shown})"
    return None


def apply_overrides(
    facts: list[Fact],
    overrides: list[FieldOverride],
    candidates: dict[int, FieldCandidate],
) -> list[Fact]:
    latest = _latest(overrides)
    if not latest:
        return list(facts)
    known_basis = basis_map(facts)
    out: list[Fact] = []
    for f in facts:
        o = latest.get((f.field_id, f.period))
        if o is None:
            out.append(f)
            continue
        chosen = candidates.get(o.chosen_candidate_id) if o.chosen_candidate_id else None
        why = _stale_why(f, o, chosen)
        if why is not None:
            note = f"override {o.id} ({o.action} by {o.actor}) not applied: {why}"
            status = "REVIEW" if f.status == "OK" else f.status
            out.append(replace(f, status=status, reasons=(*f.reasons, note)))
            continue
        tag = f"{o.action} by {o.actor}: {o.reason}"
        common = {"override_id": o.id, "reasons": (*f.reasons, tag)}
        if o.action == "verify":
            out.append(replace(f, status="OK", review_state="verified",
                               suggested_candidate_id=None, **common))  # fmt: skip
        elif o.action == "reject":
            out.append(replace(
                f, status="MISSING", value=None, candidate_id=None, document_id=None,
                page_no=None, quote=None, retrieved_at=None, basis=None, basis_source=None,
                gates=(), gates_passed=0, suggested_candidate_id=None, review_state="rejected",
                **common,
            ))  # fmt: skip
        else:  # correct, or resolve (from a chosen candidate or from the override's own citation)
            src = chosen if chosen is not None else o
            basis, source = f.basis, f.basis_source
            if chosen is not None and chosen.basis:
                basis, source = chosen.basis, "column"
            elif basis is None and f.period in known_basis:
                basis, source = known_basis[f.period], "case_map"
            moved = src.document_id != f.document_id  # the old retrieval time is not the new one's
            out.append(replace(
                f, status="OK", value=src.value,
                candidate_id=chosen.id if chosen is not None else None,
                document_id=src.document_id, page_no=src.page_no, quote=src.quote,
                retrieved_at=None if moved else f.retrieved_at, stale=False if moved else f.stale,
                basis=basis, basis_source=source, gates=(), gates_passed=0,
                suggested_candidate_id=None,
                review_state="corrected" if o.action == "correct" else "conflict_resolved",
                **common,
            ))  # fmt: skip
    return out
