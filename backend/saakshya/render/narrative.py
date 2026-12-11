"""Cited narrative for the IC Note: the model writes prose, never numbers.

Every number in a sentence is a ``{{fact id}}`` placeholder that the renderer fills from the
deterministic facts and metrics. Each sentence cites fact ids and RHP pages. A deterministic
critic rejects any sentence with a bare number, an unknown fact, an unsupplied page, no
citation, or little overlap with the cited pages. A paragraph with a rejected sentence is
re-requested (up to ``max_attempts`` in all) and then falls back to a reviewer stub.

Residency: only ``field:`` facts and metrics derived purely from them may appear. Anything
computed from the CME workbook, the proposed bid or a policy threshold is never offered to the
model, nor are policy rule results. Only the public RHP's pages are sent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.analyse.metrics import MetricResult
from saakshya.domain import DocType, Unit
from saakshya.index.page_index import PageIndex, route_pages
from saakshya.llm import LLMError, generate_for
from saakshya.models import Document, Page
from saakshya.output_map import NoteSection

FALLBACK_TEXT = "AI narrative unavailable \u2013 reviewer to draft."
MAX_SENTENCES = 6
MAX_EXCERPT_PAGES = 6
EXCERPT_CHARS = 2500
OVERLAP_MIN = 0.3
_CONFIDENTIAL_KINDS = ("cme:", "proposal:", "threshold:")
_NEVER_METRICS = {"policy_conclusion"}
_USABLE = ("OK", "REVIEW")

NARRATIVE_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "sentences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "fact_ids": {"type": "array", "items": {"type": "string"}},
                    "source_pages": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["text", "fact_ids", "source_pages"],
            },
        }
    },
    "required": ["sentences"],
}

SYSTEM_PROMPT = (
    "You write short, factual paragraphs for a bank's investment committee note about an IPO. "
    "Rules: (1) Never write a number, amount, percentage, date or count yourself. Wherever a figure "
    "belongs, write the placeholder for it exactly as given, in double braces, for example "
    "{{field:financial.pat@FY2026}}. Fiscal period names such as FY2026 are fine outside "
    "placeholders. Do NOT copy any other digit from the excerpts (no years, dates, percentages, "
    "counts, page numbers or amounts in the sentence text): describe qualitatively or leave it out. (2) Use only the fact ids listed in the prompt, list each id you used in "
    "fact_ids, and list the page numbers of the excerpts that support the sentence in "
    "source_pages. (3) Say nothing that the excerpts or the listed facts do not support; do not "
    "give opinions or a recommendation. (4) Return at most 6 sentences. Reply with JSON only."
)

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_PERIOD_RE = re.compile(r"\b(?:Q[1-4])?FY\d{4}\b")
_WORD_RE = re.compile(r"[a-z]{3,}")
_STOP_TEXT = (
    "the and for with that this from are was were has have had its their they them which who "
    "whom will would can could may might not but all any our out per also into than then over "
    "such these those been being more most other some only both each upon about under between "
    "while where when what how why there here you your his her she him one two"
)
_STOPWORDS = frozenset(_STOP_TEXT.split())


@dataclass
class NarrativeSentence:
    text: str
    fact_ids: list[str] = field(default_factory=list)
    source_pages: list[int] = field(default_factory=list)


@dataclass
class NarrativeResult:
    section: NoteSection
    sentences: list[NarrativeSentence]
    status: Literal["ok", "fallback"]
    attempts: int
    rejections: list[str] = field(default_factory=list)


# --- allowed facts ---------------------------------------------------------------------------


def _show(value: str, unit: Unit | str | None) -> str:
    unit = Unit(unit) if unit is not None and not isinstance(unit, Unit) else unit
    if unit == Unit.INR_crore:
        return f"\u20b9{value} Cr"
    if unit == Unit.INR_per_share:
        return f"\u20b9{value}"
    if unit == Unit.percent:
        return f"{value}%"
    if unit == Unit.ratio:
        return f"{value}x"
    return value if len(value) <= 160 else value[:157] + "..."


def _fact_id(kind: str, ident: str, period: str | None) -> str:
    return f"{kind}:{ident}" + (f"@{period}" if period else "")


def _tainted(results: dict[tuple[str, str | None], MetricResult]):
    """Memoised: does a metric depend, at any depth, on CME, the proposal or a threshold?"""
    memo: dict[tuple[str, str | None], bool] = {}

    def check(key: tuple[str, str | None]) -> bool:
        if key in memo:
            return memo[key]
        memo[key] = True  # cycle or unknown: refuse
        m = results.get(key)
        if m is None:
            return True
        bad = False
        for i in m.inputs:
            if i.ref.startswith(_CONFIDENTIAL_KINDS):
                bad = True
            elif i.ref.startswith("metric:"):
                name, _, period = i.ref[len("metric:") :].partition("@")
                bad = bad or check((name, period or None))
        memo[key] = bad
        return bad

    return check


def allowed_facts(section: NoteSection, analysis, catalog=None, specs=None) -> dict[str, str]:
    """Fact id -> "label: display" for the facts a section's narrative may cite.

    Only ``field:`` refs and ``metric:`` refs that depend on no ``cme:``, ``proposal:`` or
    ``threshold:`` input (at any depth). ``rule:`` refs and policy_conclusion never. Only
    usable (OK or REVIEW) values are offered, one id per period.
    """
    metric_labels = {s.id: s.label for s in (specs or [])}
    results = {(m.metric_id, m.period): m for m in analysis.metrics}
    tainted = _tainted(results)
    out: dict[str, str] = {}
    for ref in [*section.verified_facts, *section.calculated_facts]:
        kind, _, rest = ref.partition(":")
        if kind == "field":
            fid, _, period = rest.partition("@")
            label = catalog.get(fid).label if catalog is not None and fid in catalog.ids() else fid
            for f in analysis.facts:
                if f.field_id != fid or (period and f.period != period):
                    continue
                if f.status not in _USABLE or f.value is None:
                    continue
                shown = f"{label} ({f.period})" if f.period else label
                out[_fact_id("field", fid, f.period)] = f"{shown}: {_show(f.value, f.unit)}"
        elif kind == "metric":
            if rest in _NEVER_METRICS:
                continue
            label = metric_labels.get(rest, rest)
            for m in analysis.metrics:
                key = (m.metric_id, m.period)
                if m.metric_id != rest or m.status not in _USABLE or m.result is None:
                    continue
                if tainted(key):
                    continue
                shown = f"{label} ({m.period})" if m.period else label
                out[_fact_id("metric", rest, m.period)] = f"{shown}: {_show(m.display, m.unit)}"
    return out


# --- critic ----------------------------------------------------------------------------------


def _content_words(text: str) -> set[str]:
    words = (w[:-1] if len(w) > 4 and w.endswith("s") else w for w in _WORD_RE.findall(text.lower()))
    return {w for w in words if w not in _STOPWORDS}


def critic(sentence: NarrativeSentence, allowed: set[str], excerpts: dict[int, str]) -> str | None:
    """Reason a sentence is rejected, or None when it is accepted."""
    if not sentence.fact_ids and not sentence.source_pages:
        return "no citation"
    text = sentence.text
    bare = _PERIOD_RE.sub(" ", _PLACEHOLDER_RE.sub(" ", text))
    if any(c.isdigit() for c in bare):
        return "bare number"
    for ref in [*_PLACEHOLDER_RE.findall(text), *sentence.fact_ids]:
        if ref not in allowed:
            return f"fact not allowed: {ref}"
    for p in sentence.source_pages:
        if p not in excerpts:
            return f"page not supplied: {p}"
    if sentence.source_pages:
        words = _content_words(_PLACEHOLDER_RE.sub(" ", _PERIOD_RE.sub(" ", text)))
        if words:
            page_words = _content_words(" ".join(excerpts[p] for p in sentence.source_pages))
            if len(words & page_words) / len(words) < OVERLAP_MIN:
                return "unsupported by cited page"
    return None


# --- excerpts and prompt ---------------------------------------------------------------------


class _Route:
    def __init__(self, sections: list[str]):
        self.doc_types = [DocType.rhp]
        self.target_sections = sections


def section_excerpts(
    session: Session, section: NoteSection, rhp_doc: Document, index: PageIndex
) -> dict[int, str]:
    """Up to 6 RHP pages from the section's source sections, best BM25 match first, each
    trimmed to 2,500 characters. No source sections means no excerpts."""
    if not section.source_sections:
        return {}
    routed = [
        r
        for r in route_pages(session, rhp_doc.case_id, _Route(section.source_sections)).pages  # type: ignore[arg-type]
        if r.document_id == rhp_doc.id
    ]
    if not routed:
        return {}
    query = " ".join([section.name, *section.narrative_topics])
    hits = index.search(query, doc_types={DocType.rhp}, pages=set(routed), k=MAX_EXCERPT_PAGES)
    chosen = [h.ref for h in hits] or routed[:MAX_EXCERPT_PAGES]
    out: dict[int, str] = {}
    for ref in sorted(chosen, key=lambda r: r.page_no):
        text = session.scalar(
            select(Page.text).where(Page.document_id == ref.document_id, Page.page_no == ref.page_no)
        )
        out[ref.page_no] = " ".join((text or "").split())[:EXCERPT_CHARS]
    return out


def build_prompt(
    section: NoteSection, allowed: dict[str, str], excerpts: dict[int, str], rejections: list[str]
) -> str:
    """Only labels and ids of allowed facts, and public RHP excerpts, ever enter the prompt."""
    labels = "\n".join(f"- {{{{{fid}}}}}  ({text.split(':')[0]})" for fid, text in allowed.items())
    pages = "\n\n".join(f"[page {n}]\n{t}" for n, t in excerpts.items())
    parts = [
        f"Section: {section.name}",
        "Topics to cover: " + "; ".join(section.narrative_topics),
        "Facts you may cite (write the placeholder, never the figure):\n" + (labels or "(none)"),
        "RHP excerpts you may cite by page number:\n" + (pages or "(none supplied)"),
        f"Write at most {MAX_SENTENCES} sentences.",
    ]
    if rejections:
        parts.append(
            "Your previous attempt was rejected for these reasons; fix them:\n"
            + "\n".join(f"- {r}" for r in rejections)
        )
    return "\n\n".join(parts)


def _parse(resp: dict) -> list[NarrativeSentence] | None:
    raw = resp.get("sentences") if isinstance(resp, dict) else None
    if not isinstance(raw, list):
        return None
    out: list[NarrativeSentence] = []
    for s in raw:
        if not isinstance(s, dict) or not isinstance(s.get("text"), str):
            return None
        ids, pages = s.get("fact_ids", []), s.get("source_pages", [])
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            return None
        if not isinstance(pages, list) or not all(
            isinstance(p, int) and not isinstance(p, bool) for p in pages
        ):
            return None
        ids = [_PLACEHOLDER_RE.sub(r"\1", i).strip() for i in ids]
        out.append(NarrativeSentence(s["text"], ids, list(pages)))
    return out


def fallback_sentence(allowed: dict[str, str]) -> NarrativeSentence:
    bullets = "\n".join(f"- {text.split(':')[0]}: {{{{{fid}}}}}" for fid, text in allowed.items())
    return NarrativeSentence(
        FALLBACK_TEXT + ("\n" + bullets if bullets else ""), list(allowed), []
    )


def draft_narrative(
    section: NoteSection,
    analysis,
    rhp_doc: Document,
    index: PageIndex,
    provider,
    *,
    session: Session | None = None,
    catalog=None,
    specs=None,
    max_attempts: int = 3,
) -> NarrativeResult:
    allowed = allowed_facts(section, analysis, catalog, specs)
    rejections: list[str] = []

    def fallback(attempts: int) -> NarrativeResult:
        return NarrativeResult(section, [fallback_sentence(allowed)], "fallback", attempts, rejections)

    if provider is None:
        rejections.append("no provider")
        return fallback(0)
    excerpts = section_excerpts(session, section, rhp_doc, index) if session is not None else {}
    reasons: list[str] = []
    for attempt in range(1, max_attempts + 1):
        prompt = build_prompt(section, allowed, excerpts, reasons)
        try:
            resp = generate_for(provider, [rhp_doc], SYSTEM_PROMPT, prompt, NARRATIVE_SCHEMA)
        except LLMError as exc:
            rejections.append(f"attempt {attempt}: {type(exc).__name__}: {exc}")
            return fallback(attempt)
        sentences = _parse(resp)
        if sentences is None:
            rejections.append(f"attempt {attempt}: invalid response shape")
            return fallback(attempt)
        reasons = []
        if not sentences:
            reasons.append("no sentences")
        if len(sentences) > MAX_SENTENCES:
            reasons.append(f"more than {MAX_SENTENCES} sentences")
        for i, s in enumerate(sentences, 1):
            why = critic(s, set(allowed), excerpts)
            if why:
                reasons.append(f"sentence {i}: {why}")
        if not reasons:
            return NarrativeResult(section, sentences, "ok", attempt, rejections)
        rejections.extend(f"attempt {attempt}: {r}" for r in reasons)
    return fallback(max_attempts)


