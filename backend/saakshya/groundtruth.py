"""Hand-verified answer key the eval harness scores extraction against."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from saakshya.domain import DocType, Unit
from saakshya.verify.gates import Scale, normalise_text

_NUMERIC_UNITS = {
    Unit.INR_crore,
    Unit.INR_per_share,
    Unit.shares,
    Unit.percent,
    Unit.ratio,
    Unit.count,
}
_DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class GroundTruthEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_id: str = Field(pattern=r"^[a-z]+\.[a-z0-9_]+$")
    value: str | None = None
    unit: Unit
    period: str | None = Field(default=None, pattern=r"^(FY\d{4}|Q[1-4]FY\d{4})$")
    doc_type: DocType
    scale: Scale = "none"  # the scale the number is written in inside the quote
    doc_path: str | None = None  # relative to the case dir; needed when doc_type is a glob
    page: int | None = None
    quote: str | None = None
    expected_status: Literal["found", "missing", "not_applicable"] = "found"
    reason: str | None = None
    verified_by: str | None = Field(default=None, min_length=1)
    verified_at: date | None = None

    @model_validator(mode="after")
    def _check(self) -> "GroundTruthEntry":
        if self.expected_status != "found":
            if self.value is not None:
                raise ValueError(f"{self.field_id}: {self.expected_status} entries need value null")
            if self.expected_status == "not_applicable" and not (self.reason or "").strip():
                raise ValueError(f"{self.field_id}: not_applicable entries need a reason")
        elif self.value is None:
            raise ValueError(f"{self.field_id}: found entries need a value")
        elif self.unit in _NUMERIC_UNITS:
            if not _DECIMAL_RE.fullmatch(self.value):
                raise ValueError(
                    f"{self.field_id}: value {self.value!r} is not a plain decimal string"
                )
            try:
                d = Decimal(self.value)
            except InvalidOperation:
                raise ValueError(
                    f"{self.field_id}: value {self.value!r} is not a decimal string"
                ) from None
            if not d.is_finite():
                raise ValueError(f"{self.field_id}: value {self.value!r} must be finite")
        elif self.unit is Unit.date:
            try:
                if not _DATE_RE.fullmatch(self.value):
                    raise ValueError
                date.fromisoformat(self.value)
            except ValueError:
                raise ValueError(
                    f"{self.field_id}: value {self.value!r} is not ISO YYYY-MM-DD"
                ) from None
        if self.expected_status == "found":
            if self.page is None or self.page < 1:
                raise ValueError(f"{self.field_id}: found entries need page >= 1")
            if not self.quote or not self.quote.strip():
                raise ValueError(f"{self.field_id}: found entries need a quote")
        elif self.page is not None or self.quote is not None:
            raise ValueError(f"{self.field_id}: missing entries must have no page/quote")
        if (self.verified_by is None) != (self.verified_at is None):
            raise ValueError(f"{self.field_id}: verified_by and verified_at must be set together")
        return self


class GroundTruth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case: str = Field(min_length=1)
    entries: list[GroundTruthEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def _no_duplicates(self) -> "GroundTruth":
        seen: set[tuple[str, str | None]] = set()
        for e in self.entries:
            key = (e.field_id, e.period)
            if key in seen:
                raise ValueError(f"duplicate (field_id, period): {key}")
            seen.add(key)
        return self

    def scorable(self) -> list[GroundTruthEntry]:
        return [e for e in self.entries if e.verified_by is not None]


def load_ground_truth(path: Path | str, case: str | None = None) -> GroundTruth:
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path}: invalid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(  # noqa: TRY004 - callers catch ValueError for bad files
            f"{path}: expected a mapping with 'case' and 'entries'"
        )
    gt = GroundTruth.model_validate(raw)
    if case is not None and gt.case != case:
        raise ValueError(f"{path}: case is {gt.case!r}, expected {case!r}")
    return gt


def same_text_value(a: str | None, b: str | None) -> bool:
    """Gold comparison for TEXT values only: equal after `normalise_text`, with commas,
    semicolons and line breaks read as spaces ("Tower-II,\n1st C Main" == "Tower-II 1st C Main").
    Numbers are compared as exact Decimals and dates exactly, never with this."""
    if a is None or b is None:
        return a is b

    def flat(s: str) -> str:
        return " ".join(re.sub(r"[,;\r\n]", " ", normalise_text(s)).split())

    return flat(a) == flat(b)
