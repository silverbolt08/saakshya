"""Generate the fictional Capital Market Exposure (CME) summary workbook used as a prototype input.

All numbers are fixed (no randomness). Costs are written as numeric cells with format 0.00.
"""

import argparse
from datetime import date, datetime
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

LIMITS = [
    ("Annual IPO investments FY2027 YTD", "IP/EQ/4.4.2", "300.00", "212.00"),
    ("Overall equity CME", "IP/EQ/4.4.3", "1000.00", "742.00"),
    ("Single issuer (Tonbo)", "IP/EQ/4.4.1", "25.00", "0.00"),
]


def _money(cell, text: str) -> None:
    cell.value = float(text)
    cell.number_format = "0.00"


def build() -> openpyxl.Workbook:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Holdings"
    ws.append(HOLDINGS_HEADER)
    for i, (group, industry, instrument, acquired, shares, cost) in enumerate(_ROWS, start=1):
        ws.append([f"Issuer {i:02d}", group, industry, instrument, acquired, shares, None])
        row = ws.max_row
        ws.cell(row, 5).number_format = "yyyy-mm-dd"
        _money(ws.cell(row, 7), cost)

    lim = wb.create_sheet("Limits")
    lim.append(["Limit", "Clause", "Limit INR crore", "Utilised INR crore"])
    for name, clause, limit, used in LIMITS:
        lim.append([name, clause, None, None])
        _money(lim.cell(lim.max_row, 3), limit)
        _money(lim.cell(lim.max_row, 4), used)

    about = wb.create_sheet("About")
    for line in ("As on 30-Sep-2026", WATERMARK, "Confidentiality: Confidential"):
        about.append([line])

    wb.properties.creator = "Pramaan synthetic generator"
    wb.properties.created = FIXED_TS
    wb.properties.modified = FIXED_TS
    return wb


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    build().save(args.out)


if __name__ == "__main__":
    main()
