"""Recalculate a written Working with pycel and compare every formula cell with what the
engine computed, so an analyst's Excel shows the same numbers as the deterministic engine."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from pycel import ExcelCompiler

Expected = Decimal | str


@dataclass
class RecalcReport:
    checked: int = 0
    mismatches: list[tuple[str, str, str]] = field(default_factory=list)  # cell, expected, got


def quote_address(address: str) -> str:
    """'Financial Analysis!D5' -> "'Financial Analysis'!D5" (pycel wants quoted sheet names)."""
    sheet, _, cell = address.rpartition("!")
    return f"'{sheet}'!{cell}"


def verify_recalc(
    path: Path | str, expected: dict[str, Expected], *, rel_tol: float = 1e-9
) -> RecalcReport:
    """Evaluate each cell of `expected` ("Sheet!C5" -> Decimal | str) from its formula. Numbers
    must agree within `rel_tol` (relative, 1e-9 absolute near zero); text must be equal."""
    xl = ExcelCompiler(filename=str(path))
    report = RecalcReport()
    for address, want in expected.items():
        report.checked += 1
        try:
            got = xl.evaluate(quote_address(address))
        except Exception as exc:  # noqa: BLE001 - any failure to evaluate is a mismatch
            report.mismatches.append((address, str(want), f"error: {exc}"))
            continue
        if isinstance(want, Decimal):
            ok = (
                isinstance(got, int | float | Decimal)
                and not isinstance(got, bool)
                and math.isclose(float(want), float(got), rel_tol=rel_tol, abs_tol=1e-9)
            )
        else:
            ok = isinstance(got, str) and got == want
        if not ok:
            report.mismatches.append((address, str(want), str(got)))
    return report
