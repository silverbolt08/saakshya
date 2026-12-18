"""Rule-based extractors for the standard tables and statements of an Indian RHP.

Each extractor takes `(session, case_id, document)` and returns unsaved `FieldCandidate`s with
status "found"; the caller (the extraction run) sets `run_id`, saves them and writes the audit
event. Extractors never guess: a value that fails a cross-check, has no stated unit, or
conflicts with another reading of the same field and period is not emitted at all. Every
quote is a contiguous piece of the page text (after whitespace collapsing) that contains the
number as written, and every candidate is checked against gates 1-2 before it is returned.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.catalog import FieldCatalog, FieldSpec, load_field_catalog
from saakshya.domain import DocType, Unit
from saakshya.extract.tables import (
    Column,
    cell_number,
    clean_label,
    find_period_columns,
    find_rows,
    unit_scale,
)
from saakshya.index.page_index import PageIndex, route_pages
from saakshya.models import Document, FieldCandidate, Page, SectionSpan
from saakshya.parse.types import WordBox
from saakshya.verify.gates import (
    Scale,
    normalise_text,
    quote_on_page,
    to_canonical,
    value_in_quote,
)


class RuleExtractor(Protocol):
    def __call__(
        self,
        session: Session,
        case_id: int,
        document: Document,
        *,
        catalog: FieldCatalog | None = None,
        run_id: str = "",
    ) -> list[FieldCandidate]: ...


# --- shared helpers ----------------------------------------------------------------------


@lru_cache(maxsize=1)
def _default_catalog() -> FieldCatalog:
    from saakshya.settings import get_settings

    cfg = get_settings().config_dir
    return load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")


def _fmt(d: Decimal) -> str:
    """Plain decimal string without exponent or trailing zeros ("362.648", "-3.2", "2")."""
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _flat(text: str) -> str:
    return " ".join(text.split())


def _pages(session: Session, document: Document, sections: Iterable[str] | None) -> list[Page]:
    """Pages of the document, in order: all of them, or those inside the given sections."""
    q = select(Page).where(Page.document_id == document.id).order_by(Page.page_no)
    if sections is None:
        return list(session.scalars(q))
    nos: set[int] = set()
    for s in session.scalars(
        select(SectionSpan).where(
            SectionSpan.document_id == document.id, SectionSpan.section_key.in_(list(sections))
        )
    ):
        nos.update(range(s.start_page, s.end_page + 1))
    return [p for p in session.scalars(q) if p.page_no in nos]


def _search_pages(session: Session, document: Document, query: str, k: int = 5) -> list[Page]:
    hits = PageIndex.build(session, document.case_id).search(query, doc_types={DocType.rhp}, k=50)
    nos = [h.ref.page_no for h in hits if h.ref.document_id == document.id][:k]
    pages = {
        p.page_no: p
        for p in session.scalars(
            select(Page).where(Page.document_id == document.id, Page.page_no.in_(nos))
        )
    }
    return [pages[n] for n in sorted(nos) if n in pages]


def _make(
    *,
    case_id: int,
    document: Document,
    spec: FieldSpec,
    page: Page,
    value: str,
    quote: str,
    name: str,
    run_id: str,
    period: str | None = None,
    scale: Scale = "none",
    row_label: str | None = None,
    basis: str | None = None,
) -> FieldCandidate | None:
    """A found candidate, or None when its own quote fails gate 1 or 2 (never emit those)."""
    if not quote_on_page(quote, page.text, ocr=page.is_scanned):
        return None
    if not value_in_quote(value, spec.unit, quote, scale):
        return None
    return FieldCandidate(
        case_id=case_id,
        field_id=spec.id,
        period=period,
        value=value,
        unit=spec.unit,
        scale=scale,
        document_id=document.id,
        page_no=page.page_no,
        quote=quote,
        row_label=row_label,
        basis=basis,
        extractor=f"rule:{name}",
        status="found",
        run_id=run_id,
    )


def _consistent(
    cands: list[FieldCandidate], numeric: Callable[[str], bool]
) -> list[FieldCandidate]:
    """Drop every (field, period) whose candidates disagree on the value; keep one candidate
    per (field, period, page)."""
    groups: dict[tuple[str, str | None], list[FieldCandidate]] = {}
    for c in cands:
        groups.setdefault((c.field_id, c.period), []).append(c)
    out: list[FieldCandidate] = []
    for (fid, _), cs in groups.items():
        assert all(c.value is not None for c in cs)
        vals = {Decimal(c.value) if numeric(fid) else c.value for c in cs}  # type: ignore[arg-type]
        if len(vals) != 1:
            continue
        seen: set[int | None] = set()
        for c in cs:
            if c.page_no not in seen:
                seen.add(c.page_no)
                out.append(c)
    return out


def _numeric_field(catalog: FieldCatalog) -> Callable[[str], bool]:
    return lambda fid: catalog.get(fid).unit not in (Unit.date, Unit.text)


def _is_rhp(document: Document) -> bool:
    return document.doc_type == DocType.rhp


_NUM = r"(\d{1,3}(?:,\d{2,3})+|\d+)"
_FOOT = r"(?:\s*\(\d{1,2}\))*"
_RUPEE = r"(?:₹|Rs\.?|INR)\s?"


def _int(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


# --- the_offer ---------------------------------------------------------------------------

_OFS = re.compile(rf"Offer for Sale{_FOOT}\s*(?:of\s+)?Up to {_NUM} Equity Shares", re.IGNORECASE)
_EMP = re.compile(
    rf"Employee Reservation Portion{_FOOT}\s*(?:of\s+)?Up to {_NUM} Equity Shares", re.IGNORECASE
)
_TOTAL = re.compile(rf"The Offer is of up to {_NUM} Equity Shares", re.IGNORECASE)
_COMPRISES_OFS = re.compile(
    rf"The Offer comprises:?\s*Offer for Sale{_FOOT}\s*(?:of\s+)?Up to {_NUM} Equity Shares",
    re.IGNORECASE,
)
# A fresh issue with a share count anywhere in the document ("Fresh Issue of up to N Equity
# Shares"); a cover-page "Fresh Issue size: Not applicable" is not one.
_FRESH = re.compile(
    rf"Fresh Issue{_FOOT}\s*(?:of\s+)?(?:up to\s+)?{_NUM} Equity Shares", re.IGNORECASE
)
_PER_SELLER = re.compile(
    r"\bby\b(?!\s+(?:the|all\s+the|our)\s+Selling\s+Shareholders\b)", re.IGNORECASE
)


def _aggregate(flat: str, m: re.Match[str]) -> bool:
    """False when the clause after the match names who sells or takes the shares ("... by
    Ankit Kumar"): that is one shareholder's portion, not the Offer's total."""
    tail = re.split(r"(?<!\d)[.;](?!\d)", flat[m.end() : m.end() + 160], maxsplit=1)[0]
    return _PER_SELLER.search(tail) is None


_FACE = re.compile(
    rf"Equity Shares (?:of|bearing|having) (?:a )?face value (?:of )?{_RUPEE}(\d+(?:\.\d+)?)(?:/-)? each",
    re.IGNORECASE,
)


def the_offer(
    session: Session,
    case_id: int,
    document: Document,
    *,
    catalog: FieldCatalog | None = None,
    run_id: str = "",
) -> list[FieldCandidate]:
    """OFS shares, employee reservation, total offer shares and face value from THE OFFER
    (and OFFER STRUCTURE) pages. The total is read where it is stated ("The Offer is of up
    to N"), or from "The Offer comprises: Offer for Sale ... N" when no page of the document
    states a fresh issue of shares (a pure offer for sale). Per-shareholder sentences
    ("... by <Selling Shareholder>") are not the Offer's totals."""
    if not _is_rhp(document):
        return []
    cat = catalog or _default_catalog()
    pages = _pages(session, document, ["the_offer", "offer_structure"])
    if not pages:
        pages = _search_pages(session, document, "The Offer comprises Offer for Sale Equity Shares")
    out: list[FieldCandidate] = []
    pure_ofs = not any(_FRESH.search(_flat(p.text)) for p in _pages(session, document, None))

    def add(fid: str, page: Page, value: str, quote: str) -> None:
        c = _make(case_id=case_id, document=document, spec=cat.get(fid), page=page, value=value,
                  quote=quote, name="the_offer", run_id=run_id)  # fmt: skip
        if c is not None:
            out.append(c)

    for page in pages:
        flat = _flat(page.text)
        for rx, fid in ((_OFS, "issue.ofs_shares"), (_EMP, "issue.employee_reservation"),
                        (_TOTAL, "issue.total_issue_shares")):  # fmt: skip
            for m in rx.finditer(flat):
                if _aggregate(flat, m):
                    add(fid, page, _fmt(_int(m[1])), m[0])
        if pure_ofs:
            for m in _COMPRISES_OFS.finditer(flat):
                add("issue.total_issue_shares", page, _fmt(_int(m[1])), m[0])
        faces = list(_FACE.finditer(flat))
        if faces and len({Decimal(m[1]) for m in faces}) == 1:
            m = faces[0]
            add("issue.face_value", page, _fmt(Decimal(m[1])), m[0])
    return _consistent(out, _numeric_field(cat))


# --- capital_structure -------------------------------------------------------------------

_CAP = re.compile(
    rf"SHARE CAPITAL (BEFORE|AFTER) THE OFFER\*?\s*(?:\d+\.\s*)?{_NUM} Equity Shares of face value "
    rf"of {_RUPEE}(\d+(?:\.\d+)?) each\s*(\d{{1,3}}(?:,\d{{2,3}})+(?:\.\d+)?)?",
    re.IGNORECASE,
)
_SEP = r"(?:[-–]|\d{1,3}(?:,\d{2,3})+|\d+)"
_PROMOTER = re.compile(
    rf"\(A\)\s*Promoters? and Promoter Group\s+(\d+)\s+{_NUM}\s+({_SEP})\s+({_SEP})\s+{_NUM}\s+(\d{{1,3}}\.\d{{1,2}})(?![\d,])",
    re.IGNORECASE,
)
_PATTERN_TOTAL = re.compile(
    rf"\bTotal\s+\d+\s+{_NUM}\s+(?:{_SEP})\s+(?:{_SEP})\s+{_NUM}\s+100(?:\.0+)?(?![\d,])",
    re.IGNORECASE,
)


def _dash_or_int(s: str) -> Decimal:
    return Decimal(0) if s in "-–" else _int(s)


def capital_structure(
    session: Session,
    case_id: int,
    document: Document,
    *,
    catalog: FieldCatalog | None = None,
    run_id: str = "",
) -> list[FieldCandidate]:
    """Pre- and post-offer issued share capital (shares, and the rupee amount only when it
    equals shares x face value), and the promoter group's pre-offer holding from the
    shareholding pattern (only when shares (IV)+(V)+(VI) = (VII) and the percentage is within
    0.01 of (VII) / total shares)."""
    if not _is_rhp(document):
        return []
    cat = catalog or _default_catalog()
    pages = _pages(session, document, ["capital_structure"])
    if not pages:
        pages = _search_pages(
            session, document, "issued subscribed paid-up share capital before the offer"
        )
    out: list[FieldCandidate] = []

    def add(fid: str, page: Page, value: str, quote: str) -> None:
        c = _make(case_id=case_id, document=document, spec=cat.get(fid), page=page, value=value,
                  quote=quote, name="capital_structure", run_id=run_id)  # fmt: skip
        if c is not None:
            out.append(c)

    for page in pages:
        flat = _flat(page.text)
        for m in _CAP.finditer(flat):
            when = "pre" if m[1].upper() == "BEFORE" else "post"
            shares, face = _int(m[2]), Decimal(m[3])
            add(
                f"issue.{when}_issue_share_capital",
                page,
                _fmt(shares),
                m[0][: m.end(2) - m.start()] + " Equity Shares",
            )
            if m[4] and _int(m[4]) == shares * face:
                add(f"issue.{when}_issue_share_capital_value", page,
                    _fmt(to_canonical(_int(m[4]), "none", Unit.INR_crore)), m[0])  # fmt: skip
        totals = {_int(t[2]) for t in _PATTERN_TOTAL.finditer(flat) if _int(t[1]) == _int(t[2])}
        for m in _PROMOTER.finditer(flat):
            iv, v, vi, vii, pct = (
                _int(m[2]),
                _dash_or_int(m[3]),
                _dash_or_int(m[4]),
                _int(m[5]),
                Decimal(m[6]),
            )
            if iv + v + vi != vii or len(totals) != 1:
                continue
            total = next(iter(totals))
            if total <= 0 or abs(vii * 100 / total - pct) > Decimal("0.01"):
                continue
            add("issuer.promoter_group_holding_pre_issue", page, _fmt(pct), m[0])
    return _consistent(out, _numeric_field(cat))


# --- restated_summary --------------------------------------------------------------------

CASH_FLOW_PAGE = re.compile(r"statement of cash flows?|cash flow statement")
CASH_FLOW_FIELDS = {"financial.cash_from_operations", "financial.capex"}
_AMOUNT_SCALES = {"none", "thousand", "lakh", "million", "crore"}


def label_regex(label: str) -> str:
    core, _ = clean_label(label)
    toks = re.findall(r"\w+|[^\w\s]", core)
    return r"\s*".join(re.escape(t) for t in toks)


def row_scale(unit: Unit, hint: str | None, page_scale: Scale | None) -> Scale | None:
    """The scale to read a row's numbers at, or None when the row's unit does not fit the
    field (an "EBITDA %" row is never the EBITDA amount)."""
    if hint == "conflict":
        return None
    if unit is Unit.INR_crore:
        if hint in _AMOUNT_SCALES - {"none"}:
            return hint  # type: ignore[return-value]
        if hint == "inr":
            return "none"
        return page_scale if hint is None else None
    if unit is Unit.INR_per_share:
        return "none" if hint in (None, "inr") else None
    if unit is Unit.percent:
        return "none" if hint in (None, "percent") else None
    if unit is Unit.ratio:
        return "none" if hint in (None, "times") else None
    return None


def _row_quote(label_words: list[WordBox], value_words: list[WordBox], cell: WordBox) -> str:
    upto = [w for w in sorted(value_words, key=lambda w: w.x0) if w.x0 <= cell.x0]
    return " ".join(w.text for w in [*label_words, *upto])


class _PageGeom:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.words = [WordBox(**w) for w in json.loads(page.words_json or "[]")]
        self.columns: list[Column] = find_period_columns(self.words, page.text)
        self.scale = unit_scale(page.text)
        self.cash_flow = bool(CASH_FLOW_PAGE.search(normalise_text(page.text)))


def restated_summary(
    session: Session,
    case_id: int,
    document: Document,
    *,
    catalog: FieldCatalog | None = None,
    run_id: str = "",
) -> list[FieldCandidate]:
    """Every annual_3_plus_stub financial field whose catalog label or alias matches a row in
    a period-column table on its routed pages (restated statements, accounting ratios, MD&A),
    across all detected period columns. Amounts need a stated scale (row or page); the
    cash-flow statement is read only for cash-flow fields."""
    if not _is_rhp(document):
        return []
    cat = catalog or _default_catalog()
    specs = [
        s for s in cat.fields
        if s.periods == "annual_3_plus_stub" and s.category == "financial" and DocType.rhp in s.doc_types
    ]  # fmt: skip
    geoms: dict[int, _PageGeom] = {}
    by_no: dict[int, Page] = {p.page_no: p for p in _pages(session, document, None)}
    out: list[FieldCandidate] = []
    for spec in specs:
        nos = [
            r.page_no
            for r in route_pages(session, case_id, spec).pages
            if r.document_id == document.id
        ]
        if not nos:
            nos = [p.page_no for p in _search_pages(session, document, spec.label, k=8)]
        regexes = list(dict.fromkeys(label_regex(a) for a in [spec.label, *spec.aliases, *spec.row_labels]))
        for no in nos:
            if no not in by_no:
                continue
            g = geoms.get(no) or geoms.setdefault(no, _PageGeom(by_no[no]))
            if not g.columns or (g.cash_flow and spec.id not in CASH_FLOW_FIELDS):
                continue
            for rx in regexes:
                for row in find_rows(g.words, rx, g.columns):
                    scale = row_scale(spec.unit, row.unit_hint, g.scale)
                    if scale is None:
                        continue
                    for period, cell in row.cells.items():
                        n = cell_number(cell.text)
                        if n is None:
                            continue
                        c = _make(
                            case_id=case_id, document=document, spec=spec, page=g.page,
                            value=_fmt(to_canonical(n, scale, spec.unit)),
                            quote=_row_quote(row.label_words, row.value_words, cell),
                            name="restated_summary", run_id=run_id, period=period, scale=scale,
                            row_label=row.label,
                            basis=row.basis.get(period),
                        )  # fmt: skip
                        if c is not None:
                            out.append(c)
    return _consistent(out, _numeric_field(cat))


# --- offer_dates -------------------------------------------------------------------------

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTH_NAMES = [
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
]  # fmt: skip
_DATE = (
    r"(?:(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s*)?"
    r"(January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(\d{1,2}),?\s+(\d{4})"
)
_DATE_RULES = [
    ("issue.bid_open_date", re.compile(rf"BID\s*/\s*(?:OFFER|ISSUE)\s+OPENS\s+ON:?{_FOOT}\s*{_DATE}", re.IGNORECASE)),
    ("issue.bid_close_date", re.compile(rf"BID\s*/\s*(?:OFFER|ISSUE)\s+CLOSES\s+ON:?{_FOOT}\s*{_DATE}", re.IGNORECASE)),
    ("issue.anchor_bid_date", re.compile(rf"ANCHOR\s+INVESTOR\s+BIDDING\s+DATE{_FOOT}\s*{_DATE}", re.IGNORECASE)),
    ("issue.anchor_bid_date", re.compile(
        rf"Anchor Investor Bidding Date will be [^.]{{0,120}}?i\.e\.,?\s*{_DATE}", re.IGNORECASE)),
    ("issue.allotment_date", re.compile(
        rf"Finalisation of Basis of Allotment with the Designated Stock Exchange\s+On or about\s+{_DATE}",
        re.IGNORECASE)),
    ("issue.listing_date", re.compile(
        rf"Commencement of trading of the Equity Shares on the Stock Exchanges\s+On or about\s+{_DATE}",
        re.IGNORECASE)),
]  # fmt: skip


def offer_dates(
    session: Session,
    case_id: int,
    document: Document,
    *,
    catalog: FieldCatalog | None = None,
    run_id: str = "",
) -> list[FieldCandidate]:
    """Bid/offer opening and closing, anchor bidding, basis-of-allotment and listing dates,
    from the fixed phrases the RHP uses (cover pages and the offer timetable). A weekday
    that does not match the date, or two different dates for one field, emit nothing."""
    if not _is_rhp(document):
        return []
    cat = catalog or _default_catalog()
    out: list[FieldCandidate] = []
    for page in _pages(session, document, None):
        flat = _flat(page.text)
        for fid, rx in _DATE_RULES:
            for m in rx.finditer(flat):
                try:
                    d = date(int(m[4]), _MONTH_NAMES.index(m[2].lower()) + 1, int(m[3]))
                except ValueError:
                    continue
                if m[1] and _WEEKDAYS[d.weekday()] != m[1].lower():
                    continue
                c = _make(case_id=case_id, document=document, spec=cat.get(fid), page=page,
                          value=d.isoformat(), quote=m[0], name="offer_dates", run_id=run_id)  # fmt: skip
                if c is not None:
                    out.append(c)
    return _consistent(out, _numeric_field(cat))


# --- price_range ---------------------------------------------------------------------------

_PRICE_DOCS = {DocType.exchange_filing, DocType.price_band_ad}
_PRICE_RANGE = re.compile(
    rf"Price\s+(?:Range|Band)\s*:?\s*{_RUPEE}\s*(\d{{1,6}})(?:\.00)?\s*(?:to|-|–)\s*"
    rf"{_RUPEE}\s*(\d{{1,6}})(?:\.00)?\s+per\s+(?:Equity\s+)?Share",
    re.IGNORECASE,
)


def price_range(
    session: Session,
    case_id: int,
    document: Document,
    *,
    catalog: FieldCatalog | None = None,
    run_id: str = "",
) -> list[FieldCandidate]:
    """Floor and cap price from an exchange sheet or price-band ad: "Price Range Rs. 665 to
    Rs. 700 per Equity Share". The RHP itself prints the band as [●], so it is not read here.
    A range whose floor is not below its cap, or two different ranges, emit nothing."""
    if document.doc_type not in _PRICE_DOCS:
        return []
    cat = catalog or _default_catalog()
    out: list[FieldCandidate] = []
    for page in _pages(session, document, None):
        for m in _PRICE_RANGE.finditer(_flat(page.text or "")):
            low, high = int(m[1]), int(m[2])
            if not 0 < low < high:
                continue
            for fid, value in (("issue.price_band_lower", m[1]), ("issue.price_band_upper", m[2])):
                c = _make(case_id=case_id, document=document, spec=cat.get(fid), page=page,
                          value=str(int(value)), quote=m[0], name="price_range", run_id=run_id)  # fmt: skip
                if c is not None:
                    out.append(c)
    return _consistent(out, _numeric_field(cat))


RULE_EXTRACTORS: dict[str, RuleExtractor] = {
    "the_offer": the_offer,
    "capital_structure": capital_structure,
    "restated_summary": restated_summary,
    "offer_dates": offer_dates,
    "price_range": price_range,
}
