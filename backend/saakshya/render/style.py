"""One palette and number format set shared by every writer (Working, IC note, reports)."""

from __future__ import annotations

from typing import Literal

from saakshya.analyse.metrics import DOC_LABELS
from saakshya.domain import Unit

Tag = Literal["EXTRACTED", "CALCULATED", "AI_NARRATIVE", "EXCEPTION"]

# Font colours (hex, no #). EXCEPTION is amber text on EXCEPTION_FILL.
TAG_COLOURS: dict[Tag, str] = {
    "EXTRACTED": "2F5EA8",
    "CALCULATED": "2E7D32",
    "AI_NARRATIVE": "6A3FA0",
    "EXCEPTION": "8A5A00",
}
NOT_APPLICABLE_COLOUR = "808080"  # grey text: a field that does not exist for this offer
EXCEPTION_FILL = "FFE8B0"
INPUT_FILL = "DDEBF7"  # a cell the analyst may edit (bid, policy thresholds, CME inputs)
HEADER_FILL = "1F3864"
BANNER = "SYNTHETIC \u2013 FOR PROTOTYPE \u2013 contains fictional bank data"

_FORMATS: dict[Unit, str] = {
    Unit.INR_crore: "#,##0.00",
    Unit.INR_per_share: "#,##0.00",
    Unit.shares: "#,##0",
    Unit.percent: '0.00"%"',
    Unit.ratio: "0.00",
    Unit.count: "#,##0",
    Unit.date: "@",
    Unit.text: "@",
}


def number_format(unit: Unit) -> str:
    """Excel number format for a unit; display rounding only, the stored number is exact."""
    return _FORMATS[unit]


def doc_label(doc) -> str:
    """The citation label of a document: RHP, Anchor filing, NSE filing, ... (by doc_type)."""
    dt = getattr(doc, "doc_type", doc)
    key = getattr(dt, "value", dt)
    return DOC_LABELS.get(key, str(key))
