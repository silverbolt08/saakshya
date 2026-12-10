"""Quote re-anchoring: keep a correct LLM read whose quote is not verbatim on the page.

A model often quotes a table row in its own order ("Revenue from Operations 3,626.48 360.08")
and gate 1 rightly rejects that quote. When the cited page has exactly one line that names the
field (catalog label or alias, or the model's row label) and holds the value exactly as gate 2
reads it, a NEW candidate is appended with that page line, verbatim, as its quote. The old
candidate is never changed. Zero or several such lines: nothing is added. The model's row label
is kept only if it is on the anchored line itself. The new candidate then goes through all
five gates like any other, so a value under the wrong period column still fails gate 3.

Lines are the page's visual lines (words grouped by vertical position, as gate 3 sees rows),
or the text lines when the page has no word geometry. A line that is not itself a valid gate-1
quote is not used.
"""

from __future__ import annotations

import json
import re
from decimal import InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.catalog import FieldCatalog
from saakshya.extract.rules import label_regex
from saakshya.extract.tables import group_lines
from saakshya.models import FieldCandidate, Page
from saakshya.parse.types import WordBox
from saakshya.verify.gates import normalise_text, quote_on_page, value_in_quote
from saakshya.verify.gates_345 import _label_patterns, _names_field

SUFFIX = "+anchored"


def _lines(page: Page) -> list[str]:
    words = [WordBox(**w) for w in json.loads(page.words_json or "[]")]
    if words:
        return [" ".join(w.text for w in ln.words) for ln in group_lines(words)]
    return [ln.strip() for ln in (page.text or "").splitlines() if ln.strip()]


def _names(line: str, patterns: list[str]) -> bool:
    t = normalise_text(line)
    return any(re.search(rf"(?<!\w)(?:{p})(?!\w)", t) for p in patterns)


def _holds(c: FieldCandidate, line: str) -> bool:
    try:
        return value_in_quote(c.value, c.unit, line, c.scale or "none")  # type: ignore[arg-type]
    except (InvalidOperation, ValueError):
        return False


def reanchor(
    session: Session, candidates: list[FieldCandidate], catalog: FieldCatalog
) -> list[FieldCandidate]:
    """New, unsaved candidates for the found LLM candidates whose quote is not on their cited
    page but whose value sits on exactly one line of that page naming the field."""
    out: list[FieldCandidate] = []
    pages: dict[tuple[int, int], Page | None] = {}
    known = catalog.ids()
    for c in candidates:
        extractor = c.extractor or ""
        if (
            c.status != "found"
            or not extractor.startswith("llm:")
            or extractor.endswith(SUFFIX)
            or c.page_no is None
            or c.value is None
            or c.field_id not in known
        ):
            continue
        key = (c.document_id, c.page_no)
        if key not in pages:
            pages[key] = session.scalar(
                select(Page).where(Page.document_id == c.document_id, Page.page_no == c.page_no)
            )
        page = pages[key]
        if page is None:
            continue
        if c.quote and quote_on_page(c.quote, page.text or "", ocr=page.is_scanned):
            continue  # gate 1 already passes
        spec = catalog.get(c.field_id)
        patterns = _label_patterns(spec)  # keeps the field's other senses out of a match
        rl_rx = label_regex(c.row_label) if c.row_label else ""
        if rl_rx and rl_rx not in patterns:
            patterns.append(rl_rx)
        hits = [ln for ln in _lines(page) if _names_field(ln, patterns) and _holds(c, ln)]
        if len(hits) != 1 or not quote_on_page(hits[0], page.text or "", ocr=page.is_scanned):
            continue
        row_label = c.row_label if rl_rx and _names(hits[0], [rl_rx]) else None
        out.append(
            FieldCandidate(
                case_id=c.case_id, field_id=c.field_id, period=c.period, value=c.value,
                unit=c.unit, scale=c.scale, document_id=c.document_id, page_no=c.page_no,
                quote=hits[0], row_label=row_label, basis=c.basis,
                extractor=extractor + SUFFIX, status="found", error=None, run_id=c.run_id,
            )
        )  # fmt: skip
    return out
