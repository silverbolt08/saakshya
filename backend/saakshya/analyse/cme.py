"""Reader for the bank's current-market-exposure (CME) workbook.

The workbook is synthetic. Row 1 of every sheet is the watermark and the header is on row 2.
Only the figures the policy engine needs are read: industry exposure from the Holdings sheet,
and the annual, overall and single-issuer utilisation and limits from the Limits sheet. Nothing
here writes to the workbook.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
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


REQUIRED = {
    "Holdings": ("Issuer", "Industry", "Cost (INR crore)"),
    "Limits": ("Limit", "Clause", "Limit INR crore", "Utilised INR crore"),
}
_LABEL_RE = re.compile(r"\(([^)]*)\)")


_SYNONYMS = {"ltd": "limited", "pvt": "private"}


def _tokens(name: str) -> list[str]:
    words = re.sub(r"[^0-9a-z]+", " ", str(name).casefold()).split()
    return [_SYNONYMS.get(w, w) for w in words]


def _contains(tokens: list[str], part: list[str]) -> bool:
    n = len(part)
    return n > 0 and any(tokens[i : i + n] == part for i in range(len(tokens) - n + 1))


def _dec(v) -> Decimal | None:
    """A cell as a Decimal; blank, a formula without a cached value, or text gives None."""
    if v is None or isinstance(v, bool):
        return None
    try:
        d = Decimal(str(v).strip())
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def _rows(ws):
    """(sheet row number, header-keyed dict) for each non-blank row under the row-2 header."""
    header = next(ws.iter_rows(min_row=HEADER_ROW, max_row=HEADER_ROW, values_only=True), ())
    need = REQUIRED.get(ws.title, ())
    missing = [h for h in need if h not in header]
    if missing:
        raise ValueError(f"CME sheet {ws.title}: missing header(s) {', '.join(missing)} on row 2")
    out = []
    for n, row in enumerate(ws.iter_rows(min_row=HEADER_ROW + 1, values_only=True), HEADER_ROW + 1):
        if all(c is None or str(c).strip() == "" for c in row):
            continue
        out.append((n, dict(zip(header, row, strict=False))))
    return out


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
        holdings = _rows(wb["Holdings"])
        limits_rows = _rows(wb["Limits"])
    finally:
        wb.close()

    sources: dict[str, str] = {}
    limits: dict[str, Decimal] = {}
    util: dict[str, Decimal | None] = {}
    seen: set[str] = set()
    issuer_row: int | None = None
    label = issuer_label.strip().casefold()
    for n, r in limits_rows:
        clause = str(r.get("Clause") or "").strip()
        if clause:
            if clause in seen:
                raise ValueError(f"CME Limits sheet: clause {clause} appears more than once")
            seen.add(clause)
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
        elif clause == "IP/EQ/4.4.1":
            m = _LABEL_RE.search(str(r.get("Limit") or ""))
            if label and m and m.group(1).strip().casefold() == label:
                util["issuer_utilised"] = used
                issuer_row = n
                sources["issuer_utilised"] = f"CME summary, Limits row {n}"

    # A matching row whose cost is blank or not a number makes the total unknown, never zero.
    ind = [
        (n, _dec(r.get("Cost (INR crore)")))
        for n, r in holdings
        if str(r.get("Industry") or "").strip() == bank_industry
    ]
    industry = None
    if ind and all(c is not None for _, c in ind):
        industry = sum((c for _, c in ind if c is not None), Decimal(0))
        sources["industry_exposure_existing"] = (
            f"CME summary, Holdings rows {ind[0][0]}-{ind[-1][0]} (industry {bank_industry})"
        )

    label_tokens = _tokens(issuer_label)
    held: list[tuple[int, Decimal | None]] = []
    possible: list[str] = []
    for n, r in holdings:
        toks = _tokens(r.get("Issuer") or "")
        if label_tokens and toks == label_tokens:
            held.append((n, _dec(r.get("Cost (INR crore)"))))
        elif _contains(toks, label_tokens[:2]):
            possible.append(str(r.get("Issuer")).strip())
    # The existing holding is known only when the Limits sheet has a utilisation figure for this
    # issuer: no Holdings row plus a Limits row showing zero confirms "no holding". A Holdings
    # row that merely resembles the issuer leaves it unconfirmed for a person to look at.
    confirmed = (
        issuer_row is not None
        and util.get("issuer_utilised") is not None
        and all(c is not None for _, c in held)
        and not possible
    )
    existing = sum((c for _, c in held if c is not None), Decimal(0)) if confirmed else None
    if possible:
        sources["issuer_existing_holding"] = f"possible issuer holding: {', '.join(possible)}"
    elif confirmed:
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
