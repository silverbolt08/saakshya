import json
import re
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise

import yaml
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from saakshya.audit import append_event
from saakshya.models import Document, Page, SectionSpan
from saakshya.settings import Settings
from saakshya.verify.gates import normalise_text

FOOTER_FRACTION = 0.92
TOC_SEARCH_PAGES = 20
MIN_TOC_MATCHES = 5
HEADER_LINES = 3
VERIFY_LINES = 5

_TOC_LINE = re.compile(
    r"^(?P<title>[A-Z][A-Z0-9 ,'&()\-/.:\u2013]+?)(?:\s*\.{2,}\s*|\s+)(?P<printed>\d{1,4})\s*$"
)
_GROUP_PREFIX = re.compile(r"^SECTION\s+[IVXLC\d]+\s*[-–—:]\s*", re.IGNORECASE)


@dataclass
class SectionMapResult:
    spans: list[SectionSpan]
    missing_keys: list[str]
    method: str
    offset: int | None


def _norm(text: str) -> str:
    return normalise_text(text).upper()  # folds U+FFFD and curly quotes to '; collapses whitespace


def _load_aliases(settings: Settings) -> tuple[list[str], dict[str, str]]:
    with open(settings.config_dir / "rhp_sections.yaml", encoding="utf-8") as f:
        entries = yaml.safe_load(f)
    keys = [e["key"] for e in entries]
    alias_to_key = {_norm(a): e["key"] for e in entries for a in e["aliases"]}
    return keys, alias_to_key


def detect_printed_page_numbers(pages: list[Page]) -> dict[int, int]:
    """page_no -> printed number: last purely numeric word in the bottom 8% of the page."""
    result: dict[int, int] = {}
    for page in pages:
        found: int | None = None
        for w in json.loads(page.words_json):
            if w["y0"] >= FOOTER_FRACTION * page.height_pt and w["text"].isascii() and w["text"].isdigit():
                found = int(w["text"])
        if found is not None:
            result[page.page_no] = found
    return result


def _line_title(line: str) -> str:
    """Normalised line with any 'SECTION V –' group prefix removed (for headings)."""
    return _GROUP_PREFIX.sub("", _norm(line))


def _toc_match(text: str, alias_to_key: dict[str, str]) -> tuple[str, str, int] | None:
    norm = _norm(text)
    if _GROUP_PREFIX.match(norm):
        return None  # group headers are never section keys
    m = _TOC_LINE.match(norm)
    if not m:
        return None
    title = m["title"].strip().rstrip(". ").strip()
    key = alias_to_key.get(title)
    return (key, title, int(m["printed"])) if key else None


def _toc_entries(page: Page, alias_to_key: dict[str, str]) -> list[tuple[str, str, int]]:
    lines = [ln for ln in page.text.splitlines() if ln.strip()]
    entries: list[tuple[str, str, int]] = []
    i = 0
    while i < len(lines):
        hit = _toc_match(lines[i], alias_to_key)
        step = 1
        if hit is None and i + 1 < len(lines):
            hit = _toc_match(f"{lines[i]} {lines[i + 1]}", alias_to_key)  # wrapped title
            step = 2
        if hit:
            entries.append(hit)
            i += step
        else:
            i += 1
    return entries


def _toc_starts(
    pages: list[Page], alias_to_key: dict[str, str]
) -> tuple[dict[str, tuple[str, int]], set[int]]:
    """section_key -> (title, printed page), and the page numbers of the TOC pages."""
    scored = [(p, _toc_entries(p, alias_to_key)) for p in pages[:TOC_SEARCH_PAGES]]
    best = max(range(len(scored)), key=lambda i: (len(scored[i][1]), -i), default=None)
    if best is None or not scored[best][1]:
        return {}, set()
    found: dict[str, tuple[str, int]] = {}
    toc_pages: set[int] = set()
    i = best
    while i < len(scored) and scored[i][1]:
        toc_pages.add(scored[i][0].page_no)
        for key, title, printed in scored[i][1]:
            found.setdefault(key, (title, printed))
        i += 1
    return found, toc_pages


