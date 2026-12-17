"""Gap hunt: a second, wider look for mandatory fields the first pass left missing or in exception.

The first pass reads a field only from its routed pages (its target sections). A value printed
elsewhere (a capital-structure table quoted in another chapter, say) is then missed. For each
critical field (for the case's issue profile) still missing or in exception, the hunt searches
the WHOLE page index with the field's label, aliases and notes (top 5 pages of the document
types the field may come from) and asks the model about that field alone, on those pages, for
the missing periods only. Whatever comes back is an ordinary candidate (extractor suffixed
"+gap") and goes through the same five gates. Nothing is inferred: no page hit means no call
and a not_found candidate.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from saakshya.catalog import FieldCatalog, FieldSpec
from saakshya.extract.llm_extract import (
    _candidate,
    _case_document,
    _expected_periods,
    _group_key,
    case_periods,
    extract_with_llm,
)
from saakshya.index.page_index import PageIndex
from saakshya.llm import LLMProvider
from saakshya.models import Case, FieldCandidate

K = 5
SUFFIX = "+gap"


def _query(spec: FieldSpec) -> str:
    return " ".join([spec.label, *spec.aliases, spec.notes])


def hunt_gaps(
    session: Session,
    case_id: int,
    provider: LLMProvider,
    catalog: FieldCatalog,
    index: PageIndex,
    run_id: str,
    missing: list[tuple[str, str | None]],
    *,
    on_replay_miss: str = "raise",
    progress=None,
) -> list[FieldCandidate]:
    """Unsaved candidates for the critical fields among `missing` ((field_id, period) pairs that
    are missing or in exception after the first pass). Non-critical and unknown fields, and
    fields that do not apply to the case's issue profile, are skipped."""
    case = session.get(Case, case_id)
    if case is None:
        raise ValueError(f"no case {case_id}")
    applicable = {s.id: s for s in catalog.for_profile(case.issue_profile)}
    wanted: dict[str, list[str | None]] = {}
    for fid, period in missing:
        spec = applicable.get(fid)
        if spec is None or spec.mandatory != "critical":
            continue
        periods = wanted.setdefault(fid, [])
        if period not in periods:
            periods.append(period)
    all_periods = case_periods(session, case_id)
    extractor = f"llm:{provider.name}:{provider.model}{SUFFIX}"
    out: list[FieldCandidate] = []
    for done, (fid, periods) in enumerate(wanted.items(), start=1):
        if progress is not None:
            progress(done - 1, len(wanted))
        spec = applicable[fid]
        asked = [p for p in all_periods if p in periods] or all_periods
        hits = index.search(_query(spec), doc_types=set(spec.doc_types), k=K)
        if not hits:
            doc_id = _case_document(session, case_id, [spec])
            if doc_id is None:
                continue
            msg = "gap hunt: no page in the index matches the field"
            out.extend(
                _candidate(spec, p, extractor, case_id, run_id, doc_id, None, status="not_found",
                           error=msg)
                for p in _expected_periods(spec, asked)
            )  # fmt: skip
            continue
        got = extract_with_llm(
            session, case_id, provider, catalog, run_id=run_id, fields=[spec],
            pages_override={_group_key(spec): [h.ref for h in hits]}, periods=asked,
            index=index, on_replay_miss=on_replay_miss,
        )  # fmt: skip
        for c in got:
            c.extractor = (c.extractor or "") + SUFFIX
        out.extend(got)
    if progress is not None and wanted:
        progress(len(wanted), len(wanted))
    return out
