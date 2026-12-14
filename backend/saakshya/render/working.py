"""The 7-tab IPO Working: an Excel workbook whose every number is traceable and recalculable.

Extracted Data holds the facts as literal values, each with a comment naming its page. Every
other tab links to those cells with formulas, every metric is a live Excel formula translated
from its DSL definition, and the policy rows are live IF formulas over the bid cell, so editing
the bid recomputes headroom and PASS/FAIL in Excel. A metric the engine refused or could not
compute is written as text and no formula ever refers to it: Excel must never show a number the
engine would not.

`build_working` lays everything out in memory (cell addresses, formulas and the value the
engine expects for each formula); `write_working` writes it with openpyxl and returns the
expected values so `recalc.verify_recalc` can check a pycel recalculation against them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

import openpyxl
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from saakshya.access import MASKED_TEXT
from saakshya.analyse.dsl import Ref, refs, to_excel
from saakshya.analyse.facts import Fact, not_applicable_text
from saakshya.analyse.metrics import MetricResult, MetricSpec, concrete_period
from saakshya.domain import Unit
from saakshya.output_map import OutputMap
from saakshya.pipeline.analyse_job import LoadedAnalysis
from saakshya.policy.rules import PolicyRuleSet
from saakshya.render.recalc import Expected
from saakshya.render.style import (
    BANNER,
    EXCEPTION_FILL,
    HEADER_FILL,
    INPUT_FILL,
    NOT_APPLICABLE_COLOUR,
    TAG_COLOURS,
    Tag,
    doc_label,
    number_format,
)

EXTRACTED = "Extracted Data"
LIMITS = "Limits & Policy Tests"
EXCEPTIONS = "Exceptions & Sources"
SUPPORT = "Supporting calculations"
_USABLE = ("OK", "REVIEW")
_NON_NUMERIC = (Unit.date, Unit.text)
_SEVERITY = {"NOT_APPLICABLE": 0, "CONFLICT": 4, "INADMISSIBLE": 3, "MISSING": 2, "REVIEW": 1, "STALE": 0.5, "OK": 0}
_FIRST = 4  # first data row


class _Unresolvable(Exception):
    """A formula would have to refer to a cell that holds no number."""


@dataclass
class Cell:
    value: object = None  # a literal: Decimal | str | None
    formula: str | None = None
    expected: Expected | None = None  # what a recalculation of `formula` must give
    tag: Tag | None = None
    amber: bool = False  # needs a person: REVIEW, MISSING, CONFLICT, stale, refused
    input: bool = False  # a cell the analyst may edit
    unit: Unit | None = None
    comment: str | None = None
    bold: bool = False
    grey: bool = False  # not applicable to this offer structure: grey text, never an exception
    live_status: bool = False  # PASS/FAIL formula: highlight FAIL
    bid_validation: bool = False  # the bid cell: only a number above zero


@dataclass
class SheetModel:
    name: str
    cells: dict[tuple[int, int], Cell] = field(default_factory=dict)
    next_row: int = _FIRST
    support_header: int | None = None
    widths: dict[int, float] = field(default_factory=dict)
    title: str = ""

    def put(self, row: int, col: int, cell: Cell) -> Cell:
        self.cells[(row, col)] = cell
        return cell


@dataclass
class WorkingModel:
    sheets: list[SheetModel]
    periods: list[str]  # column order, oldest first
    synthetic: bool

    def sheet(self, name: str) -> SheetModel:
        return next(s for s in self.sheets if s.name == name)


@dataclass
class Lookups:
    """Names the analysis rows do not carry: document labels and files, extractor per candidate."""

    doc_labels: Mapping[int, str] = field(default_factory=dict)
    doc_files: Mapping[int, str] = field(default_factory=dict)
    extractors: Mapping[int, str] = field(default_factory=dict)  # candidate id -> extractor
    cme_file: str | None = None  # file name of the CME workbook
    override_actors: Mapping[int, str] = field(default_factory=dict)  # override id -> actor
    rhp_id: int | None = None  # the case's RHP document (narrative "RHP p.N" citations)


def load_lookups(session, analysis: LoadedAnalysis) -> Lookups:
    """Read document labels, file names and extractors for an analysis' facts."""
    from sqlalchemy import select

    from saakshya.models import Document, FieldCandidate, FieldOverride

    docs = list(session.scalars(select(Document).where(Document.case_id == analysis.run.case_id)))
    cids = [f.candidate_id for f in analysis.facts if f.candidate_id is not None]
    ext = (
        dict(
            session.execute(
                select(FieldCandidate.id, FieldCandidate.extractor).where(
                    FieldCandidate.id.in_(cids)
                )
            ).all()
        )
        if cids
        else {}
    )
    cme = next((d.file_name for d in docs if d.doc_type.value == "cme_summary"), None)
    oids = [f.override_id for f in analysis.facts if f.override_id is not None]
    actors = (
        dict(session.execute(
            select(FieldOverride.id, FieldOverride.actor).where(FieldOverride.id.in_(oids))
        ).all())
        if oids else {}
    )  # fmt: skip
    rhp = next((d.id for d in docs if d.doc_type.value == "rhp"), None)
    return Lookups(
        {d.id: doc_label(d) for d in docs}, {d.id: d.file_name for d in docs}, ext, cme,
        override_actors=actors, rhp_id=rhp,
    )  # fmt: skip


