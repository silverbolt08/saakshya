"""LLM extractor: reads routed prospectus pages and returns candidates; never decides.

For each group of catalog fields the model gets the routed pages (each prefixed
`[DOCUMENT <id> PAGE <n>]`) and a JSON schema, and answers per (field, period) with the value as
written, its scale, the page and a verbatim quote, or "not_found". Every answer becomes an
unsaved `FieldCandidate`; the gates (a later task) decide whether to trust it. Nothing here
computes, guesses or fills a value: the only arithmetic is the exact scale conversion that
the rule extractors also use.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.catalog import FieldCatalog, FieldSpec
from saakshya.domain import DocType, Unit
from saakshya.extract.prompts import SYSTEM_PROMPT, build_prompt, field_line
from saakshya.extract.rules import _fmt
from saakshya.index.page_index import PageIndex, PageRef, route_pages
from saakshya.llm import LLMError, LLMProvider, ReplayMiss, generate_for
from saakshya.models import Case, Document, FieldCandidate, Page
from saakshya.verify.gates import SCALE_FACTOR, normalise_text, parse_numbers, to_canonical

SCALES = ["none", "thousand", "lakh", "million", "crore"]
MAX_ITEMS_PER_CALL = 12  # (field, period) answers per call; keeps the answer inside the model's output
_NO_SCALE_UNITS = {Unit.INR_per_share, Unit.percent, Unit.ratio, Unit.count}
_NUMERIC_UNITS = {Unit.INR_crore, Unit.INR_per_share, Unit.shares, Unit.percent, Unit.ratio, Unit.count}
_QUARTER_ENDS = [(6, 30, 1), (9, 30, 2), (12, 31, 3)]  # (month, day, quarter of the current FY)
_RESULTS_LAG_DAYS = 45

_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december"]  # fmt: skip
_MDY = re.compile(r"^(?:[a-z]+,?\s+)?([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})$")
_DMY = re.compile(r"^(?:[a-z]+,?\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+)\.?,?\s+(\d{4})$")


def case_periods(session: Session, case_id: int) -> list[str]:
    """Periods requested for annual fields, newest first: the stub quarter, then the three
    fiscal years before the one that contains the case's as_of date (Indian FY ends 31 March).

    The stub is the latest quarter of the current fiscal year that ended at least 45 days
    before as_of (a prospectus cannot carry results newer than that); none if no quarter
    qualifies. Tonbo, as_of 2026-10-14: Q1FY2027, FY2026, FY2025, FY2024."""
    case = session.get(Case, case_id)
    if case is None:
        raise ValueError(f"no case {case_id}")
    as_of = case.as_of
    fy = as_of.year + 1 if as_of.month >= 4 else as_of.year
    stub = None
    for month, day, q in _QUARTER_ENDS:
        end = date(fy - 1 if month >= 4 else fy, month, day)
        if (as_of.date() - end).days >= _RESULTS_LAG_DAYS:
            stub = f"Q{q}FY{fy}"
    last = fy - 1
    years = [f"FY{last - i}" for i in range(3)]
    return ([stub] if stub else []) + years


def _expected_periods(spec: FieldSpec, periods: list[str]) -> list[str | None]:
    if spec.periods == "point_in_time":
        return [None]
    if spec.periods == "annual_3":
        return [p for p in periods if not p.startswith("Q")]
    return list(periods)


def _group_key(spec: FieldSpec) -> str:
    if DocType.rhp in spec.doc_types and spec.target_sections:
        return spec.target_sections[0]
    return spec.doc_types[0].value


def _chunks(specs: list[FieldSpec], periods: list[str]) -> Iterable[list[FieldSpec]]:
    chunk: list[FieldSpec] = []
    n = 0
    for s in specs:
        k = len(_expected_periods(s, periods))
        if chunk and n + k > MAX_ITEMS_PER_CALL:
            yield chunk
            chunk, n = [], 0
        chunk.append(s)
        n += k
    if chunk:
        yield chunk


def _schema(specs: list[FieldSpec], periods: list[str]) -> dict:
    period_enum = ["none"]
    for s in specs:
        for p in _expected_periods(s, periods):
            if p is not None and p not in period_enum:
                period_enum.append(p)
    item = {
        "type": "object",
        "properties": {
            "field_id": {"type": "string", "enum": [s.id for s in specs]},
            "period": {"type": "string", "enum": period_enum},
            "status": {"type": "string", "enum": ["found", "not_found"]},
            "value_as_written": {"type": "string"},
            "scale": {"type": "string", "enum": SCALES},
            "document_id": {"type": "integer"},
            "page": {"type": "integer"},
            "verbatim_quote": {"type": "string"},
            "row_label": {"type": "string"},
        },
        "required": ["field_id", "period", "status", "value_as_written", "scale",
                     "document_id", "page", "verbatim_quote", "row_label"],
    }  # fmt: skip
    return {
        "type": "object",
        "properties": {"items": {"type": "array", "items": item}},
        "required": ["items"],
    }


def _page_block(doc_id: int, page: Page, limit: int | None = None) -> str:
    text = (page.text or "").strip()
    if limit is not None:
        text = text[: max(limit, 0)]
    return f"[DOCUMENT {doc_id} PAGE {page.page_no}]\n{text}\n\n"


def _select_pages(
    session: Session,
    index: PageIndex,
    refs: list[PageRef],
    query: str,
    budget_chars: int,
) -> list[tuple[Document, Page]]:
    """The routed pages that fit the budget. If all fit they all go, in document order; else
    the best BM25 matches for the group's labels and aliases among them, until full."""
    refs = sorted(set(refs), key=lambda r: (r.document_id, r.page_no))
    if not refs:
        return []
    docs = {d.id: d for d in session.scalars(select(Document).where(Document.id.in_({r.document_id for r in refs})))}  # fmt: skip
    pages: dict[PageRef, Page] = {}
    for did in docs:
        nos = [r.page_no for r in refs if r.document_id == did]
        for p in session.scalars(select(Page).where(Page.document_id == did, Page.page_no.in_(nos))):  # fmt: skip
            pages[PageRef(did, p.page_no)] = p
    refs = [r for r in refs if r in pages]
    cost = {r: len(_page_block(r.document_id, pages[r])) for r in refs}
    if sum(cost.values()) <= budget_chars:
        chosen = refs
    else:
        ranked = [h.ref for h in index.search(query, pages=set(refs), k=len(refs))]
        chosen, used = [], 0
        for r in ranked:
            if used + cost[r] <= budget_chars:
                chosen.append(r)
                used += cost[r]
        if not chosen and ranked:  # one page alone is too big: cut it rather than send nothing
            chosen = [ranked[0]]
    chosen.sort(key=lambda r: (r.document_id, r.page_no))
    out = []
    for r in chosen:
        out.append((docs[r.document_id], pages[r]))
    return out


