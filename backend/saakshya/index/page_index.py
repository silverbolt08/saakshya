"""BM25 index over every page of every parsed document, plus section routing.

The index never skips pages: extractors use `route_pages` to pick the pages a field should be
read from, and `PageIndex.search` to rank pages inside (or outside) that routing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.catalog import FieldSpec
from saakshya.domain import DocType, ParseStatus
from saakshya.models import Document, Page, SectionSpan
from saakshya.verify.gates import normalise_text

_W = "\\w\u0900-\u097f"  # \w misses Devanagari combining marks
_TOKEN_RE = re.compile(rf"[{_W}]+(?:[,.][{_W}]+)*")
_GROUPED_NUM_RE = re.compile(r"^\d{1,3}(,\d{2,3})+(\.\d+)?$")
_STOPWORDS = frozenset(["of", "the", "and", "in", "to", "for", "a", "an", "on", "by", "as", "at", "is", "or", "with"])


@dataclass(frozen=True)
class PageRef:
    document_id: int
    page_no: int


@dataclass(frozen=True)
class RouteResult:
    pages: list[PageRef]
    missing_sections: list[str]


@dataclass(frozen=True)
class PageHit:
    ref: PageRef
    score: float


def tokenise(text: str) -> list[str]:
    """Normalised word and number tokens. A grouped number is kept as written ("12,174,046")
    and also comma-stripped ("12174046"), so either spelling matches the other."""
    out: list[str] = []
    for tok in _TOKEN_RE.findall(normalise_text(text)):
        out.append(tok)
        if _GROUPED_NUM_RE.match(tok):
            out.append(tok.replace(",", ""))
    return out


def _indexable_docs(session: Session, case_id: int) -> list[Document]:
    return list(
        session.scalars(
            select(Document)
            .where(
                Document.case_id == case_id,
                Document.parse_status == ParseStatus.parsed,
                Document.duplicate_of.is_(None),
            )
            .order_by(Document.id)
        )
    )


class PageIndex:
    def __init__(self, refs: list[PageRef], doc_types: list[DocType], corpus: list[list[str]]):
        self._refs = refs
        self._doc_types = doc_types
        self._bm25 = BM25Okapi(corpus) if corpus else None
        self._tokensets = [set(c) for c in corpus]

    def __len__(self) -> int:
        return len(self._refs)

    @classmethod
    def build(cls, session: Session, case_id: int) -> PageIndex:
        refs: list[PageRef] = []
        dts: list[DocType] = []
        corpus: list[list[str]] = []
        for doc in _indexable_docs(session, case_id):
            pages = session.scalars(
                select(Page).where(Page.document_id == doc.id).order_by(Page.page_no)
            )
            for p in pages:
                text = p.text or ""
                if p.is_scanned and p.ocr_b_text:
                    text = f"{text}\n{p.ocr_b_text}"
                refs.append(PageRef(doc.id, p.page_no))
                dts.append(doc.doc_type)
                corpus.append(tokenise(text) or ["\x00"])
        return cls(refs, dts, corpus)

    def search(
        self,
        query: str,
        *,
        doc_types: set[DocType] | None = None,
        pages: set[PageRef] | None = None,
        k: int = 8,
    ) -> list[PageHit]:
        """Rank pages by BM25. Scores are relative, not thresholds. English stopwords are
        dropped from the query only; a page must share at least one remaining token."""
        q = [t for t in tokenise(query) if t not in _STOPWORDS]
        if self._bm25 is None or not q:
            return []
        scores = self._bm25.get_scores(q)
        qset = set(q)
        # Match on token overlap, not score > 0: BM25's idf is <= 0 for tiny corpora.
        hits = [
            PageHit(ref, float(s))
            for ref, dt, s, toks in zip(
                self._refs, self._doc_types, scores, self._tokensets, strict=True
            )
            if not qset.isdisjoint(toks)
            and (doc_types is None or dt in doc_types)
            and (pages is None or ref in pages)
        ]
        hits.sort(key=lambda h: (-h.score, h.ref.document_id, h.ref.page_no))
        return hits[:k]


def route_pages(session: Session, case_id: int, spec: FieldSpec) -> RouteResult:
    """Pages a field should be read from: inside the spans of its target sections, for
    documents of its doc types. Empty target sections means every page of those documents.
    `missing_sections` lists target sections with no span in any matching document; an
    extractor must fall back to `PageIndex.search` over the field's doc types when `pages`
    is empty."""
    wanted = set(spec.doc_types)
    out: list[PageRef] = []
    found: set[str] = set()
    for doc in _indexable_docs(session, case_id):
        if doc.doc_type not in wanted:
            continue
        if not spec.target_sections:
            nos = session.scalars(
                select(Page.page_no).where(Page.document_id == doc.id).order_by(Page.page_no)
            )
            out.extend(PageRef(doc.id, n) for n in nos)
            continue
        spans = session.scalars(
            select(SectionSpan).where(
                SectionSpan.document_id == doc.id,
                SectionSpan.section_key.in_(spec.target_sections),
            )
        )
        nos_set: set[int] = set()
        for s in spans:
            found.add(s.section_key)
            nos_set.update(range(s.start_page, s.end_page + 1))
        out.extend(PageRef(doc.id, n) for n in sorted(nos_set))
    missing = [k for k in spec.target_sections if k not in found]
    return RouteResult(out, missing)
