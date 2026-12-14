"""The fact layer: the analysis-time view of one (field, period).

Each value is re-chosen from candidates of *admissible* documents only, and the gates are
re-scored on exactly those candidates, so a document that may not be used (a snapshot taken
after `as_of`) cannot confirm gate 5 either. Phase 2's `FieldValue` rows are not touched.

Status: OK (5 gates), REVIEW (4 gates, or an exception-grade value kept for a person to look
at, never used as OK; this includes a chosen value whose gate 5 failed), MISSING (nothing evidenced, nothing excluded) and
INADMISSIBLE (nothing evidenced from admissible documents, but an excluded document had a value).
NOT_APPLICABLE: the field does not exist under the case's offer structure (catalog `applies_when`);
it is neither missing nor an exception. CONFLICT: admissible candidates that pass gates 1-3 disagree beyond the field's materiality; it
has no value, only `alternatives` and a suggested candidate for a person to choose.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.analyse.admissibility import (
    AdmissibilityRules,
    document_admissible,
    is_stale,
)
from saakshya.analyse.materiality import DEFAULT_MATERIALITY, Materiality, values_agree
from saakshya.catalog import FieldCatalog, OfferStructure
from saakshya.domain import Unit
from saakshya.extract.llm_extract import _expected_periods, case_periods
from saakshya.models import Case, Document, FieldCandidate
from saakshya.verify.gates_345 import same_value
from saakshya.verify.score import Scored, choose, classify, score_candidates

FactStatus = Literal["OK", "REVIEW", "MISSING", "CONFLICT", "INADMISSIBLE", "NOT_APPLICABLE"]
# how a person has acted on the fact (see `saakshya.analyse.overrides`); "extracted" = untouched
ReviewState = Literal["extracted", "verified", "corrected", "rejected", "conflict_resolved"]
_STATUS = {"usable": "OK", "review": "REVIEW", "exception": "REVIEW"}


@dataclass(frozen=True)
class Alternative:
    value: str
    document_id: int
    page_no: int | None
    rank: int | None
    candidate_id: int


@dataclass(frozen=True)
class Fact:
    field_id: str
    period: str | None
    status: FactStatus
    value: str | None
    unit: Unit
    basis: str | None = None
    basis_source: Literal["column", "case_map"] | None = None
    candidate_id: int | None = None
    document_id: int | None = None
    page_no: int | None = None
    quote: str | None = None
    retrieved_at: datetime | None = None
    stale: bool = False
    gates_passed: int = 0
    alternatives: tuple[Alternative, ...] = ()
    suggested_candidate_id: int | None = None
    reasons: tuple[str, ...] = ()
    # [{gate, result, detail}] x5 of the chosen candidate; () when none was chosen
    gates: tuple[dict, ...] = ()
    override_id: int | None = None  # the FieldOverride applied to this fact, if any
    review_state: ReviewState = "extracted"


def not_applicable_text(f: Fact) -> str:
    """The text shown for a NOT_APPLICABLE fact in the Working and the IC note."""
    why = "; ".join(f.reasons).replace("not applicable to ", "offer structure is ")
    return f"Not applicable \u2013 {why}" if why else "Not applicable"


def resolve_facts(
    session: Session,
    case_id: int,
    run_id: str,
    catalog: FieldCatalog,
    *,
    admissibility: AdmissibilityRules,
    materiality: Materiality | None = None,
    offer_structure: OfferStructure | None = None,
) -> list[Fact]:
    materiality = materiality or DEFAULT_MATERIALITY
    case = session.get(Case, case_id)
    if case is None:
        raise ValueError(f"no case {case_id}")
    docs = {d.id: d for d in session.scalars(select(Document).where(Document.case_id == case_id))}
    verdicts = {i: document_admissible(d, case, admissibility) for i, d in docs.items()}
    admitted = {i for i, (ok, _) in verdicts.items() if ok}
    groups = score_candidates(session, case_id, run_id, catalog, document_ids=admitted)
    excluded: dict[tuple[str, str | None], list[FieldCandidate]] = {}
    for c in session.scalars(
        select(FieldCandidate).where(
            FieldCandidate.case_id == case_id,
            FieldCandidate.run_id == run_id,
            FieldCandidate.status == "found",
            FieldCandidate.document_id.not_in(admitted),
        )
    ):
        excluded.setdefault((c.field_id, c.period), []).append(c)

    periods = case_periods(session, case_id)
    out: list[Fact] = []
    for spec in catalog.for_profile(case.issue_profile):
        for period in _expected_periods(spec, periods):
            key = (spec.id, period)
            if (
                offer_structure is not None
                and spec.applies_when is not None
                and offer_structure not in spec.applies_when
            ):
                group = groups.get(key, [])
                best = choose(group)
                if best is None:
                    out.append(Fact(spec.id, period, "NOT_APPLICABLE", None, spec.unit,
                                    reasons=(f"not applicable to {offer_structure}",)))  # fmt: skip
                else:  # a real value for a field the config says does not exist: a person looks
                    f = _fact(spec, period, best, group, docs, case, admissibility)
                    why = f"value found for a field not applicable to {offer_structure}"
                    out.append(replace(f, status="REVIEW", reasons=(why, *f.reasons),
                                       suggested_candidate_id=f.candidate_id))  # fmt: skip
                continue
            group = groups.get(key, [])
            best = choose(group)
            if best is None:
                out.append(
                    _empty(spec.id, period, spec.unit, excluded.get(key, []), docs, verdicts)
                )
                continue
            conflict = _conflict(spec, period, group, materiality)
            out.append(
                conflict
                or _fact(spec, period, best, group, docs, case, admissibility)
            )
    return apply_basis_map(out)


def _empty(field_id, period, unit, excluded, docs, verdicts) -> Fact:
    if not excluded:
        return Fact(field_id, period, "MISSING", None, unit, reasons=("no evidenced candidate",))
    reasons = []
    for c in excluded:
        doc = docs[c.document_id]
        reasons.append(f"document {doc.id} ({doc.file_name}) inadmissible: {verdicts[doc.id][1]}")
    return Fact(field_id, period, "INADMISSIBLE", None, unit,
                reasons=tuple(dict.fromkeys(reasons)))  # fmt: skip


def _rank_key(s: Scored):
    big = 10**9
    c = s.candidate
    return (
        s.rank if s.rank is not None else big,
        c.page_no if c.page_no is not None else big,
        c.id if c.id is not None else big,
    )


def _conflict(spec, period, group: list[Scored], mat: Materiality) -> Fact | None:
    """CONFLICT if candidates passing gates 1-3 fall into two or more value groups. A
    Standalone-tagged candidate is not compared with Consolidated ones (different basis)."""
    src = [s for s in group if s.evidenced and _gate_ok(s, 3)]
    if any(s.candidate.basis != "standalone" for s in src):
        src = [s for s in src if s.candidate.basis != "standalone"]
    if not _any_pair_disagrees([s.candidate.value for s in src], spec.unit, spec.id, mat):
        return None
    ordered = sorted(src, key=_rank_key)
    alts = tuple(
        Alternative(s.candidate.value, s.candidate.document_id, s.candidate.page_no, s.rank,
                    s.candidate.id)
        for s in ordered
    )  # fmt: skip
    shown = "; ".join(f"{a.value} (doc {a.document_id} p.{a.page_no})" for a in alts)
    return Fact(
        spec.id, period, "CONFLICT", None, spec.unit,
        gates_passed=max(s.passed for s in src), alternatives=alts,
        suggested_candidate_id=ordered[0].candidate.id,
        reasons=(f"sources disagree beyond materiality: {shown}",),
    )  # fmt: skip


def _any_pair_disagrees(values: list[str], unit: Unit, field_id: str, mat: Materiality) -> bool:
    """Pairwise, so the answer never depends on candidate order (agreement is not transitive)."""
    return any(
        not values_agree(a, b, unit, field_id, mat)
        for i, a in enumerate(values)
        for b in values[i + 1 :]
    )


def _gate_ok(s: Scored, gate: int) -> bool:
    return any(r.gate == gate and r.result == "pass" for r in s.results)


def _fact(spec, period, best: Scored, group: list[Scored], docs, case, rules) -> Fact:
    c = best.candidate
    doc = docs[c.document_id]
    reasons: list[str] = []
    status: FactStatus = _STATUS[classify(best.results)]  # type: ignore[assignment]
    gate5 = next((r for r in best.results if r.gate == 5), None)
    if gate5 is not None and gate5.result == "fail":
        reasons.append(f"gate 5: {gate5.detail}")
    if status == "REVIEW":
        reasons.append(f"{best.passed} of 5 gates passed")
    tags = {s.candidate.basis for s in group if s.evidenced and s.candidate.basis}
    if c.basis:
        basis = c.basis
        if "standalone" in tags and c.basis != "standalone":
            reasons.append("mixed basis among candidates")
    else:
        basis = "standalone" if "standalone" in tags else None
    stale = False
    if spec.category in rules.changeable_categories:
        stale, why = is_stale(doc.retrieved_at, case.as_of, rules)
        if stale:
            reasons.append(f"stale: {why}")
    mixed = c.basis == "standalone" and any(
        s.evidenced and s.candidate.basis == "consolidated" for s in group
    )
    if mixed:
        status = "REVIEW"
        reasons.append("mixed basis: standalone chosen beside consolidated")
    alts = tuple(
        Alternative(s.candidate.value, s.candidate.document_id, s.candidate.page_no, s.rank,
                    s.candidate.id)
        for s in group
        if s.evidenced and (
            not same_value(s.candidate.value, c.value, spec.unit)
            or (mixed and s.candidate.basis == "consolidated")
        )
    )  # fmt: skip
    return Fact(
        spec.id, period, status, c.value, spec.unit,
        basis=basis, basis_source="column" if basis else None,
        candidate_id=c.id, document_id=c.document_id, page_no=c.page_no, quote=c.quote,
        retrieved_at=doc.retrieved_at, stale=stale, gates_passed=best.passed,
        alternatives=alts,
        suggested_candidate_id=c.id if status != "OK" else None,
        reasons=tuple(reasons),
        gates=tuple(r.as_dict() for r in best.results),
    )  # fmt: skip


def _column_bases(facts: list[Fact]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for f in facts:
        if f.basis_source == "column" and f.basis and f.period:
            out.setdefault(f.period, set()).add(f.basis)
    return out


def basis_map(facts: list[Fact]) -> dict[str, str]:
    """period -> basis, from facts whose basis was read from a column. A period whose column
    bases disagree is left out (it cannot be filled safely)."""
    return {p: next(iter(b)) for p, b in _column_bases(facts).items() if len(b) == 1}


def apply_basis_map(facts: list[Fact]) -> list[Fact]:
    """Give facts with no stated basis the period's basis (`basis_source="case_map"`). Where
    the period's known bases disagree, nothing is filled and each such fact says why."""
    known = basis_map(facts)
    clashes = {p: b for p, b in _column_bases(facts).items() if len(b) > 1}
    out = []
    for f in facts:
        if f.basis is None and f.value is not None and f.period:
            if f.period in known:
                f = replace(f, basis=known[f.period], basis_source="case_map")
            elif f.period in clashes:
                both = " and ".join(sorted(clashes[f.period]))
                f = replace(
                    f, reasons=(*f.reasons, f"basis not filled: {f.period} has {both} columns")
                )
        out.append(f)
    return out
