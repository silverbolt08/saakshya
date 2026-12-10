"""Output map: which field, metric or policy rule feeds each Working row and IC Note section.

config/output_map.yaml is data, so Phase 3's generators are config-driven. A ref is
``field:<id>[@<period>]``, ``metric:<id>``, ``rule:<id>``, ``cme:<id>``, ``proposal:<id>`` or
``text:<literal>``.
"""

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from saakshya.catalog import FieldCatalog
from saakshya.policy.rules import PolicyRuleSet

WORKING_TABS = [
    "Summary",
    "Extracted Data",
    "Financial Analysis",
    "Valuation",
    "Anchor Analysis",
    "Limits & Policy Tests",
    "Exceptions & Sources",
]
NOTE_SECTIONS = [
    "Executive Summary",
    "Company & Industry Profile",
    "Issue Details",
    "Financial Analysis",
    "Strengths",
    "Risks",
    "Valuation",
    "Anchor Assessment",
    "Compliance Status",
    "Recommendation",
]
_PERIOD_RE = re.compile(r"^(FY\d{4}|Q[1-4]FY\d{4})$")
_METRIC_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1)
    ref: str


class WorkingTab(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    rows: list[Row] = Field(default_factory=list)


class NoteSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    verified_facts: list[str] = Field(default_factory=list)
    calculated_facts: list[str] = Field(default_factory=list)
    narrative_topics: list[str] = Field(default_factory=list)
    source_sections: list[str] = Field(default_factory=list)


class OutputMap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    working_tabs: list[WorkingTab]
    note_sections: list[NoteSection]

    @model_validator(mode="after")
    def _shape(self) -> "OutputMap":
        if [t.name for t in self.working_tabs] != WORKING_TABS:
            raise ValueError(f"working_tabs must be exactly {WORKING_TABS} in order")
        if [s.name for s in self.note_sections] != NOTE_SECTIONS:
            raise ValueError(f"note_sections must be exactly {NOTE_SECTIONS} in order")
        rec = self.note_sections[-1]
        if rec.narrative_topics:
            raise ValueError("Recommendation must have no narrative_topics (the IC decides)")
        bad = [r for r in rec.verified_facts + rec.calculated_facts if not r.startswith("text:")]
        if bad:
            raise ValueError(f"Recommendation may contain only text: refs, found {bad}")
        return self

    def refs(self) -> list[str]:
        out = [r.ref for t in self.working_tabs for r in t.rows]
        for s in self.note_sections:
            out += s.verified_facts + s.calculated_facts
        return out

    def metric_ids(self) -> set[str]:
        return {r.split(":", 1)[1] for r in self.refs() if r.startswith("metric:")}

    def field_ids(self) -> set[str]:
        return {r[len("field:") :].split("@")[0] for r in self.refs() if r.startswith("field:")}


def _check_ref(
    ref: str,
    catalog: FieldCatalog,
    rule_ids: set[str] | None,
    inputs: dict[str, set[str] | None],
    problems: list[str],
) -> None:
    kind, _, rest = ref.partition(":")
    if kind == "field":
        fid, _, period = rest.partition("@")
        if fid not in catalog.ids():
            problems.append(f"unknown field ref {ref!r}")
        elif period:
            if not _PERIOD_RE.match(period):
                problems.append(f"bad period in {ref!r}")
            elif catalog.get(fid).periods == "point_in_time":
                problems.append(f"{ref!r}: point-in-time field takes no period")
    elif kind == "metric":
        if not _METRIC_RE.match(rest):
            problems.append(f"bad metric id in {ref!r}")
    elif kind in ("cme", "proposal"):
        allowed = inputs[kind]
        if not _METRIC_RE.match(rest):
            problems.append(f"bad {kind} id in {ref!r}")
        elif allowed is not None and rest not in allowed:
            problems.append(f"unknown {kind} ref {ref!r}: no policy rule uses {kind}.{rest}")
    elif kind == "rule":
        if rule_ids is not None and rest not in rule_ids:
            problems.append(f"unknown rule ref {ref!r}")
    elif kind == "text":
        if not rest:
            problems.append(f"empty text ref {ref!r}")
    else:
        problems.append(f"unrecognised ref {ref!r}")


def _read_yaml(path: Path) -> object:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path}: invalid YAML: {exc}") from exc


def load_output_map(
    path: Path | str, catalog: FieldCatalog, rules: PolicyRuleSet | None
) -> OutputMap:
    """Load and validate; raises ValueError listing every unknown ref or section key.

    Section keys are read from rhp_sections.yaml next to the map file. With rules=None (the
    policy file failed to load) rule refs are not validated; everything else still is.
    """
    path = Path(path)
    om = OutputMap.model_validate(_read_yaml(path))
    keys = {s["key"] for s in _read_yaml(path.parent / "rhp_sections.yaml")}  # type: ignore[union-attr]
    rule_ids = {r.id for r in rules.rules} if rules is not None else None
    inputs: dict[str, set[str] | None] = {"cme": None, "proposal": None}
    if rules is not None:
        for kind in inputs:
            inputs[kind] = {
                i.split(".", 1)[1]
                for r in rules.rules
                for i in r.inputs
                if i.startswith(f"{kind}.")
            }
    problems: list[str] = []
    for ref in om.refs():
        _check_ref(ref, catalog, rule_ids, inputs, problems)
    for s in om.note_sections:
        problems += [
            f"{s.name}: unknown source section {k!r}" for k in s.source_sections if k not in keys
        ]
    if problems:
        raise ValueError("; ".join(problems))
    return om
