"""Mandatory field catalog: the single list gold set, extraction and outputs share."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from saakshya.domain import DocType, IssueProfile, Unit

OfferStructure = Literal["fresh_only", "ofs_only", "fresh_and_ofs"]

Category = Literal[
    "issuer", "issue", "financial", "valuation", "market", "risk", "objects", "anchor", "rating"
]


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z]+\.[a-z0-9_]+$")
    label: str = Field(min_length=1)
    aliases: list[str] = []  # row labels as RHPs write them (rule extractors match these)
    # More row labels read ONLY by the rule extractors and gate 3's row check: never shown to a
    # model or used to route pages, so adding one does not invalidate recorded replay runs.
    row_labels: list[str] = []
    category: Category
    unit: Unit
    periods: Literal["point_in_time", "annual_3", "annual_3_plus_stub"]
    mandatory: Literal["critical", "non_critical"]
    applies_to: list[IssueProfile] = Field(min_length=1)
    target_sections: list[str]
    doc_types: list[DocType] = Field(min_length=1)
    notes: str = ""
    # Offer structures this field exists under; None means always.
    applies_when: list[OfferStructure] | None = None
    # Words a value must not start with ("Registrar KFin ..."): read only by gate 3's
    # dirty-text-value check, never used to find or name the field.
    value_prefixes: list[str] = []
    # Phrases that contain the label or an alias but mean something else ("Registrar of
    # Companies"); removed from a text before deciding whether it names the field.
    other_senses: list[str] = []

    @model_validator(mode="after")
    def _category_matches_id(self) -> "FieldSpec":
        if self.id.split(".", 1)[0] != self.category:
            raise ValueError(f"{self.id}: id prefix must equal category {self.category!r}")
        if DocType.rhp in self.doc_types and not self.target_sections:
            raise ValueError(f"{self.id}: rhp fields need at least one target section")
        return self


class FieldCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[FieldSpec]

    @model_validator(mode="after")
    def _unique_ids(self) -> "FieldCatalog":
        seen: set[str] = set()
        for spec in self.fields:
            if spec.id in seen:
                raise ValueError(f"duplicate field id: {spec.id}")
            seen.add(spec.id)
        return self

    def get(self, field_id: str) -> FieldSpec:
        for spec in self.fields:
            if spec.id == field_id:
                return spec
        raise KeyError(field_id)

    def ids(self) -> set[str]:
        return {spec.id for spec in self.fields}

    def for_profile(self, profile: IssueProfile) -> list[FieldSpec]:
        return [s for s in self.fields if profile in s.applies_to]


def _load_yaml(path: Path | str) -> object:
    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path}: invalid YAML: {exc}") from exc


def load_field_catalog(path: Path | str, sections_path: Path | str) -> FieldCatalog:
    raw = _load_yaml(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping with 'fields'")  # noqa: TRY004
    catalog = FieldCatalog.model_validate(raw)
    sections = _load_yaml(sections_path)
    if not isinstance(sections, list):
        raise ValueError(f"{sections_path}: expected a list of section entries")  # noqa: TRY004
    for entry in sections:
        if not isinstance(entry, dict) or "key" not in entry:
            raise ValueError(f"{sections_path}: section entry without 'key': {entry!r}")
    keys = {s["key"] for s in sections}
    for spec in catalog.fields:
        for key in spec.target_sections:
            if key not in keys:
                raise ValueError(f"{spec.id}: unknown target section {key!r}")
    return catalog
