"""Mandatory field catalog: the single list gold set, extraction and outputs share."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from saakshya.domain import DocType, IssueProfile, Unit

Category = Literal[
    "issuer", "issue", "financial", "valuation", "market", "risk", "objects", "anchor", "rating"
]


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z]+\.[a-z0-9_]+$")
    label: str = Field(min_length=1)
    category: Category
    unit: Unit
    periods: Literal["point_in_time", "annual_3", "annual_3_plus_stub"]
    mandatory: Literal["critical", "non_critical"]
    applies_to: list[IssueProfile] = Field(min_length=1)
    target_sections: list[str]
    doc_types: list[DocType] = Field(min_length=1)
    notes: str = ""

    @model_validator(mode="after")
    def _category_matches_id(self) -> "FieldSpec":
        if self.id.split(".", 1)[0] != self.category:
            raise ValueError(f"{self.id}: id prefix must equal category {self.category!r}")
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

    def mandatory(self, profile: IssueProfile) -> list[FieldSpec]:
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
    keys = {s["key"] for s in sections if isinstance(s, dict) and "key" in s}
    for spec in catalog.fields:
        for key in spec.target_sections:
            if key not in keys:
                raise ValueError(f"{spec.id}: unknown target section {key!r}")
    return catalog
