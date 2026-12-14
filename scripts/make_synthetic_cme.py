"""Generate the fictional Capital Market Exposure (CME) summary workbook used as a prototype input.

All numbers are fixed (no randomness). Costs are written as numeric cells with format 0.00.
"""

import argparse
import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import openpyxl

WATERMARK = "SYNTHETIC – FOR PROTOTYPE"
FIXED_TS = datetime(2026, 9, 30, 0, 0, 0)
IPO = "Equity – IPO"
SEC = "Equity – Secondary"
DEF = "Defence & Aerospace Electronics"

HOLDINGS_HEADER = ["Issuer", "Group", "Industry", "Instrument", "Acquisition Date", "Shares", "Cost (INR crore)"]

# (group, industry, instrument, acquisition date, shares, cost INR crore)
_ROWS = [
    ("Group A", DEF, IPO, date(2026, 5, 12), 1_400_000, "14.00"),
    ("Group B", DEF, SEC, date(2026, 6, 20), 900_000, "9.00"),
    ("Group A", DEF, IPO, date(2025, 11, 18), 1_500_000, "15.00"),  # FY2026: outside Apr-Sep 2026
    ("Group C", "Financial Services", IPO, date(2026, 4, 3), 2_000_000, "40.00"),
    ("Group D", "Healthcare", IPO, date(2026, 6, 8), 1_750_000, "35.00"),
    ("Group E", "Information Technology", IPO, date(2026, 7, 15), 1_500_000, "30.00"),
    ("Group F", "Energy", IPO, date(2026, 8, 22), 1_400_000, "28.00"),
    ("Group B", "Information Technology", IPO, date(2026, 9, 30), 1_250_000, "25.00"),
    ("Group C", "Consumer", IPO, date(2026, 4, 1), 2_000_000, "40.00"),
    ("Group D", "Healthcare", IPO, date(2026, 3, 25), 1_000_000, "20.00"),  # FY2026
    ("Group F", "Energy", IPO, date(2025, 12, 10), 900_000, "18.00"),  # FY2026
    ("Group E", "Financial Services", SEC, date(2026, 5, 5), 1_500_000, "30.00"),
    ("Group A", "Consumer", SEC, date(2026, 8, 11), 1_250_000, "25.00"),
    ("Group B", "Information Technology", SEC, date(2025, 8, 14), 6_000_000, "120.00"),
    ("Group C", "Financial Services", SEC, date(2025, 2, 10), 5_500_000, "110.00"),
    ("Group D", "Consumer", SEC, date(2024, 12, 5), 4_500_000, "90.00"),
    ("Group F", "Energy", SEC, date(2026, 2, 17), 2_650_000, "53.00"),
    ("Group E", "Healthcare", SEC, date(2025, 6, 30), 2_000_000, "40.00"),
]

DEFAULT_ISSUER_LABEL = "Tonbo"


def limits(issuer_label: str = DEFAULT_ISSUER_LABEL) -> list[tuple[str, str, str, str]]:
    """The Limits rows; only the single-issuer row names the issuer under review (0 utilised)."""
    return [
        ("Annual IPO investments FY2027 YTD", "IP/EQ/4.4.2", "300.00", "212.00"),
        ("Overall equity CME", "IP/EQ/4.4.3", "1000.00", "742.00"),
        (f"Single issuer ({issuer_label})", "IP/EQ/4.4.1", "25.00", "0.00"),
    ]


def _money(cell, text: str) -> None:
    cell.value = Decimal(text)
    cell.number_format = "0.00"


def build(issuer_label: str = DEFAULT_ISSUER_LABEL) -> openpyxl.Workbook:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Holdings"
    ws.append([WATERMARK])  # row 1: watermark; row 2: header (same on Holdings and Limits)
    ws.append(HOLDINGS_HEADER)
    for i, (group, industry, instrument, acquired, shares, cost) in enumerate(_ROWS, start=1):
        ws.append([f"Issuer {i:02d}", group, industry, instrument, acquired, shares, None])
        row = ws.max_row
        ws.cell(row, 5).number_format = "yyyy-mm-dd"
        _money(ws.cell(row, 7), cost)

    lim = wb.create_sheet("Limits")
    lim.append([WATERMARK])
    lim.append(["Limit", "Clause", "Limit INR crore", "Utilised INR crore"])
    for name, clause, limit, used in limits(issuer_label):
        lim.append([name, clause, None, None])
        _money(lim.cell(lim.max_row, 3), limit)
        _money(lim.cell(lim.max_row, 4), used)

    about = wb.create_sheet("About")
    for line in (WATERMARK, "As on 30-Sep-2026", "Confidentiality: Confidential"):
        about.append([line])

    wb.properties.creator = "Saakshya synthetic generator"
    wb.properties.created = FIXED_TS
    wb.properties.modified = FIXED_TS
    return wb


def save_deterministic(wb: openpyxl.Workbook, out: Path) -> None:
    """Save, then rewrite the zip so core.xml timestamps and zip entry dates are fixed."""
    buf = io.BytesIO()
    wb.save(buf)
    stamp = FIXED_TS.strftime("%Y-%m-%dT%H:%M:%SZ")
    with zipfile.ZipFile(buf) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "docProps/core.xml":
                text = data.decode("utf-8")
                text = re.sub(r"(<dcterms:(created|modified)[^>]*>)[^<]*", rf"\g<1>{stamp}", text)
                data = text.encode("utf-8")
            info = zipfile.ZipInfo(name, date_time=(2026, 9, 30, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            dst.writestr(info, data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--issuer-label",
        default=DEFAULT_ISSUER_LABEL,
        help="short issuer name for the 'Single issuer (<label>)' Limits row",
    )
    args = parser.parse_args()
    label = args.issuer_label.strip()
    if not label or not all(c.isalnum() or c in " .&-" for c in label):
        parser.error("--issuer-label must be a short name (letters, digits, space . & -)")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    save_deterministic(build(label), args.out)


if __name__ == "__main__":
    main()
