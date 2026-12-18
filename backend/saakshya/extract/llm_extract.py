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
import logging
import re
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.catalog import FieldCatalog, FieldSpec
from saakshya.domain import DocType, ParseStatus, Unit
from saakshya.extract.prompts import SYSTEM_PROMPT, build_prompt, field_line
from saakshya.extract.rating import NO_EVIDENCE, rating_evidence_ok
from saakshya.extract.rules import _fmt
from saakshya.extract.tables import unit_scale
from saakshya.index.page_index import PageIndex, PageRef, route_pages
from saakshya.llm import LLMError, LLMProvider, ReplayMiss, generate_for
from saakshya.models import Case, Document, FieldCandidate, Page
from saakshya.verify.gates import SCALE_FACTOR, normalise_text, parse_numbers, to_canonical

CHARS_PER_TOKEN = 2.5  # conservative: Indian number-heavy pages tokenise at 2.5-3 chars/token
log = logging.getLogger(__name__)
SCALES = ["none", "thousand", "lakh", "million", "crore"]
MAX_ITEMS_PER_CALL = 6  # (field, period) answers per call; keeps the answer inside the model's output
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
    eligible: list[tuple[str, date]] = []
    for month, day, q in _QUARTER_ENDS:
        end = date(fy - 1 if month >= 4 else fy, month, day)
        if (as_of.date() - end).days >= _RESULTS_LAG_DAYS:
            eligible.append((f"Q{q}FY{fy}", end))
    stub = eligible[-1][0] if eligible else None
    if len(eligible) > 1:
        stub = _stated_stub(session, case_id, eligible, default=stub)
    last = fy - 1
    years = [f"FY{last - i}" for i in range(3)]
    return ([stub] if stub else []) + years


_STUB_SECTIONS = ("restated_financial_information",)


def _date_patterns(d: date) -> re.Pattern[str]:
    """A quarter-end date as RHPs write it: "June 30, 2026", "30th June 2026", "30-06-2026"."""
    mon = _MONTHS[d.month - 1]
    name = rf"(?:{mon}|{mon[:3]}\.?|{mon[:4]}\.?)"
    day = rf"0?{d.day}(?:st|nd|rd|th)?"
    num = rf"0?{d.day}\s*[-./]\s*0?{d.month}\s*[-./]\s*{d.year}"
    return re.compile(
        rf"(?<!\d){name}\s+{day}\s*,?\s*{d.year}(?!\d)|(?<!\d){day}\s+(?:of\s+)?{name}\s*,?\s*{d.year}(?!\d)"
        rf"|(?<![\d./-]){num}(?![\d./-])"
    )


def _stated_stub(
    session: Session, case_id: int, eligible: list[tuple[str, date]], *, default: str | None
) -> str | None:
    """When more than one quarter qualifies by date, the stub is the latest one whose end date
    the RHP's restated financial statements actually print: an RHP may carry results up to six
    months old (Govindah, as_of 10-Dec-2026, reports June 30, not September 30). With no parsed
    RHP section to read, the date rule's answer stands."""
    from saakshya.models import SectionSpan

    doc = session.scalar(
        select(Document)
        .where(
            Document.case_id == case_id,
            Document.doc_type == DocType.rhp,
            Document.parse_status == ParseStatus.parsed,
            Document.duplicate_of.is_(None),
        )
        .order_by(Document.id)
        .limit(1)
    )
    if doc is None:
        return default
    nos: set[int] = set()
    for s in session.scalars(
        select(SectionSpan).where(
            SectionSpan.document_id == doc.id, SectionSpan.section_key.in_(_STUB_SECTIONS)
        )
    ):
        nos.update(range(s.start_page, s.end_page + 1))
    if not nos:
        return default
    pages = list(
        session.scalars(
            select(Page)
            .where(Page.document_id == doc.id, Page.page_no.in_(sorted(nos)))
            .order_by(Page.page_no)
        )
    )
    if not pages:
        return default
    first = normalise_text(pages[0].text or "")
    rest = " ".join(normalise_text(p.text or "") for p in pages[1:])
    for label, end in reversed(eligible):
        date_rx = _date_patterns(end).pattern
        # the section's first page (the auditor's report names the periods it covers), or a
        # period heading elsewhere ("as at 30-06-2026", "period ended June 30, 2026"); a date
        # in a notes paragraph ("subsequent to September 30, 2026 ...") does not move the stub
        if re.search(date_rx, first) or re.search(rf"{_STUB_LEAD}(?:{date_rx})", rest):
            return label
    return default


_STUB_LEAD = r"(?:\bended|\bas\s+(?:at|on|of))(?:\s+on)?\s*[:,]?\s*"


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
    unit = unit_scale(page.text or "")
    hint = f" | table unit: {unit}" if unit is not None else ""
    return f"[DOCUMENT {doc_id} PAGE {page.page_no}{hint}]\n{text}\n\n"


