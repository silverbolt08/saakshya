import json
import re
from collections import Counter
from dataclasses import dataclass

import yaml
from sqlalchemy import delete
from sqlalchemy.orm import Session

from pramaan.audit import append_event
from pramaan.models import Document, Page, SectionSpan
from pramaan.settings import Settings

FOOTER_FRACTION = 0.92
TOC_SEARCH_PAGES = 20
MIN_TOC_MATCHES = 5
HEADER_LINES = 3

_TOC_LINE = re.compile(
    r"^(?P<title>[A-Z][A-Z0-9 ,'&()\-/]+?)(?:\s*\.{2,}\s*|\s+)(?P<printed>\d{1,4})\s*$"
)
_GROUP_PREFIX = re.compile(r"^SECTION\s+[IVXLC\d]+\s*[-–—:]\s*", re.IGNORECASE)


@dataclass
class SectionMapResult:
    spans: list[SectionSpan]
    missing_keys: list[str]
    method: str
    offset: int | None


def _norm(text: str) -> str:
    text = text.replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", text).strip().upper()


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
    return _GROUP_PREFIX.sub("", _norm(line))


def _toc_starts(pages: list[Page], alias_to_key: dict[str, str]) -> dict[str, tuple[str, int]]:
    """section_key -> (title_as_found, printed page) from the first CONTENTS page."""
    toc = next((p for p in pages[:TOC_SEARCH_PAGES] if "CONTENTS" in p.text.upper()), None)
    if toc is None:
        return {}
    found: dict[str, tuple[str, int]] = {}
    for line in toc.text.splitlines():
        m = _TOC_LINE.match(_line_title(line))
        if not m:
            continue
        title = _norm(m["title"]).rstrip(". ")
        key = alias_to_key.get(title)
        if key and key not in found:
            found[key] = (title, int(m["printed"]))
    return found


def _header_scan(pages: list[Page], alias_to_key: dict[str, str]) -> dict[str, tuple[str, int]]:
    """section_key -> (title, absolute page_no) where an alias is in the first lines."""
    found: dict[str, tuple[str, int]] = {}
    for page in pages:
        if page.page_no <= TOC_SEARCH_PAGES and "CONTENTS" in page.text.upper():
            continue
        lines = [ln for ln in page.text.splitlines() if ln.strip()][:HEADER_LINES]
        for line in lines:
            title = _line_title(line)
            key = alias_to_key.get(title)
            if key and key not in found:
                found[key] = (title, page.page_no)
                break
    return found


def build_section_map(session: Session, settings: Settings, document: Document) -> SectionMapResult:
    pages = sorted(document.pages, key=lambda p: p.page_no)
    page_count = document.page_count or len(pages)
    all_keys, alias_to_key = _load_aliases(settings)

    printed = detect_printed_page_numbers(pages)
    by_no = {p.page_no: p for p in pages}
    for page_no, number in printed.items():
        by_no[page_no].printed_page_no = number
    offset = (
        Counter(pn - num for pn, num in printed.items()).most_common(1)[0][0] if printed else None
    )

    starts: dict[str, tuple[str, int]] = {}
    method = "header_scan"
    toc = _toc_starts(pages, alias_to_key)
    if len(toc) >= MIN_TOC_MATCHES and offset is not None:
        starts = {k: (t, p + offset) for k, (t, p) in toc.items()}
        method = "toc"
    if method == "toc":
        starts = {k: v for k, v in starts.items() if 1 <= v[1] <= page_count}
        if len(starts) < MIN_TOC_MATCHES:
            method = "header_scan"
    if method == "header_scan":
        starts = _header_scan(pages, alias_to_key)

    ordered = sorted(starts.items(), key=lambda kv: kv[1][1])
    session.execute(delete(SectionSpan).where(SectionSpan.document_id == document.id))
    spans: list[SectionSpan] = []
    for i, (key, (title, start)) in enumerate(ordered):
        end = ordered[i + 1][1][1] - 1 if i + 1 < len(ordered) else page_count
        span = SectionSpan(
            document_id=document.id,
            section_key=key,
            title_as_found=title,
            start_page=start,
            end_page=max(start, end),
            method=method,
        )
        session.add(span)
        spans.append(span)
    missing = [k for k in all_keys if k not in starts]
    append_event(
        session,
        case_id=document.case_id,
        actor="system",
        action="section_map_built",
        entity_type="document",
        entity_id=str(document.id),
        after={"method": method, "offset": offset, "found": len(spans), "missing": missing},
    )
    session.commit()
    return SectionMapResult(spans=spans, missing_keys=missing, method=method, offset=offset)
