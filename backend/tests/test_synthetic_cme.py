import subprocess
import sys
import time
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "make_synthetic_cme.py"
HEADER_ROW = 2  # row 1 is the watermark on every sheet
WATERMARK = "SYNTHETIC – FOR PROTOTYPE"
DEFENCE = "Defence & Aerospace Electronics"


def _dec(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _generate(out: Path) -> openpyxl.Workbook:
    subprocess.run([sys.executable, str(SCRIPT), "--out", str(out)], check=True, cwd=REPO_ROOT)
    return openpyxl.load_workbook(out)


def _holdings(wb) -> list[dict]:
    rows = list(wb["Holdings"].iter_rows(min_row=HEADER_ROW, values_only=True))
    header = list(rows[0])
    assert header == [
        "Issuer", "Group", "Industry", "Instrument", "Acquisition Date", "Shares", "Cost (INR crore)",
    ]
    return [dict(zip(header, r, strict=True)) for r in rows[1:] if r[0] is not None]


def test_cme_totals_reconcile(tmp_path):
    wb = _generate(tmp_path / "cme.xlsx")
    rows = _holdings(wb)

    assert [r["Issuer"] for r in rows] == [f"Issuer {i:02d}" for i in range(1, 19)]
    assert not any("tonbo" in str(r["Issuer"]).lower() for r in rows)
    assert len({r["Industry"] for r in rows}) >= 3
    assert len({r["Group"] for r in rows}) >= 3

    assert sum(_dec(r["Cost (INR crore)"]) for r in rows) == Decimal("742.00")
    assert sum(_dec(r["Cost (INR crore)"]) for r in rows if r["Industry"] == DEFENCE) == Decimal("38.00")

    lo, hi = date(2026, 4, 1), date(2026, 9, 30)

    def acq(r) -> date:
        v = r["Acquisition Date"]
        assert isinstance(v, datetime)  # real date cells
        return v.date()

    ipo = [r for r in rows if r["Instrument"] == "Equity – IPO"]
    in_window = [r for r in ipo if lo <= acq(r) <= hi]
    assert sum(_dec(r["Cost (INR crore)"]) for r in in_window) == Decimal("212.00")
    # the filter is genuinely exercised
    assert len(in_window) < len(ipo)
    assert any(r["Instrument"] != "Equity – IPO" and lo <= acq(r) <= hi for r in rows)
    assert sum(_dec(r["Cost (INR crore)"]) for r in ipo) != Decimal("212.00")

    limits = {r[1]: r for r in wb["Limits"].iter_rows(min_row=HEADER_ROW + 1, values_only=True)}
    assert set(limits) == {"IP/EQ/4.4.2", "IP/EQ/4.4.3", "IP/EQ/4.4.1"}
    assert wb["Limits"].cell(HEADER_ROW, 1).value == "Limit"
    assert limits["IP/EQ/4.4.2"][0] == "Annual IPO investments FY2027 YTD"
    assert (_dec(limits["IP/EQ/4.4.2"][2]), _dec(limits["IP/EQ/4.4.2"][3])) == (Decimal("300.00"), Decimal("212.00"))
    assert (_dec(limits["IP/EQ/4.4.3"][2]), _dec(limits["IP/EQ/4.4.3"][3])) == (Decimal("1000.00"), Decimal("742.00"))
    assert limits["IP/EQ/4.4.1"][0] == "Single issuer (Tonbo)"
    assert (_dec(limits["IP/EQ/4.4.1"][2]), _dec(limits["IP/EQ/4.4.1"][3])) == (Decimal("25.00"), Decimal("0.00"))

    for name in ("Holdings", "Limits", "About"):
        assert wb[name]["A1"].value == WATERMARK, name

    about = " ".join(str(c.value) for row in wb["About"].iter_rows() for c in row if c.value)
    assert "SYNTHETIC – FOR PROTOTYPE" in about
    assert "As on 30-Sep-2026" in about
    assert "Confidentiality: Confidential" in about


def test_cme_output_is_deterministic(tmp_path):
    a, b = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    _generate(a)
    start = int(time.time())
    while int(time.time()) == start:  # ensure the wall-clock second changes between runs
        time.sleep(0.05)
    _generate(b)
    assert a.read_bytes() == b.read_bytes()
    with zipfile.ZipFile(a) as z:
        core = z.read("docProps/core.xml").decode()
    assert "2026-09-30T00:00:00Z" in core


def test_cme_issuer_label_changes_only_the_single_issuer_row(tmp_path):
    base, other = tmp_path / "t.xlsx", tmp_path / "g.xlsx"
    _generate(base)
    subprocess.run(
        [sys.executable, str(SCRIPT), "--issuer-label", "Govindah", "--out", str(other)],
        check=True, cwd=REPO_ROOT,
    )  # fmt: skip
    a, b = openpyxl.load_workbook(base), openpyxl.load_workbook(other)
    rows_a = list(a["Limits"].iter_rows(values_only=True))
    rows_b = list(b["Limits"].iter_rows(values_only=True))
    diff = [(x, y) for x, y in zip(rows_a, rows_b, strict=True) if x != y]
    assert diff == [(("Single issuer (Tonbo)", "IP/EQ/4.4.1", 25, 0),
                     ("Single issuer (Govindah)", "IP/EQ/4.4.1", 25, 0))]  # fmt: skip
    assert _holdings(a) == _holdings(b)
    assert b["Limits"]["A1"].value == WATERMARK


def test_cme_issuer_label_rejects_odd_names(tmp_path):
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "--issuer-label", "<script>", "--out", str(tmp_path / "x.xlsx")],
        check=False, cwd=REPO_ROOT, capture_output=True,
    )  # fmt: skip
    assert r.returncode == 2
    assert not (tmp_path / "x.xlsx").exists()
