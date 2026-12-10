"""Reader for the bank's current-market-exposure (CME) workbook.

The workbook is synthetic. Row 1 of every sheet is the watermark and the header is on row 2.
Only the figures the policy engine needs are read: industry exposure from the Holdings sheet,
and the annual, overall and single-issuer utilisation and limits from the Limits sheet. Nothing
here writes to the workbook.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import openpyxl

HEADER_ROW = 2
_ASON_RE = re.compile(r"as on\s+(\d{1,2}-[A-Za-z]{3}-\d{4})", re.IGNORECASE)


@dataclass(frozen=True)
class CmeInputs:
    as_on: date
    issuer_existing_holding: Decimal | None = None
    issuer_utilised: Decimal | None = None
    industry_exposure_existing: Decimal | None = None
    annual_ipo_utilised: Decimal | None = None
    equity_cme_utilised: Decimal | None = None
    limits: dict[str, Decimal] = field(default_factory=dict)  # keyed by clause
    confirmed: dict[str, bool] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)


def _dec(v) -> Decimal | None:
    if v is None or v == "":
        return None
    return Decimal(str(v))


def _rows(ws):
    """(sheet row number, header-keyed dict) for each data row under the row-2 header."""
    header = [
        c for c in next(ws.iter_rows(min_row=HEADER_ROW, max_row=HEADER_ROW, values_only=True))
    ]
    for n, row in enumerate(ws.iter_rows(min_row=HEADER_ROW + 1, values_only=True), HEADER_ROW + 1):
        if row[0] is None:
            continue
        yield n, dict(zip(header, row, strict=False))


def read_cme(path: Path | str, *, issuer_label: str, bank_industry: str) -> CmeInputs:
    wb = openpyxl.load_workbook(path, data_only=True)
    try:
        as_on = None
        for row in wb["About"].iter_rows(values_only=True):
            m = _ASON_RE.search(str(row[0] or ""))
            if m:
                as_on = datetime.strptime(m.group(1), "%d-%b-%Y").date()
        if as_on is None:
            raise ValueError(f"{path}: no 'As on <date>' line on the About sheet")

        holdings = list(_rows(wb["Holdings"]))
        limits_rows = list(_rows(wb["Limits"]))
    finally:
        wb.close()

    sources: dict[str, str] = {}
    limits: dict[str, Decimal] = {}
    util: dict[str, Decimal | None] = {}
    issuer_row: int | None = None
    label = issuer_label.casefold()
    for n, r in limits_rows:
        clause = str(r.get("Clause") or "")
        lim = _dec(r.get("Limit INR crore"))
        if lim is not None and clause:
            limits[clause] = lim
        used = _dec(r.get("Utilised INR crore"))
        if clause == "IP/EQ/4.4.2":
            util["annual_ipo_utilised"] = used
            sources["annual_ipo_utilised"] = f"CME summary, Limits row {n}"
        elif clause == "IP/EQ/4.4.3":
            util["equity_cme_utilised"] = used
            sources["equity_cme_utilised"] = f"CME summary, Limits row {n}"
        elif clause == "IP/EQ/4.4.1" and label and label in str(r.get("Limit") or "").casefold():
            util["issuer_utilised"] = used
            issuer_row = n
            sources["issuer_utilised"] = f"CME summary, Limits row {n}"

    industry_rows = [
        (n, _dec(r.get("Cost (INR crore)")) or Decimal(0))
        for n, r in holdings
        if str(r.get("Industry") or "").strip() == bank_industry
    ]
    industry = sum((c for _, c in industry_rows), Decimal(0)) if industry_rows else None
    if industry_rows:
        sources["industry_exposure_existing"] = (
            f"CME summary, Holdings rows {industry_rows[0][0]}-{industry_rows[-1][0]}"
            f" (industry {bank_industry})"
        )

    held = [
        (n, _dec(r.get("Cost (INR crore)")) or Decimal(0))
        for n, r in holdings
        if label and label in str(r.get("Issuer") or "").casefold()
    ]
    # The existing holding is known only when the Limits sheet has a row for this issuer: no
    # Holdings row for it plus a Limits row showing zero utilisation confirms "no holding".
    confirmed = issuer_row is not None
    existing = sum((c for _, c in held), Decimal(0)) if confirmed else None
    if confirmed:
        sources["issuer_existing_holding"] = (
            f"CME summary, Holdings rows {held[0][0]}-{held[-1][0]}"
            if held
            else f"CME summary, Holdings (no row for {issuer_label}) and Limits row {issuer_row}"
        )

    return CmeInputs(
        as_on=as_on,
        issuer_existing_holding=existing,
        issuer_utilised=util.get("issuer_utilised"),
        industry_exposure_existing=industry,
        annual_ipo_utilised=util.get("annual_ipo_utilised"),
        equity_cme_utilised=util.get("equity_cme_utilised"),
        limits=limits,
        confirmed={"issuer_existing_holding": confirmed},
        sources=sources,
    )


def cme_values(c: CmeInputs) -> dict[str, Decimal]:
    """The values the metrics may use. Absent means unknown, never zero: an issuer holding that
    the Limits sheet does not confirm is left out so the dependent metrics report it missing."""
    out: dict[str, Decimal] = {}
    for key in (
        "industry_exposure_existing",
        "annual_ipo_utilised",
        "equity_cme_utilised",
        "issuer_utilised",
    ):
        v = getattr(c, key)
        if v is not None:
            out[key] = v
    if c.confirmed.get("issuer_existing_holding") and c.issuer_existing_holding is not None:
        out["issuer_existing_holding"] = c.issuer_existing_holding
    return out
