"""Gate-count confidence: run the five gates on every candidate, choose the best candidate per
(field, period), and write one `FieldValue` per catalog field and period.

Confidence is the number of gates passed (n/a counts as passed): 5 usable, 4 review, 3 or
fewer exception. A field with no candidate passing gates 1 AND 2 is `missing`; nothing is ever
inferred. Gates 4 and 5 only look at *eligible* candidates (gates 1-3 passed), so a wrong read
(say an LLM value from the wrong column) cannot vote against, or vouch for, another value.

Gate 2 on a scanned page is the dual reading of spec §0 A4: the value must be in the quote
(as on any page), engine A's text of the quote's region must hold it (the quote comes from
engine A, so a quote that "corrects" A's reading cannot pass), and engine B's text of the same
region must hold it too, with gate-2 exactness. `ocr_b_confidence is None` means engine B gave
no reading: that part is n/a, not a disagreement.

The region: the page's lines are scored by how many of the quote's words (alphabetic, three
letters or more; numbers are left out so they cannot steer the choice) they contain, and the
shortest run of consecutive lines with the best coverage is used (every tied run, if several).
If no line shares a word with the quote, the region is empty and the engine is taken to
disagree. With several tied runs, every run must hold the value. A quote with no such words
at all falls back to the whole pages: engine B must read the value exactly as many times as
engine A does.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from saakshya.catalog import FieldCatalog, FieldSpec
from saakshya.domain import Unit
from saakshya.extract.llm_extract import _expected_periods, case_periods
from saakshya.models import Case, Document, FieldCandidate, FieldValue, Page
from saakshya.verify.gates import (
    normalise_text,
    parse_numbers,
    quote_on_page,
    to_canonical,
    value_in_quote,
)
from saakshya.verify.gates_345 import GateResult, Validator, gate3, gate4, gate5, load_validators

_NUMERIC = {Unit.INR_crore, Unit.INR_per_share, Unit.shares, Unit.percent, Unit.ratio, Unit.count}
Status = str  # "usable" | "review" | "exception" | "missing"


@lru_cache(maxsize=1)
def _default_validators() -> tuple[Validator, ...]:
    from saakshya.settings import get_settings

    return tuple(load_validators(get_settings().config_dir / "validators.yaml"))


# --- gates 1-2 ---------------------------------------------------------------------------


def gate1(candidate: FieldCandidate, page: Page | None) -> GateResult:
    """The quote is on the cited page (`saakshya.verify.gates.quote_on_page`)."""
    if page is None:
        return GateResult(1, "fail", "cited page not found")
    if not candidate.quote or not candidate.quote.strip():
        return GateResult(1, "fail", "no quote")
    if quote_on_page(candidate.quote, page.text or "", ocr=page.is_scanned):
        return GateResult(1, "pass", f"quote on p.{page.page_no}")
    return GateResult(1, "fail", f"quote not on p.{page.page_no}")


_WORD = re.compile(r"[^\W\d_]{3,}")


def _regions(text: str, quote: str) -> list[str] | None:
    """The runs of lines of `text` that best cover the quote's words (see the module
    docstring): every tied shortest run. [] when no line shares a word with the quote; None
    when the quote has no words to locate it by (the caller then compares whole pages)."""
    qwords = set(_WORD.findall(normalise_text(quote)))
    if not qwords:
        return None
    lines = text.splitlines()
    sets = [set(_WORD.findall(normalise_text(ln))) & qwords for ln in lines]
    cover: list[tuple[int, int, int]] = []  # (coverage, -length, start)
    for i in range(len(lines)):
        seen: set[str] = set()
        for j in range(i, len(lines)):
            seen |= sets[j]
            cover.append((len(seen), i - j, i))
    best = max((c for c, _, _ in cover), default=0)
    if best == 0:
        return []
    shortest = max(neg for c, neg, _ in cover if c == best)
    runs = [(i, i - shortest) for c, neg, i in cover if c == best and neg == shortest]
    return ["\n".join(lines[i : j + 1]) for i, j in runs]


def _count(value: str, unit, scale: str, text: str) -> int:
    """How many times the value is read in `text` (numbers: exact canonical matches)."""
    if unit in _NUMERIC:
        target = Decimal(value)
        return sum(to_canonical(n, scale, unit) == target for n in parse_numbers(text))  # type: ignore[arg-type]
    return int(value_in_quote(value, unit, text, scale))  # type: ignore[arg-type]


def _engine_reads(candidate, spec, text: str, scale: str) -> bool | None:
    """True if every best-matching region of this engine's text holds the value (all tied
    runs must, else the region is ambiguous); None when the quote has no words (whole-page
    comparison is the caller's job)."""
    regs = _regions(text, candidate.quote)
    if regs is None:
        return None
    return bool(regs) and all(
        value_in_quote(candidate.value, spec.unit, r, scale)  # type: ignore[arg-type]
        for r in regs
    )


def gate2(candidate: FieldCandidate, page: Page | None, spec: FieldSpec) -> GateResult:
    """Every digit of the value is in the quote, exactly; on scanned pages both OCR engines
    must read it in the quote's region (or, if the quote has no words to locate it, both
    whole pages must hold the value equally often)."""
    if candidate.value is None or not candidate.quote:
        return GateResult(2, "fail", "no value or no quote")
    scale = candidate.scale or "none"
    try:
        if not value_in_quote(candidate.value, spec.unit, candidate.quote, scale):  # type: ignore[arg-type]
            return GateResult(2, "fail", f"{candidate.value} not in the quote at scale {scale}")
        if page is None or not page.is_scanned:
            return GateResult(2, "pass", "value in quote")
        a = _engine_reads(candidate, spec, page.text or "", scale)
        no_b = page.ocr_b_confidence is None
        if a is None:  # whole-page fallback
            n_a = _count(candidate.value, spec.unit, scale, page.text or "")
            if n_a == 0:
                return GateResult(2, "fail", "OCR engine A does not read the value on the page")
            if no_b:
                return GateResult(2, "pass", "value in quote; engine B gave no reading (n/a)")
            n_b = _count(candidate.value, spec.unit, scale, page.ocr_b_text or "")
            if n_b != n_a:
                return GateResult(2, "fail", f"OCR engines disagree: A reads the value {n_a} "
                                             f"time(s) on the page, B {n_b}")  # fmt: skip
            return GateResult(2, "pass", "value in quote; both OCR engines read it equally often")
        if not a:
            return GateResult(
                2, "fail", "OCR engine A does not read the value in the quote's region"
            )
        if no_b:
            return GateResult(2, "pass", "value in quote; engine B gave no reading (n/a)")
        if not _engine_reads(candidate, spec, page.ocr_b_text or "", scale):
            return GateResult(2, "fail", "OCR engines disagree: engine B does not read the value")
    except (InvalidOperation, ValueError) as exc:
        return GateResult(2, "fail", f"value not comparable: {exc}"[:200])
    return GateResult(2, "pass", "value in quote; both OCR engines read it")


# --- scoring -----------------------------------------------------------------------------


def _gates_123(candidate, page, spec) -> list[GateResult]:
    return [gate1(candidate, page), gate2(candidate, page, spec), gate3(candidate, page, spec)]


def evaluate(
    candidate: FieldCandidate,
    page: Page | None,
    spec: FieldSpec,
    peers: list[FieldCandidate],
    others: list[FieldCandidate],
    validators: list[Validator] | tuple[Validator, ...] | None = None,
) -> list[GateResult]:
    """All five gates, in order. `peers` (gate 4) and `others` (gate 5) must already be the
    eligible candidates, i.e. those passing gates 1-3; the candidate itself is skipped."""
    vals = list(validators if validators is not None else _default_validators())
    return [
        *_gates_123(candidate, page, spec),
        gate4(candidate, peers, vals),
        gate5(candidate, others),
    ]


def gates_passed(results: list[GateResult]) -> int:
    return sum(r.passed for r in results)


def classify(results: list[GateResult]) -> Status:
    n = gates_passed(results)
    return "usable" if n >= 5 else "review" if n == 4 else "exception"


@dataclass
class Scored:
    candidate: FieldCandidate
    results: list[GateResult]
    rank: int | None = None  # the document's source rank: lower is more authoritative

    @property
    def passed(self) -> int:
        return gates_passed(self.results)

    @property
    def evidenced(self) -> bool:
        """Gates 1 and 2 passed: the quote is on the page and holds the value."""
        by = {r.gate: r.result for r in self.results}
        return by.get(1) == "pass" and by.get(2) == "pass"


def choose(items: list[Scored]) -> Scored | None:
    """The best candidate among those passing gates 1 and 2: most gates passed, then a rule
    extractor over the LLM, then the more authoritative source (lower rank; unranked last),
    then the lower page number and candidate id (deterministic). None if none qualifies."""
    ok = [s for s in items if s.evidenced]
    if not ok:
        return None
    big = 10**9

    def key(s: Scored):
        c = s.candidate
        return (
            -s.passed,
            0 if (c.extractor or "").startswith("rule:") else 1,
            s.rank if s.rank is not None else big,
            c.page_no if c.page_no is not None else big,
            c.id if c.id is not None else big,
        )

    return min(ok, key=key)


# --- field values ------------------------------------------------------------------------


def score_candidates(
    session: Session,
    case_id: int,
    run_id: str,
    catalog: FieldCatalog,
    *,
    document_ids: set[int] | None = None,
    validators: list[Validator] | tuple[Validator, ...] | None = None,
) -> dict[tuple[str, str | None], list[Scored]]:
    """Run the five gates on the run's found candidates, grouped by (field, period). With
    `document_ids`, candidates from other documents are dropped before gates 4-5, so they
    can neither vote against nor vouch for a value."""
    case = session.get(Case, case_id)
    if case is None:
        raise ValueError(f"no case {case_id}")
    vals = list(validators if validators is not None else _default_validators())
    specs = {s.id: s for s in catalog.for_profile(case.issue_profile)}
    cands = [
        c for c in session.scalars(
            select(FieldCandidate).where(
                FieldCandidate.case_id == case_id,
                FieldCandidate.run_id == run_id,
                FieldCandidate.status == "found",
            ).order_by(FieldCandidate.id)
        )
        if c.field_id in specs and (document_ids is None or c.document_id in document_ids)
    ]  # fmt: skip
    pages = _pages(session, cands)
    ranks = {
        d.id: d.hierarchy_rank
        for d in session.scalars(select(Document).where(Document.case_id == case_id))
    }
    pre = {
        c.id: _gates_123(c, pages.get((c.document_id, c.page_no)), specs[c.field_id]) for c in cands
    }
    eligible = [c for c in cands if all(r.passed for r in pre[c.id])]
    groups: dict[tuple[str, str | None], list[Scored]] = {}
    for c in cands:
        results = [*pre[c.id], gate4(c, eligible, vals), gate5(c, eligible)]
        groups.setdefault((c.field_id, c.period), []).append(
            Scored(c, results, ranks.get(c.document_id))
        )
    return groups


def build_field_values(
    session: Session,
    case_id: int,
    run_id: str,
    catalog: FieldCatalog,
    *,
    validators: list[Validator] | tuple[Validator, ...] | None = None,
) -> list[FieldValue]:
    """One FieldValue per catalog field (for the case's issue profile) and expected period,
    from the run's found candidates. Replaces any field values this run already has (a run
    rebuilds them after the gap hunt). Flushes; the caller commits and writes the audit event."""
    case = session.get(Case, case_id)
    if case is None:
        raise ValueError(f"no case {case_id}")
    specs = {s.id: s for s in catalog.for_profile(case.issue_profile)}
    periods = case_periods(session, case_id)
    groups = score_candidates(session, case_id, run_id, catalog, validators=validators)
    session.execute(
        delete(FieldValue).where(FieldValue.case_id == case_id, FieldValue.run_id == run_id)
    )
    out: list[FieldValue] = []
    for spec in specs.values():
        for period in _expected_periods(spec, periods):
            group = groups.get((spec.id, period), [])
            best = choose(group)
            if best is None:
                out.append(
                    FieldValue(
                        case_id=case_id, field_id=spec.id, period=period, run_id=run_id,
                        status="missing", value=None, unit=spec.unit, candidate_id=None,
                        basis=None, gates_json="[]", gates_passed=0,
                    )
                )  # fmt: skip
                continue
            standalone = any(s.evidenced and s.candidate.basis == "standalone" for s in group)
            out.append(
                FieldValue(
                    case_id=case_id, field_id=spec.id, period=period, run_id=run_id,
                    status=classify(best.results), value=best.candidate.value, unit=spec.unit,
                    candidate_id=best.candidate.id,
                    basis="standalone" if standalone else best.candidate.basis,
                    gates_json=json.dumps([r.as_dict() for r in best.results], ensure_ascii=False),
                    gates_passed=best.passed,
                )
            )  # fmt: skip
    session.add_all(out)
    session.flush()
    return out


def _pages(session: Session, cands: list[FieldCandidate]) -> dict[tuple[int, int], Page]:
    wanted: dict[int, set[int]] = {}
    for c in cands:
        if c.page_no is not None:
            wanted.setdefault(c.document_id, set()).add(c.page_no)
    out: dict[tuple[int, int], Page] = {}
    for doc_id, nos in wanted.items():
        for p in session.scalars(
            select(Page).where(Page.document_id == doc_id, Page.page_no.in_(sorted(nos)))
        ):
            out[(doc_id, p.page_no)] = p
    return out
