"""Investment-policy rules, transcribed once with each clause's exact text.

The rules file (config/policy_rules.yaml) is data, not code: a reviewer can read each clause
next to the test we run on it. Loading proves every quoted clause occurs in the policy
markdown, so the transcription cannot drift from the source. No rule is evaluated here.
"""

import re
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from saakshya.analyse.metrics import load_metrics
from saakshya.catalog import load_field_catalog
from saakshya.domain import Unit
from saakshya.verify.gates import normalise_text

_DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")
_HEADING_RE = re.compile(r"^IP/EQ/\S+\s+[\u2013-]\s+[^.]*\.\s*")
_UNTESTED_THRESHOLD = ("rating_at_least", "monitor", "all_positive")
_PREFIXES = ("metric.", "cme.", "proposal.")
Comparator = Literal[">=", ">", "<", "<=", "rating_at_least", "all_positive", "monitor"]


class PolicyRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    kind: Literal["check", "limit"]
    status: Literal["ACTIVE", "CONDITIONAL"] = "ACTIVE"
    clause_text: str
    inputs: list[str] = Field(min_length=1)
    comparator: Comparator
    measure: str | None = None  # a catalog field id, or metric.<id>; the value the rule tests
    threshold: str | None = None  # decimal string, or a rating such as "BBB-"
    unit: Unit
    manual_review_when: list[str] = Field(default_factory=list)
    conditional_when: list[str] = Field(default_factory=list)
    judgement_call: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _threshold_format(self) -> "PolicyRule":
        t = self.threshold
        if t is not None and self.comparator != "rating_at_least" and not _DECIMAL_RE.match(t):
            raise ValueError(f"{self.id}: threshold {t!r} must be a plain decimal string")
        return self


class PolicyRuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_id: str
    version: str
    effective_date: date
    source_path: str  # scanned PDF, relative to the case dir
    source_text_path: str  # policy markdown, relative to the repo root (parent of config/)
    signed_off_by: str | None = None
    signed_off_at: date | None = None
    rules: list[PolicyRule]

    @model_validator(mode="after")
    def _check(self) -> "PolicyRuleSet":
        if (self.signed_off_by is None) != (self.signed_off_at is None):
            raise ValueError("signed_off_by and signed_off_at must be set together")
        ids = [r.id for r in self.rules]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate rule ids: {dupes}")
        return self


def load_policy_rules(
    path: Path | str, case_dir: Path | str, config_dir: Path | str
) -> PolicyRuleSet:
    """Load and validate the rules (case_dir is kept for the scanned-PDF path, not opened here).

    Every clause_text must occur in the normalised policy markdown (``**`` stripped), and every
    bare input (no metric./cme./proposal. prefix) must be a field-catalog id. Raises ValueError
    listing every problem.
    """
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path}: invalid YAML: {exc}") from exc
    rs = PolicyRuleSet.model_validate(raw)
    config_dir = Path(config_dir)
    source = (config_dir.parent / rs.source_text_path).resolve()
    if not source.is_file():
        raise ValueError(f"source_text_path not found: {source}")
    # A clause_text must equal one whole source paragraph WITHOUT its leading
    # "IP/EQ/x.y.z - Title." heading (the heading is excluded, consistently).
    bodies = set()
    for para in re.split(r"\n\s*\n", source.read_text(encoding="utf-8").replace("**", "")):
        bodies.add(normalise_text(_HEADING_RE.sub("", para.strip(), count=1)))
    catalog_ids = load_field_catalog(
        config_dir / "field_catalog.yaml", config_dir / "rhp_sections.yaml"
    ).ids()
    metric_ids = {
        m.id for m in load_metrics(config_dir / "metrics.yaml", load_field_catalog(
            config_dir / "field_catalog.yaml", config_dir / "rhp_sections.yaml"))
    }
    problems: list[str] = []
    for r in rs.rules:
        if r.measure is not None:
            if r.measure.startswith("metric."):
                if r.measure[len("metric."):] not in metric_ids:
                    problems.append(f"{r.id}: unknown measure {r.measure!r}")
            elif r.measure not in catalog_ids:
                problems.append(f"{r.id}: unknown measure {r.measure!r}")
        clause = normalise_text(r.clause_text.replace("**", ""))
        if clause not in bodies:
            problems.append(
                f"{r.id}: clause_text is not a whole clause of {rs.source_text_path}"
                " (must equal one full paragraph, heading excluded)"
            )
        elif (
            r.comparator not in _UNTESTED_THRESHOLD
            and r.threshold is not None
            and r.threshold.replace(",", "") not in clause.replace(",", "")
        ):
            problems.append(f"{r.id}: threshold {r.threshold!r} not found in clause_text")
        for i in r.inputs:
            if not i.startswith(_PREFIXES) and i not in catalog_ids:
                problems.append(f"{r.id}: unknown input {i!r}")
    if problems:
        raise ValueError("; ".join(problems))
    return rs