def _normalise_date(written: str) -> str:
    """ISO date when the text is a recognisable calendar date, else the text as written."""
    s = normalise_text(written)
    for rx, order in ((_MDY, "mdy"), (_DMY, "dmy")):
        m = rx.match(s)
        if not m:
            continue
        mon, day, year = (m[1], m[2], m[3]) if order == "mdy" else (m[2], m[1], m[3])
        names = [n for n in _MONTHS if n.startswith(mon[:3]) and (n == mon or len(mon) >= 3)]
        if len(names) == 1 and (n := names[0]) and n.startswith(mon):
            try:
                return date(int(year), _MONTHS.index(n) + 1, int(day)).isoformat()
            except ValueError:
                pass
    return " ".join(written.split())


def _candidate(
    spec: FieldSpec,
    period: str | None,
    extractor: str,
    case_id: int,
    run_id: str,
    fallback_doc: int,
    item: dict | None,
    sent_docs: frozenset[int] = frozenset(),
    *,
    error: str | None = None,
    status: str | None = None,
) -> FieldCandidate:
    base: dict = {
        "case_id": case_id, "field_id": spec.id, "period": period, "unit": spec.unit,
        "extractor": extractor, "run_id": run_id, "document_id": fallback_doc,
    }  # fmt: skip
    if item is None:  # nothing usable came back for this (field, period)
        return FieldCandidate(**base, status=status or "error", error=error)
    doc_id = item.get("document_id")
    if doc_id in sent_docs and not isinstance(doc_id, bool):
        base["document_id"] = doc_id  # only a document the model was actually shown
    page = item.get("page")
    page_no = page if isinstance(page, int) and not isinstance(page, bool) else None
    quote = " ".join(str(item.get("verbatim_quote") or "").split()) or None
    row_label = " ".join(str(item.get("row_label") or "").split()) or None
    if item.get("status") == "not_found":
        return FieldCandidate(**base, status="not_found", error=error)
    written = str(item.get("value_as_written") or "")
    scale = item.get("scale")
    common = dict(**base, page_no=page_no, quote=quote, row_label=row_label)
    if spec.unit in _NUMERIC_UNITS:
        if scale not in SCALE_FACTOR:
            return FieldCandidate(**common, status="error", error=f"unknown scale {scale!r}")
        if spec.unit in _NO_SCALE_UNITS:
            scale = "none"
        nums = parse_numbers(written)
        if len(nums) != 1:
            return FieldCandidate(
                **common,
                scale=scale,
                status="error",
                error=f"value_as_written {written!r} does not hold exactly one number",
            )
        value = _fmt(to_canonical(Decimal(nums[0]), scale, spec.unit))
        return FieldCandidate(**common, scale=scale, value=value, status="found")
    if spec.unit is Unit.date:
        value = _normalise_date(written)
    else:
        value = " ".join(written.split())
    if not value:
        return FieldCandidate(**common, status="error", error="empty value_as_written")
    return FieldCandidate(**common, value=value, status="found")