def _select_pages(
    session: Session,
    index: PageIndex,
    refs: list[PageRef],
    query: str,
    budget_chars: int,
) -> tuple[list[tuple[Document, Page]], int]:
    """(pages to send, number of routed pages). If all routed pages fit they all go, in document
    order; else the best BM25 matches for the group's labels and aliases among them, until full."""
    refs = sorted(set(refs), key=lambda r: (r.document_id, r.page_no))
    if not refs:
        return [], 0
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
    return [(docs[r.document_id], pages[r]) for r in chosen], len(refs)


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


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _str_or_none(v) -> bool:
    return v is None or isinstance(v, str)


def _shape_error(it: dict) -> str | None:
    """Why an item is malformed (wrong JSON types), or None. Checked before any lookup."""
    for key, ok in (
        ("status", isinstance(it.get("status"), str)),
        ("value_as_written", _str_or_none(it.get("value_as_written"))),
        ("scale", isinstance(it.get("scale"), str)),
        ("document_id", _is_int(it.get("document_id"))),
        ("page", it.get("page") is None or _is_int(it.get("page"))),
        ("verbatim_quote", _str_or_none(it.get("verbatim_quote"))),
        ("row_label", _str_or_none(it.get("row_label"))),
    ):
        if not ok:
            return f"malformed {key}: {it.get(key)!r}"[:200]
    return None


def _candidate(
    spec: FieldSpec,
    period: str | None,
    extractor: str,
    case_id: int,
    run_id: str,
    fallback_doc: int,
    item: dict | None,
    sent: frozenset[tuple[int, int]] = frozenset(),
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
    bad = _shape_error(item)
    if bad is not None:
        return FieldCandidate(**base, status="error", error=bad)
    if item["status"] == "not_found":
        return FieldCandidate(**base, status="not_found", error=error)
    if item["status"] != "found":
        return FieldCandidate(**base, status="error", error=f"unknown status {item['status']!r}"[:200])
    quote = " ".join(str(item.get("verbatim_quote") or "").split()) or None
    row_label = " ".join(str(item.get("row_label") or "").split()) or None
    doc_id, page_no = item["document_id"], item.get("page")
    common = {**base, "quote": quote, "row_label": row_label}
    if doc_id not in {d for d, _ in sent}:
        return FieldCandidate(
            **common, status="error",
            error=f"cited document {item.get('cited_as', doc_id)} not among documents sent",
        )
    if (doc_id, page_no) not in sent:
        return FieldCandidate(
            **{**common, "document_id": doc_id}, status="error",
            error="cited page not among pages sent",
        )  # fmt: skip
    common.update(document_id=doc_id, page_no=page_no)
    written = str(item.get("value_as_written") or "")
    scale = item["scale"]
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
    if spec.id == "rating.rating" and not rating_evidence_ok(value, quote or ""):
        return FieldCandidate(**common, status="not_found", error=NO_EVIDENCE)
    return FieldCandidate(**common, value=value, status="found")


def _ask(provider, docs, prompt, schema):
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
    index: PageIndex | None = None,
    on_replay_miss: str = "raise",
    progress=None,
) -> list[FieldCandidate]:
    """Unsaved candidates (found / not_found / error) for `fields` (default: every catalog field
    that applies to the case's issue profile), one model call per group of fields.

    Groups are the field's first target section (RHP fields) or its document type. The group's
    pages come from `pages_override[group]` if given, else `route_pages` (falling back to a BM25
    search over the field's document types), trimmed to the provider's input budget (4 chars per
    token). A group is split into several calls when it would ask for more than
    MAX_ITEMS_PER_CALL answers. Items the model omits become not_found candidates; unparseable
    values and invalid JSON (after one retry) become error candidates. Residency is enforced by
    `generate_for` for every document whose pages are sent.

    `index` reuses an already built page index. A `ReplayMiss` (no recorded response) is raised
    by default; with `on_replay_miss="error"` the group's (field, period) pairs become error
    candidates ("no recording") and the remaining groups still run. `progress(done, total)` is
    called after each model call (it may raise to stop the run)."""
    if on_replay_miss not in ("raise", "error"):
        raise ValueError(f"on_replay_miss must be raise or error, got {on_replay_miss!r}")
    case = session.get(Case, case_id)
    if case is None:
        raise ValueError(f"no case {case_id}")
    specs = fields if fields is not None else catalog.for_profile(case.issue_profile)
    periods = periods if periods is not None else case_periods(session, case_id)
    extractor = f"llm:{provider.name}:{provider.model}"
    index = index if index is not None else PageIndex.build(session, case_id)
    groups: dict[str, list[FieldSpec]] = {}
    for s in specs:
        groups.setdefault(_group_key(s), []).append(s)
    out: list[FieldCandidate] = []
    calls = [(key, chunk) for key, members in groups.items() for chunk in _chunks(members, periods)]
    for done, (key, chunk) in enumerate(calls, start=1):
        override = (pages_override or {}).get(key)
        try:
            got = _run_chunk(
                session, case_id, provider, index, key, chunk, periods, run_id, extractor,
                override,
            )
        except ReplayMiss:
            if on_replay_miss == "raise":
                raise
            log.warning("no recorded response for group %s: %d fields", key, len(chunk))
            got = _unrecorded(session, case_id, chunk, periods, run_id, extractor)
        out.extend(got)
        if progress is not None:
            progress(done, len(calls))
    return out