def _cap(quote: str, n: int = 200) -> str:
    return quote if len(quote) <= n else quote[: n - 1] + "\u2026"


_REVIEWED = {"corrected": "corrected", "conflict_resolved": "resolved", "verified": "verified"}
_MASKED_STATUS = "MASKED"  # a DCM-only value in the internal-tier pack (access.mask_analysis)


def text_for(m: MetricResult) -> str:
    if m.status == "REFUSED":
        return f"N/M ({m.refusal_code}) – {m.reason}"
    return m.display


def _dec(text: str | None) -> Decimal | None:
    try:
        return None if text is None else Decimal(text)
    except InvalidOperation:
        return None


def _fact_literal(f: Fact) -> Expected | None:
    """The value as written to Extracted Data: a Decimal for numeric units, else the text."""
    if f.value is None:
        return None
    if f.unit not in _NON_NUMERIC:
        d = _dec(f.value)
        if d is not None and d.is_finite():
            return d
    return f.value


class _Builder:
    def __init__(
        self,
        analysis: LoadedAnalysis,
        output_map: OutputMap,
        specs: list[MetricSpec],
        periods: list[str],
        rules: PolicyRuleSet | None,
        lookups: Lookups,
        synthetic: bool,
        masked: bool = False,
    ):
        self.a = analysis
        self.masked = masked
        self.map = output_map
        self.spec = {s.id: s for s in specs}
        self.newest_first = list(periods)
        self.ordered = list(reversed(periods))
        self.rules = {r.id: r for r in rules.rules} if rules else {}
        self.lk = lookups
        self.synthetic = synthetic
        self.fmap = {(f.field_id, f.period): f for f in analysis.facts}
        self.results: dict[tuple[str, str | None], MetricResult] = {
            (m.metric_id, m.period): m for m in analysis.metrics
        }
        self.by_metric: dict[str, list[MetricResult]] = {}
        for m in analysis.metrics:
            self.by_metric.setdefault(m.metric_id, []).append(m)
        self.sheets = {n.name: SheetModel(n.name) for n in output_map.working_tabs}
        self.n = len(periods)
        self.status_col = 4 + self.n
        self.source_col = 5 + self.n
        # homes: where each thing lives
        self.field_home: dict[tuple[str, str | None], tuple[str, int, int]] = {}
        self.metric_home: dict[tuple[str, str | None], tuple[str, int, int]] = {}
        self.input_home: dict[tuple[str, str], tuple[str, int, int]] = {}
        self.input_value: dict[tuple[str, str], Decimal | None] = {}
        self.input_unit: dict[tuple[str, str], Unit] = {}
        self._collect_inputs()

    # ---- addressing ---------------------------------------------------------------------

    def pcol(self, period: str) -> int:
        return 4 + self.ordered.index(period)

    @staticmethod
    def addr(from_sheet: str, home: tuple[str, int, int]) -> str:
        sheet, row, col = home
        cell = f"{get_column_letter(col)}{row}"
        return cell if sheet == from_sheet else f"'{sheet}'!{cell}"

    @staticmethod
    def key(home: tuple[str, int, int]) -> str:
        return f"{home[0]}!{get_column_letter(home[2])}{home[1]}"

    def new_row(self, sheet: SheetModel) -> int:
        r = sheet.next_row
        sheet.next_row += 1
        return r

    def support_row(self, sheet: SheetModel) -> int:
        if sheet.support_header is None:
            sheet.next_row += 1  # a blank row before the sub-header
            sheet.support_header = self.new_row(sheet)
            sheet.put(sheet.support_header, 1, Cell(value=SUPPORT, bold=True))
        return self.new_row(sheet)

    # ---- inputs (bid, CME, thresholds) --------------------------------------------------

    def _collect_inputs(self) -> None:
        if self.masked:  # CME, the bid and every threshold are DCM-only: no input holds a value
            return
        bid = _dec(self.a.run.bid_amount)
        self.input_value[("proposal", "bid_amount")] = bid
        self.input_unit[("proposal", "bid_amount")] = Unit.INR_crore
        for m in self.a.metrics:
            for ln in m.inputs:
                kind, _, rid = ln.ref.partition(":")
                if kind in ("cme", "threshold") and ln.value is not None:
                    self.input_value.setdefault((kind, rid), _dec(ln.value))
                    self.input_unit.setdefault((kind, rid), Unit.INR_crore)
        for rid, rule in self.rules.items():
            if rule.threshold is not None and rule.comparator in (">=", ">", "<", "<="):
                self.input_value[("threshold", rid)] = _dec(rule.threshold)
                self.input_unit[("threshold", rid)] = rule.unit

    def input_label(self, kind: str, rid: str) -> str:
        return {"proposal": "Proposed bid (INR crore)", "cme": f"CME input {rid}"}.get(
            kind, f"Policy threshold {rid}"
        )

    def ensure_input(self, kind: str, rid: str) -> tuple[str, int, int]:
        home = self.input_home.get((kind, rid))
        if home is None:
            sheet = self.sheets[LIMITS]
            row = self.support_row(sheet)
            home = (LIMITS, row, 3)
            self.input_home[(kind, rid)] = home
            self.fill_input(sheet, row, self.input_label(kind, rid), f"{kind}:{rid}", kind, rid)
        return home

    def input_source(self, kind: str, rid: str) -> str:
        if kind == "proposal":
            return "Proposal (edit the bid to re-run the tests)"
        if kind == "cme":
            sheet = (
                "Holdings"
                if rid in ("industry_exposure_existing", "issuer_existing_holding")
                else "Limits"
            )
            return f"synthetic CME {self.lk.cme_file or 'workbook'} \u00b7 {sheet}"
        return f"config/policy_rules.yaml {rid}"

    @property
    def bid_text(self) -> str:
        if self.masked:
            return MASKED_TEXT
        return self.a.run.bid_amount or "none"

    def depends_on_bid(self, mid: str, _seen: frozenset = frozenset()) -> bool:
        spec = self.spec.get(mid)
        if spec is None or mid in _seen:
            return False
        return any(
            r.kind == "proposal"
            or (r.kind == "metric" and self.depends_on_bid(r.id, _seen | {mid}))
            for r in refs(spec.node)
        )

    def guard_bid(self, sheet_name: str, expr: str) -> str:
        """Wrap a formula body so a blank, text, zero or negative bid shows CHECK BID."""
        b = self.addr(sheet_name, self.ensure_input("proposal", "bid_amount"))
        return f'IF(OR(NOT(ISNUMBER({b})),{b}<=0),"CHECK BID",{expr})'

    def fill_input(self, sheet, row, label, ref, kind, rid) -> None:
        sheet.put(row, 1, Cell(value=label))
        sheet.put(row, 2, Cell(value=ref))
        value = self.input_value.get((kind, rid))
        unit = self.input_unit.get((kind, rid), Unit.INR_crore)
        home = self.input_home[(kind, rid)]
        if self.masked:
            sheet.put(row, 3, Cell(value=MASKED_TEXT, grey=True))
            sheet.put(row, self.status_col, Cell(value=_MASKED_STATUS, grey=True))
            sheet.put(row, self.source_col, Cell(value="DCM-only input (internal tier)"))
            return
        if (sheet.name, row, 3) == home:
            if value is None:
                what = "no bid entered" if kind == "proposal" else "not provided"
                sheet.put(
                    row,
                    3,
                    Cell(
                        value=f"Not available – {what}",
                        tag="EXCEPTION",
                        amber=True,
                        input=kind == "proposal",
                        bid_validation=kind == "proposal",
                    ),
                )
                sheet.put(row, self.status_col, Cell(value="MISSING", tag="EXCEPTION", amber=True))
            else:
                sheet.put(row, 3, Cell(value=value, unit=unit, input=True, tag="EXTRACTED",
                                       bid_validation=kind == "proposal"))  # fmt: skip
                sheet.put(row, self.status_col, Cell(value="INPUT"))
                sheet.put(row, self.source_col, Cell(value=self.input_source(kind, rid)))
        else:  # a repeat of an input: link to its home so one edit moves every use
            h = self.input_home[(kind, rid)]
            if value is None:
                sheet.put(row, 3, Cell(value="Not available", tag="EXCEPTION", amber=True))
            else:
                sheet.put(
                    row,
                    3,
                    Cell(
                        formula="=" + self.addr(sheet.name, h),
                        expected=value,
                        unit=unit,
                        tag="CALCULATED",
                    ),
                )
                sheet.put(row, self.status_col, Cell(value="LINKED"))

    # ---- extracted data -----------------------------------------------------------------

    def fact_periods(self, fid: str) -> list[str | None]:
        if (fid, None) in self.fmap:
            return [None]
        return [p for p in self.ordered if (fid, p) in self.fmap]

    def fact_comment(self, f: Fact) -> str:
        lab = self.lk.doc_labels.get(f.document_id, f"doc {f.document_id}")
        ext = self.lk.extractors.get(f.candidate_id, "extractor unknown")
        word = _REVIEWED.get(f.review_state)
        who = self.lk.override_actors.get(f.override_id, "a reviewer") if f.override_id else None
        if word and who and f.review_state != "verified":
            # a reviewer's own value passed gates 1-2 at entry; its 5-gate score does not apply
            text = f"{lab} p.{f.page_no} · {word} by {who}"
            if f.candidate_id is not None:
                text += f" · {ext}"
        else:
            text = f"{lab} p.{f.page_no} · gates {f.gates_passed}/5 · {ext}"
            if word and who:
                text += f" · {word} by {who}"
        if f.stale:
            when = f.retrieved_at.isoformat(timespec="minutes") if f.retrieved_at else "unknown"
            text += f" · STALE (retrieved {when})"
        return text

    def fact_source(self, f: Fact) -> str | None:
        if f.page_no is None or f.document_id is None:
            return None
        return f"{self.lk.doc_labels.get(f.document_id, f'doc {f.document_id}')} p.{f.page_no}"

    def ensure_field(self, fid: str, period: str | None) -> None:
        """Make sure Extracted Data holds this (field, period) as a literal cell; any periods of
        the field not yet placed go in one row under the supporting sub-header."""
        if (fid, period) in self.field_home:
            return
        missing = [p for p in self.fact_periods(fid) if (fid, p) not in self.field_home]
        if period not in missing:
            return
        sheet = self.sheets[EXTRACTED]
        row = self.support_row(sheet)
        self.register_field(sheet.name, row, fid, missing)
        self.fill_field_row(sheet, row, fid, fid, f"field:{fid}", missing)

    def register_field(self, sheet: str, row: int, fid: str, periods) -> None:
        for p in periods:
            col = 3 if p is None else self.pcol(p)
            self.field_home.setdefault((fid, p), (sheet, row, col))

    def field_addr(self, from_sheet: str, fid: str, period: str | None) -> str:
        self.ensure_field(fid, period)
        f = self.fmap.get((fid, period))
        home = self.field_home.get((fid, period))
        if (
            f is None or home is None or f.status not in _USABLE or f.value is None
            or f.value == MASKED_TEXT
        ):
            raise _Unresolvable(f"field:{fid}@{period} has no value")
        return self.addr(from_sheet, home)

    def fill_field_row(self, sheet, row, label, fid, ref, periods) -> None:
        sheet.put(row, 1, Cell(value=label))
        sheet.put(row, 2, Cell(value=ref))
        worst, sources, notes = "OK", [], []
        for p in periods:
            col = 3 if p is None else self.pcol(p)
            f = self.fmap.get((fid, p))
            if f is None:
                continue
            if _SEVERITY[f.status] > _SEVERITY[worst]:
                worst = f.status
            if f.stale and worst == "OK":
                worst = "STALE"
            if f.status == "NOT_APPLICABLE":
                sheet.put(row, col, Cell(value=not_applicable_text(f), grey=True))
                continue
            src = self.fact_source(f)
            if src:
                sources.append(src if p is None else f"{p}: {src}")
            if f.status != "OK" or f.stale:
                notes.append(f"{p or 'value'}: {'; '.join(f.reasons) or f.status}")
            unit = f.unit
            home = self.field_home.get((fid, p))
            is_home = home == (sheet.name, row, col)
            usable = f.status in _USABLE and f.value is not None
            if sheet.name == EXTRACTED and is_home:
                if usable:
                    sheet.put(row, col, Cell(
                        value=_fact_literal(f), unit=unit, tag="EXTRACTED",
                        amber=f.status != "OK" or f.stale, comment=self.fact_comment(f)))  # fmt: skip
                else:
                    alt = "; ".join(
                        f"{a.value} ({self.lk.doc_labels.get(a.document_id, a.document_id)}"
                        f" p.{a.page_no})"
                        for a in f.alternatives
                    )
                    sheet.put(row, col, Cell(
                        value=None, amber=True, tag="EXCEPTION",
                        comment=f"{f.status}" + (f": {alt}" if alt else "")))  # fmt: skip
            elif usable and home is not None:
                sheet.put(row, col, Cell(
                    formula="=" + self.addr(sheet.name, home), expected=_fact_literal(f),
                    unit=unit, tag="EXTRACTED", amber=f.status != "OK" or f.stale))  # fmt: skip
            elif not usable:
                label_ = {
                    "CONFLICT": "Conflict – no resolved value",
                    "MISSING": "Missing",
                    "INADMISSIBLE": "Inadmissible source",
                }.get(f.status, f.status)
                sheet.put(row, col, Cell(value=label_, tag="EXCEPTION", amber=True))
        if not any(self.fmap.get((fid, p)) for p in periods):
            worst = "NO FACT"
            sheet.put(row, 3, Cell(value="Not analysed", tag="EXCEPTION", amber=True))
        if all(
            (f := self.fmap.get((fid, p))) is not None and f.status == "NOT_APPLICABLE"
            for p in periods
        ):
            sheet.put(row, self.status_col, Cell(value="NOT APPLICABLE", grey=True))
        else:
            sheet.put(row, self.status_col, Cell(
                value=worst, amber=worst != "OK", tag="EXCEPTION" if worst != "OK" else None))  # fmt: skip
        text = "; ".join(dict.fromkeys(sources))
        if notes:
            text = (text + " | " if text else "") + " | ".join(notes)
        if text:
            sheet.put(row, self.source_col, Cell(value=text))

    # ---- metrics ------------------------------------------------------------------------

    def metric_col(self, spec: MetricSpec, r: MetricResult) -> int:
        return self.pcol(r.period) if spec.periods == "each" and r.period else 3

    def find_result(self, mid: str, cp: str | None) -> MetricResult | None:
        spec = self.spec[mid]
        if spec.periods == "none":
            return self.results.get((mid, None))
        if spec.periods == "latest_fy":
            return (self.by_metric.get(mid) or [None])[0]
        return self.results.get((mid, cp))

    def register_metric(self, sheet: str, row: int, mid: str) -> None:
        spec = self.spec[mid]
        for r in self.by_metric.get(mid, []):
            self.metric_home.setdefault((mid, r.period), (sheet, row, self.metric_col(spec, r)))

    def metric_addr(self, from_sheet: str, mid: str, cp: str | None) -> str:
        r = self.find_result(mid, cp)
        if r is None or r.status not in _USABLE:
            raise _Unresolvable(f"metric:{mid}@{cp} holds no number")
        if (mid, r.period) not in self.metric_home:
            sheet = self.sheets[from_sheet]
            row = self.support_row(sheet)
            self.register_metric(from_sheet, row, mid)
            self.fill_metric_row(sheet, row, self.spec[mid].label, f"metric:{mid}", mid)
        return self.addr(from_sheet, self.metric_home[(mid, r.period)])

    def formula_for(self, sheet_name: str, spec: MetricSpec, r: MetricResult) -> str:
        def cell_of(ref: Ref) -> str:
            if ref.kind == "field":
                return self.field_addr(
                    sheet_name, ref.id, concrete_period(ref.period, r.period, self.newest_first)
                )
            if ref.kind == "metric":
                return self.metric_addr(
                    sheet_name, ref.id, concrete_period(ref.period, r.period, self.newest_first)
                )
            home = self.ensure_input(ref.kind, ref.id)
            if self.input_value.get((ref.kind, ref.id)) is None:
                raise _Unresolvable(f"{ref} has no value")
            return self.addr(sheet_name, home)

        for ref in refs(spec.node):  # resolve every reference before building any text
            cell_of(ref)
        formula = to_excel(spec.node, cell_of)
        if self.depends_on_bid(spec.id):
            formula = "=" + self.guard_bid(sheet_name, formula[1:])
        return formula

    def metric_cell(self, sheet: SheetModel, spec: MetricSpec, r: MetricResult, link: bool) -> Cell:
        if r.status in _USABLE:
            try:
                if link:
                    home = self.metric_home[(r.metric_id, r.period)]
                    formula = "=" + self.addr(sheet.name, home)
                else:
                    formula = self.formula_for(sheet.name, spec, r)
            except _Unresolvable as exc:
                return Cell(value=f"Not available – {exc}", tag="EXCEPTION", amber=True)
            assert r.result is not None
            return Cell(formula=formula, expected=r.result, unit=spec.unit, tag="CALCULATED",
                        amber=r.status == "REVIEW")  # fmt: skip
        if r.status == _MASKED_STATUS:
            return Cell(value=MASKED_TEXT, grey=True)
        return Cell(value=text_for(r), tag="EXCEPTION", amber=True)

    def fill_metric_row(self, sheet, row, label, ref, mid) -> None:
        sheet.put(row, 1, Cell(value=label))
        sheet.put(row, 2, Cell(value=ref))
        spec = self.spec[mid]
        rs = self.by_metric.get(mid, [])
        if not rs:
            sheet.put(row, 3, Cell(value="Not computed", tag="EXCEPTION", amber=True))
            sheet.put(row, self.status_col, Cell(value="NOT COMPUTED", tag="EXCEPTION", amber=True))
            return
        worst, notes = "OK", []
        order = {"OK": 0, _MASKED_STATUS: 0.5, "REVIEW": 1, "MISSING_INPUT": 2, "REFUSED": 3,
                 "BLOCKED": 4}  # fmt: skip
        for r in rs:
            home = self.metric_home[(mid, r.period)]
            link = home != (sheet.name, row, self.metric_col(spec, r))
            cell = self.metric_cell(sheet, spec, r, link)
            sheet.put(row, self.metric_col(spec, r), cell)
            if order[r.status] > order[worst]:
                worst = r.status
            if r.status not in ("OK", _MASKED_STATUS):
                notes.append(f"{r.period or 'value'}: {r.reason or r.display}")
        if worst == _MASKED_STATUS:
            sheet.put(row, self.status_col, Cell(value=worst, grey=True))
        else:
            sheet.put(row, self.status_col, Cell(
                value=worst, amber=worst != "OK", tag="EXCEPTION" if worst != "OK" else None))  # fmt: skip
        text = f"Formula: {spec.formula}"
        if notes:
            text += " | " + " | ".join(notes)
        sheet.put(row, self.source_col, Cell(value=text))

    # ---- rules --------------------------------------------------------------------------

    def fill_rule_row(self, sheet, row, label, ref, rid) -> None:
        sheet.put(row, 1, Cell(value=label))
        sheet.put(row, 2, Cell(value=ref))
        res = next((r for r in self.a.policy.results if r.rule_id == rid), None)
        if res is None:
            sheet.put(row, 3, Cell(value="Not evaluated", tag="EXCEPTION", amber=True))
            return
        rule = self.rules.get(rid)
        formula = None
        needs_review = False
        if (
            not self.masked  # a live test needs its threshold cell, which is DCM-only
            and res.status in ("PASS", "FAIL")
            and rule is not None
            and rule.comparator in (">=", ">", "<", "<=")
            and rule.measure is not None
            and rule.measure.startswith("metric.")
        ):
            mid = rule.measure.removeprefix("metric.")
            try:
                m = self.find_result(mid, None) if mid in self.spec else None
                if m is None or m.status not in _USABLE:
                    raise _Unresolvable(mid)
                measure = self.metric_addr(sheet.name, mid, None)
                thr_home = self.ensure_input("threshold", rid)
                thr = self.addr(sheet.name, thr_home)
                body = f'IF({measure}{rule.comparator}{thr},"PASS","FAIL")'
                formula = "=" + (
                    self.guard_bid(sheet.name, body) if self.depends_on_bid(mid) else body
                )
                needs_review = m.status == "REVIEW" or any(ln.status == "REVIEW" for ln in m.inputs)
            except _Unresolvable:
                formula = None
        if formula is not None:
            sheet.put(row, 3, Cell(formula=formula, expected=res.status, live_status=True,
                                   tag="EXCEPTION" if needs_review else "CALCULATED",
                                   amber=needs_review))  # fmt: skip
            sheet.put(row, self.status_col, Cell(
                value=f"LIVE \u2013 as analysed at bid {self.bid_text}: {res.status}",
                amber=res.status != "PASS", tag="EXCEPTION" if res.status != "PASS" else None))  # fmt: skip
        else:
            sheet.put(row, 3, Cell(value=res.status, tag="EXCEPTION" if res.status != "PASS" else "CALCULATED",
                                   amber=res.status != "PASS"))  # fmt: skip
            sheet.put(row, self.status_col, Cell(
                value=res.status, amber=res.status != "PASS", tag="EXCEPTION" if res.status != "PASS" else None))  # fmt: skip
        reasons = "; ".join(res.reasons)
        head = f"{res.title}: {res.comparator} {res.threshold}" if res.threshold else res.title
        text = head + (f" | {reasons}" if reasons else "")
        if formula is not None:
            text = f"As analysed at bid {self.bid_text}: {text}"
        sheet.put(row, self.source_col, Cell(value=text))

    # ---- row dispatch -------------------------------------------------------------------

    def plan_row(self, sheet: SheetModel, ref: str, row: int) -> None:
        kind, _, rest = ref.partition(":")
        if kind == "field":
            fid, _, per = rest.partition("@")
            periods = [per] if per else self.fact_periods(fid)
            if sheet.name == EXTRACTED:
                self.register_field(sheet.name, row, fid, periods)
        elif kind == "metric" and rest in self.spec:
            self.register_metric(sheet.name, row, rest)
        elif kind in ("cme", "proposal"):
            self.input_home.setdefault((kind, rest), (sheet.name, row, 3))

    def fill_row(self, sheet: SheetModel, label: str, ref: str, row: int) -> None:
        kind, _, rest = ref.partition(":")
        if kind == "field":
            fid, _, per = rest.partition("@")
            if per:
                periods = [per]
            else:
                periods = self.fact_periods(fid)
            if sheet.name != EXTRACTED:
                for p in periods:  # make sure each linked cell exists on Extracted Data
                    self.ensure_field(fid, p)
            self.fill_field_row(sheet, row, label, fid, ref, periods)
        elif kind == "metric" and rest == "policy_conclusion":
            rep = self.a.policy
            text = rep.conclusion + (" (provisional)" if rep.provisional else "")
            sheet.put(row, 1, Cell(value=label))
            sheet.put(row, 2, Cell(value=ref))
            sheet.put(row, 3, Cell(value=text, tag="CALCULATED" if rep.conclusion == "CLEAR" else "EXCEPTION",
                                   amber=rep.conclusion != "CLEAR", bold=True))  # fmt: skip
            sheet.put(row, self.status_col, Cell(value=rep.conclusion))
            if rep.reasons:
                sheet.put(row, self.source_col, Cell(value=" | ".join(rep.reasons)))
        elif kind == "metric" and rest in self.spec:
            self.fill_metric_row(sheet, row, label, ref, rest)
        elif kind == "metric":
            sheet.put(row, 1, Cell(value=label))
            sheet.put(row, 2, Cell(value=ref))
            sheet.put(row, 3, Cell(value="Not computed", tag="EXCEPTION", amber=True))
        elif kind in ("cme", "proposal"):
            self.fill_input(sheet, row, label, ref, kind, rest)
        elif kind == "rule":
            self.fill_rule_row(sheet, row, label, ref, rest)
        else:  # text: a heading or fixed text
            sheet.put(row, 1, Cell(value=label, bold=True))
            sheet.put(row, 3, Cell(value=rest))

    # ---- exceptions and sources -----------------------------------------------------------

    def fill_exceptions(self, sheet: SheetModel) -> None:
        def table(title: str, header: list[str], rows: list[list[object]]) -> None:
            sheet.put(self.new_row(sheet), 1, Cell(value=title, bold=True))
            r = self.new_row(sheet)
            for i, h in enumerate(header, 1):
                sheet.put(r, i, Cell(value=h, bold=True))
            for vals in rows:
                r = self.new_row(sheet)
                for i, v in enumerate(vals, 1):
                    sheet.put(r, i, Cell(value=v))
            sheet.next_row += 1

        table(
            "Exception list",
            ["Category", "Severity", "Hard block", "Entity", "Period", "Message"],
            [
                [e.category, e.severity, "yes" if e.hard_block else "no",
                 f"{e.entity_type}:{e.entity_id}", e.period or "", e.message]
                for _, e in self.a.exceptions
            ],
        )  # fmt: skip
        reg = []
        for f in self.a.facts:
            if f.document_id is None or f.page_no is None:
                continue
            doc = self.lk.doc_files.get(f.document_id, f"doc {f.document_id}")
            reg.append([doc, self.lk.doc_labels.get(f.document_id, ""), f.page_no, f.field_id,
                        f.period or "", _cap(f.quote or "")])  # fmt: skip
        table("Source register",
              ["Document", "Doc type", "Page", "Field", "Period", "Quote"], reg)  # fmt: skip

    # ---- run ------------------------------------------------------------------------------

    def build(self) -> WorkingModel:
        tabs = {t.name: t for t in self.map.working_tabs}
        plan: dict[str, list[tuple[str, str, int]]] = {}
        for name, tab in tabs.items():  # pass 1: give every map row its row number and home
            sheet = self.sheets[name]
            plan[name] = []
            if name == EXCEPTIONS:
                continue
            for r in tab.rows:
                row = self.new_row(sheet)
                plan[name].append((r.label, r.ref, row))
                self.plan_row(sheet, r.ref, row)
        for name, rows in plan.items():  # pass 2: contents
            sheet = self.sheets[name]
            if name == EXCEPTIONS:
                self.fill_exceptions(sheet)
                continue
            for label, ref, row in rows:
                self.fill_row(sheet, label, ref, row)
        return WorkingModel(list(self.sheets.values()), self.ordered, self.synthetic)