def _ask(provider, docs, prompt, schema, wanted: set[tuple[str, str]]):
    """One call, retried once on bad JSON or a wrong shape. Returns (items, error)."""
    err = ""
    for _ in range(2):
        try:
            out = generate_for(provider, docs, SYSTEM_PROMPT, prompt, schema)
        except ReplayMiss:
            raise
        except LLMError as exc:
            err = str(exc) or "LLM error"
            continue
        items = out.get("items") if isinstance(out, dict) else None
        if isinstance(items, list) and all(isinstance(i, dict) for i in items):
            return items, ""
        err = "model returned JSON without an items list"
    return None, err


def extract_with_llm(
    session: Session,
    case_id: int,
    provider: LLMProvider,
    catalog: FieldCatalog,
    *,
    run_id: str,
    fields: list[FieldSpec] | None = None,
    pages_override: dict[str, list[PageRef]] | None = None,
    periods: list[str] | None = None,
) -> list[FieldCandidate]:
    """Unsaved candidates (found / not_found / error) for `fields` (default: every catalog field
    that applies to the case's issue profile), one model call per group of fields.

    Groups are the field's first target section (RHP fields) or its document type. The group's
    pages come from `pages_override[group]` if given, else `route_pages` (falling back to a BM25
    search over the field's document types), trimmed to the provider's input budget (4 chars per
    token). A group is split into several calls when it would ask for more than
    MAX_ITEMS_PER_CALL answers. Items the model omits become not_found candidates; unparseable
    values and invalid JSON (after one retry) become error candidates. Residency is enforced by
    `generate_for` for every document whose pages are sent."""
    case = session.get(Case, case_id)
    if case is None:
        raise ValueError(f"no case {case_id}")
    specs = fields if fields is not None else catalog.for_profile(case.issue_profile)
    periods = periods if periods is not None else case_periods(session, case_id)
    extractor = f"llm:{provider.name}:{provider.model}"
    index = PageIndex.build(session, case_id)
    groups: dict[str, list[FieldSpec]] = {}
    for s in specs:
        groups.setdefault(_group_key(s), []).append(s)
    out: list[FieldCandidate] = []
    for key, members in groups.items():
        for chunk in _chunks(members, periods):
            override = (pages_override or {}).get(key)
            out.extend(
                _run_chunk(
                    session, case_id, provider, index, key, chunk, periods, run_id, extractor,
                    override,
                )
            )
    return out


def _run_chunk(session, case_id, provider, index, key, chunk, periods, run_id, extractor, override):
    expected = {(s.id, p): s for s in chunk for p in _expected_periods(s, periods)}
    schema = _schema(chunk, periods)
    lines = [field_line(s, _expected_periods(s, periods)) for s in chunk]
    query = " ".join([s.label for s in chunk] + [a for s in chunk for a in s.aliases])
    if override is not None:
        refs = list(override)
    else:
        refs = []
        for s in chunk:
            refs.extend(route_pages(session, case_id, s).pages)
        if not refs:
            types = {t for s in chunk for t in s.doc_types}
            refs = [h.ref for h in index.search(query, doc_types=types, k=8)]
    fixed = len(SYSTEM_PROMPT) + len(json.dumps(schema)) + len(build_prompt(lines, ""))
    budget = provider.capabilities.max_input_tokens * 4 - fixed
    chosen = _select_pages(session, index, refs, query, budget)
    if not chosen:
        return []  # no document to cite: nothing can be stored for these fields
    if sum(len(_page_block(d.id, p)) for d, p in chosen) > budget:  # a single over-long page
        d, p = chosen[0]
        chosen = [(d, p)]
        pages_text = _page_block(d.id, p, budget - len(f"[DOCUMENT {d.id} PAGE {p.page_no}]\n\n\n"))
    else:
        pages_text = "".join(_page_block(d.id, p) for d, p in chosen)
    docs = list({d.id: d for d, _ in chosen}.values())
    first_doc = docs[0].id
    sent = frozenset(d.id for d in docs)
    items, err = _ask(provider, docs, build_prompt(lines, pages_text), schema, set(expected))
    results: list[FieldCandidate] = []
    if items is None:
        return [
            _candidate(s, p, extractor, case_id, run_id, first_doc, None, error=err)
            for (_, p), s in expected.items()
        ]
    seen: set[tuple[str, str | None]] = set()
    for it in items:
        fid = it.get("field_id")
        per = it.get("period")
        spec = next((s for s in chunk if s.id == fid), None)
        if spec is None:
            continue
        period = None if per in (None, "none", "") else per
        if (fid, period) not in expected:
            if (fid, period) not in seen:
                seen.add((fid, period))
                results.append(_candidate(spec, period, extractor, case_id, run_id, first_doc,
                                          None, error=f"period {per!r} was not requested for {fid}"))  # fmt: skip
            continue
        if (fid, period) in seen:
            continue
        seen.add((fid, period))
        results.append(
            _candidate(spec, period, extractor, case_id, run_id, first_doc, it, sent)
        )
    for (fid, period), spec in expected.items():
        if (fid, period) not in seen:
            results.append(_candidate(spec, period, extractor, case_id, run_id, first_doc, None,
                                      status="not_found", error="no answer returned by the model"))  # fmt: skip
    return results