def _unrecorded(session, case_id, chunk, periods, run_id, extractor) -> list[FieldCandidate]:
    doc_id = _case_document(session, case_id, chunk)
    if doc_id is None:
        return []
    return [
        _candidate(s, p, extractor, case_id, run_id, doc_id, None, error="no recording")
        for s in chunk
        for p in _expected_periods(s, periods)
    ]


def _case_document(session: Session, case_id: int, chunk: list[FieldSpec]) -> int | None:
    """A document to attach rows to when no page could be routed: the first parsed document of a
    type the chunk reads, else the case's first parsed, non-duplicate document."""
    docs = list(session.scalars(
        select(Document)
        .where(Document.case_id == case_id, Document.parse_status == ParseStatus.parsed,
               Document.duplicate_of.is_(None))
        .order_by(Document.id)
    ))  # fmt: skip
    wanted = {t for s in chunk for t in s.doc_types}
    for d in docs:
        if d.doc_type in wanted:
            return d.id
    return docs[0].id if docs else None


def _case_numbers(session: Session, case_id: int) -> dict[int, int]:
    """Document id -> its number within the case (1, 2, ... in id order). Prompts use these
    numbers so a recording does not depend on what other cases were seeded first."""
    ids = session.scalars(select(Document.id).where(Document.case_id == case_id).order_by(Document.id))  # fmt: skip
    return {doc_id: n for n, doc_id in enumerate(ids, 1)}


def _real_document_ids(items: list, numbers: dict[int, int]) -> list:
    """The model's answers with each cited document number turned back into a document id
    (a number not in the case becomes -1, which is never among the documents sent); the
    number as written is kept as `cited_as` for the error message."""
    back = {n: doc_id for doc_id, n in numbers.items()}
    out = []
    for it in items:
        if isinstance(it, dict) and _is_int(it.get("document_id")):
            it = {**it, "document_id": back.get(it["document_id"], -1), "cited_as": it["document_id"]}  # fmt: skip
        out.append(it)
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
    budget = int(provider.capabilities.max_input_tokens * CHARS_PER_TOKEN) - fixed
    chosen, n_routed = _select_pages(session, index, refs, query, budget)
    if not chosen:
        doc_id = _case_document(session, case_id, chunk)
        if doc_id is None:
            log.warning("no document in case %s for group %s: %d fields skipped", case_id, key, len(chunk))  # fmt: skip
            return []
        msg = f"no pages to read: none routed for group {key!r}"
        return [_candidate(s, p, extractor, case_id, run_id, doc_id, None, error=msg)
                for (_, p), s in expected.items()]  # fmt: skip
    numbers = _case_numbers(session, case_id)
    if sum(len(_page_block(numbers[d.id], p)) for d, p in chosen) > budget:  # one over-long page
        d, p = chosen[0]
        chosen = [(d, p)]
        n = numbers[d.id]
        pages_text = _page_block(n, p, budget - len(_page_block(n, p, 0)))
    else:
        pages_text = "".join(_page_block(numbers[d.id], p) for d, p in chosen)
    docs = list({d.id: d for d, _ in chosen}.values())
    first_doc = docs[0].id
    sent = frozenset((d.id, p.page_no) for d, p in chosen)
    note = (
        f"{len(chosen)} of {n_routed} routed pages sent; value may be on an unsent page"
        if len(chosen) < n_routed
        else None
    )
    items, err = _ask(provider, docs, build_prompt(lines, pages_text), schema)
    if items is not None:
        items = _real_document_ids(items, numbers)
    if items is None:
        return [
            _candidate(s, p, extractor, case_id, run_id, first_doc, None, error=err)
            for (_, p), s in expected.items()
        ]
    results: list[FieldCandidate] = []
    seen: set[tuple[str, str | None]] = set()

    def add(spec, period, it=None, **kw):
        results.append(_candidate(spec, period, extractor, case_id, run_id, first_doc, it, sent, **kw))  # fmt: skip

    for it in items:
        fid = it.get("field_id")
        spec = next((s for s in chunk if isinstance(fid, str) and s.id == fid), None)
        if spec is None:
            continue  # unusable: not a requested field id
        per = it.get("period")
        if per == "none":
            per = None
        if per is not None and not isinstance(per, str):
            per = ("bad", repr(per)[:60])
        if isinstance(per, tuple) or (spec.id, per) not in expected:
            bad = per[1] if isinstance(per, tuple) else per
            err_text = f"period {bad!r} was not requested for {spec.id}"
            if (spec.id, None) in expected and (spec.id, None) not in seen:
                seen.add((spec.id, None))  # a point-in-time field answered with a bad period
            add(spec, None, None, error=err_text)
            continue
        if (spec.id, per) in seen:
            continue
        seen.add((spec.id, per))
        add(spec, per, it, error=note if isinstance(it.get("status"), str) and it["status"] == "not_found" else None)  # fmt: skip
    for (fid, period), spec in expected.items():
        if (fid, period) not in seen:
            text = "no answer returned by the model" + (f"; {note}" if note else "")
            add(spec, period, None, status="not_found", error=text)
    return results