def build_working(
    analysis: LoadedAnalysis,
    output_map: OutputMap,
    metric_specs: list[MetricSpec],
    periods: list[str],
    *,
    synthetic: bool,
    rules: PolicyRuleSet | None = None,
    lookups: Lookups | None = None,
    masked: bool = False,
) -> WorkingModel:
    """Lay the Working out. `periods` is newest first (as `case_periods`); columns run oldest to
    newest. `rules` (the policy rule set) lets rule rows be live IF formulas; `lookups` names the
    documents and extractors behind each fact (see `load_lookups`). `masked` builds the
    internal-tier Working from a masked analysis (`access.mask_analysis`): CME, bid and
    threshold inputs show `MASKED_TEXT` and hold no number, so no threshold cell exists."""
    return _Builder(
        analysis, output_map, metric_specs, periods, rules, lookups or Lookups(), synthetic,
        masked,
    ).build()


# ---- writing ----------------------------------------------------------------------------------


def _fill(hex_: str) -> PatternFill:
    return PatternFill("solid", start_color=hex_, end_color=hex_)


def write_working(model: WorkingModel, path: Path | str) -> dict[str, Expected]:
    """Write the workbook; return the expected value of every formula cell ("Sheet!C5")."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    expected: dict[str, Expected] = {}
    n = len(model.periods)
    header = ["Item", "Ref", "Value", *model.periods, "Status", "Source"]
    for sm in model.sheets:
        ws = wb.create_sheet(sm.name)
        if model.synthetic:
            ws.cell(1, 1, BANNER).font = Font(bold=True, color=TAG_COLOURS["EXCEPTION"])
        ws.cell(2, 1, sm.name).font = Font(bold=True, size=14)
        for i, h in enumerate(header, 1):
            if sm.name == EXCEPTIONS:
                break  # its tables carry their own headers
            c = ws.cell(3, i, h)
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = _fill(HEADER_FILL)
        for (row, col), cell in sm.cells.items():
            wc = ws.cell(row, col)
            if cell.formula is not None:
                wc.value = cell.formula
                assert cell.expected is not None
                expected[f"{sm.name}!{get_column_letter(col)}{row}"] = cell.expected
            elif isinstance(cell.value, Decimal):
                wc.value = float(cell.value)
            else:
                wc.value = cell.value
                if isinstance(cell.value, str) and cell.value[:1] in ("=", "+", "-", "@"):
                    wc.data_type = "s"  # text that looks like a formula is never one
            if cell.unit is not None and (
                cell.formula is not None or isinstance(cell.value, Decimal)
            ):
                wc.number_format = number_format(cell.unit)
            colour = TAG_COLOURS.get(cell.tag) if cell.tag else None
            if cell.grey:
                colour = NOT_APPLICABLE_COLOUR
            if colour or cell.bold:
                wc.font = Font(color=colour, bold=cell.bold)
            if cell.amber:
                wc.fill = _fill(EXCEPTION_FILL)
                wc.font = Font(color=TAG_COLOURS["EXCEPTION"], bold=cell.bold)
            elif cell.input:
                wc.fill = _fill(INPUT_FILL)
            if cell.comment:
                wc.comment = Comment(cell.comment, "Saakshya")
            if cell.bid_validation:
                dv = DataValidation(type="decimal", operator="greaterThan", formula1="0",
                                    allow_blank=False, showErrorMessage=True,
                                    errorTitle="Bid", error="Enter a bid above zero (INR crore).")  # fmt: skip
                ws.add_data_validation(dv)
                dv.add(wc)
            if cell.live_status:
                ws.conditional_formatting.add(
                    f"{get_column_letter(col)}{row}",
                    CellIsRule(operator="equal", formula=['"FAIL"'], fill=_fill(EXCEPTION_FILL)),
                )
            if isinstance(wc.value, str) and col in (1, 2, 4 + n + 1) and len(wc.value) > 60:
                wc.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A4"
        ws.column_dimensions["A"].width = 46
        ws.column_dimensions["B"].width = 38
        ws.column_dimensions["C"].width = 18
        for i in range(n):
            ws.column_dimensions[get_column_letter(4 + i)].width = 16
        ws.column_dimensions[get_column_letter(4 + n)].width = 24
        ws.column_dimensions[get_column_letter(5 + n)].width = 70
    wb.save(path)
    return expected
