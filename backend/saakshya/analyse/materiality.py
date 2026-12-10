"""When do two evidenced values for one (field, period) count as the same?

Numbers are canonical decimal strings. The default for money, per-share, percent and ratio
fields is "rounding": they agree when they differ by at most half a unit in the last decimal
place of the less precise one. Counts, shares and dates must be equal; text uses
`same_text_value`. A field may override with `{abs: "<d>"}` or `{rel_pct: "<d>"}`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

from saakshya.domain import Unit
from saakshya.groundtruth import same_text_value

_MODES = {"rounding", "exact", "same_text"}


@dataclass(frozen=True)
class Materiality:
    defaults: dict[str, str] = field(default_factory=dict)
    fields: dict[str, dict[str, str]] = field(default_factory=dict)


DEFAULT_MATERIALITY = Materiality(
    defaults={"INR_crore": "rounding", "INR_per_share": "rounding", "percent": "rounding",
              "ratio": "rounding", "shares": "exact", "count": "exact", "date": "exact",
              "text": "same_text"}
)  # fmt: skip


def load_materiality(path: Path) -> Materiality:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    defaults = {str(k): str(v) for k, v in (raw.get("defaults") or {}).items()}
    for unit, mode in defaults.items():
        if mode not in _MODES:
            raise ValueError(f"materiality: unknown mode {mode!r} for {unit}")
    units = {u.value for u in Unit}
    if set(defaults) - units:
        raise ValueError(f"materiality: unknown units {sorted(set(defaults) - units)}")
    fields = {}
    for fid, rule in (raw.get("fields") or {}).items():
        if set(rule) not in ({"abs"}, {"rel_pct"}):
            raise ValueError(f"materiality: {fid} needs exactly one of abs / rel_pct")
        Decimal(str(next(iter(rule.values()))))  # must parse
        fields[str(fid)] = {k: str(v) for k, v in rule.items()}
    return Materiality(defaults, fields)


def values_agree(a: str, b: str, unit: Unit, field_id: str, materiality: Materiality) -> bool:
    if unit is Unit.text:
        return same_text_value(a, b)
    if unit is Unit.date:
        return a.strip() == b.strip()
    try:
        da, db = Decimal(a), Decimal(b)
    except InvalidOperation:
        return a == b
    da, db = Decimal(format(da, "f")), Decimal(format(db, "f"))  # no E-notation precision
    diff = abs(da - db)
    override = materiality.fields.get(field_id)
    if override:
        if "abs" in override:
            return diff <= Decimal(override["abs"])
        return diff <= Decimal(override["rel_pct"]) / 100 * max(abs(da), abs(db))
    if materiality.defaults.get(unit.value, "exact") != "rounding":
        return da == db
    ea, eb = da.as_tuple().exponent, db.as_tuple().exponent
    # The less precise one sets the tolerance. Canonical values drop trailing zeros ("100.00"
    # is stored "100"), so an integer beside a decimal is ambiguous: use the more precise one.
    exp = min(ea, eb) if (ea >= 0) != (eb >= 0) else max(ea, eb)
    return diff <= Decimal(5).scaleb(exp - 1)