def _heading_keys(page: Page, alias_to_key: dict[str, str], n_lines: int) -> dict[str, str]:
    """key -> title for aliases that equal one of the page's first n text lines."""
    lines = [ln for ln in page.text.splitlines() if ln.strip()][:n_lines]
    keys: dict[str, str] = {}
    candidates = list(lines) + [f"{a} {b}" for a, b in pairwise(lines)]  # wrapped
    for line in candidates:
        title = _line_title(line)
        key = alias_to_key.get(title)
        if key:
            keys.setdefault(key, title)
    return keys


def _header_scan(
    pages: list[Page], alias_to_key: dict[str, str], skip_pages: set[int]
) -> dict[str, tuple[str, int]]:
    """section_key -> (title, absolute page_no) where an alias heads the page."""
    found: dict[str, tuple[str, int]] = {}
    for page in pages:
        if page.page_no in skip_pages:
            continue
        if page.page_no <= TOC_SEARCH_PAGES and "CONTENTS" in page.text.upper():
            continue
        for key, title in _heading_keys(page, alias_to_key, HEADER_LINES).items():
            found.setdefault(key, (title, page.page_no))
    return found


def _verify_toc(
    toc: dict[str, tuple[str, int]],
    offset: int,
    by_no: dict[int, Page],
    alias_to_key: dict[str, str],
) -> dict[str, tuple[str, int]]:
    """Keep TOC entries whose heading is really on printed+offset (or +/-1) page."""
    verified: dict[str, tuple[str, int]] = {}
    for key, (title, printed) in toc.items():
        expected = printed + offset
        for cand in (expected, expected - 1, expected + 1):
            page = by_no.get(cand)
            if page and key in _heading_keys(page, alias_to_key, VERIFY_LINES):
                verified[key] = (title, cand)
                break
    return verified


def build_section_map(session: Session, settings: Settings, document: Document) -> SectionMapResult:
    pages = list(
        session.scalars(
            select(Page).where(Page.document_id == document.id).order_by(Page.page_no)
        )
    )
    page_count = document.page_count or len(pages)
    document_id, case_id = document.id, document.case_id
    session.commit()  # end the read transaction: no stale snapshot while computing (SQLite 517)
    all_keys, alias_to_key = _load_aliases(settings)

    printed = detect_printed_page_numbers(pages)
    by_no = {p.page_no: p for p in pages}
    for page_no, number in printed.items():
        by_no[page_no].printed_page_no = number
    offset = (
        Counter(pn - num for pn, num in printed.items()).most_common(1)[0][0] if printed else None
    )

    toc_raw, toc_pages = _toc_starts(pages, alias_to_key)
    toc_ok = (
        _verify_toc(toc_raw, offset, by_no, alias_to_key)
        if len(toc_raw) >= MIN_TOC_MATCHES and offset is not None
        else {}
    )
    method = "toc" if len(toc_ok) >= MIN_TOC_MATCHES else "header_scan"
    starts: dict[str, tuple[str, int, str]] = {}
    if method == "toc":
        starts = {k: (t, p, "toc") for k, (t, p) in toc_ok.items()}
    for key, (title, page_no) in _header_scan(pages, alias_to_key, toc_pages).items():
        starts.setdefault(key, (title, page_no, "header_scan"))

    ordered = sorted(starts.items(), key=lambda kv: kv[1][1])
    session.execute(delete(SectionSpan).where(SectionSpan.document_id == document_id))
    spans: list[SectionSpan] = []
    for i, (key, (title, start, span_method)) in enumerate(ordered):
        end = ordered[i + 1][1][1] - 1 if i + 1 < len(ordered) else page_count
        span = SectionSpan(
            document_id=document_id,
            section_key=key,
            title_as_found=title,
            start_page=start,
            end_page=max(start, end),
            method=span_method,
        )
        session.add(span)
        spans.append(span)
    missing = [k for k in all_keys if k not in starts]
    append_event(
        session,
        case_id=case_id,
        actor="system",
        action="section_map_built",
        entity_type="document",
        entity_id=str(document_id),
        after={"method": method, "offset": offset, "found": len(spans), "missing": missing},
    )
    session.commit()
    return SectionMapResult(spans=spans, missing_keys=missing, method=method, offset=offset)
