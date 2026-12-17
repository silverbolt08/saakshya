"""Run gates 1-2 over every gold-set entry against the case's source documents."""

from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
import yaml

from saakshya.analyse.metrics import load_metrics
from saakshya.analyse.policy import load_case_config
from saakshya.catalog import FieldSpec, load_field_catalog
from saakshya.domain import IssueProfile
from saakshya.groundtruth import GroundTruthEntry, load_ground_truth
from saakshya.output_map import load_output_map
from saakshya.policy.rules import load_policy_rules
from saakshya.verify.gates import quote_on_page, value_in_quote

PASS = "PASS"
FAIL_GATE1 = "FAIL_GATE1"
FAIL_GATE2 = "FAIL_GATE2"
SKIPPED_DOC_MISSING = "SKIPPED_DOC_MISSING"
SKIPPED_MISSING_EXPECTED = "SKIPPED_MISSING_EXPECTED"
SKIPPED_NOT_APPLICABLE = "SKIPPED_NOT_APPLICABLE"
_FAILS = {FAIL_GATE1, FAIL_GATE2}


@dataclass
class CheckRow:
    field_id: str
    period: str | None
    status: str
    detail: str = ""


@dataclass
class CheckReport:
    rows: list[CheckRow] = field(default_factory=list)
    unknown_ids: list[str] = field(default_factory=list)
    coverage: float = 0.0
    verified_count: int = 0
    config_errors: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)  # metric ids the configs refer to
    metrics_defined: int = 0  # metrics in config/metrics.yaml
    unknown_metrics: list[str] = field(default_factory=list)  # referred to but not defined

    @property
    def ok(self) -> bool:
        return (
            not self.unknown_ids
            and not self.unknown_metrics
            and not self.config_errors
            and not any(r.status in _FAILS for r in self.rows)
        )


def _has_glob(path: str) -> bool:
    return any(c in path for c in "*?[")


def _resolve_doc(
    entry: GroundTruthEntry, case_dir: Path, manifest_docs: list[dict]
) -> tuple[Path | None, str | None, str]:
    """Return (path, status, detail); status is None when the path is usable."""
    if entry.doc_path:
        p = (case_dir / entry.doc_path).resolve()
        if not p.is_relative_to(case_dir.resolve()):
            return None, FAIL_GATE1, f"doc_path {entry.doc_path!r} escapes the case dir"
        if not p.is_file():
            return None, SKIPPED_DOC_MISSING, f"{entry.doc_path} not found"
        return p, None, ""
    paths = [
        d["path"] for d in manifest_docs if d.get("meta", {}).get("doc_type") == entry.doc_type
    ]
    if not paths:
        return None, FAIL_GATE1, f"no manifest document with doc_type {entry.doc_type.value}"
    if len(paths) > 1 or _has_glob(paths[0]):
        return None, FAIL_GATE1, f"doc_path required: {entry.doc_type.value} maps to {paths}"
    p = case_dir / paths[0]
    if not p.is_file():
        return None, SKIPPED_DOC_MISSING, f"{paths[0]} not found"
    return p, None, ""


def _catalog_mismatches(e: GroundTruthEntry, spec: FieldSpec) -> list[str]:
    out: list[str] = []
    if e.unit != spec.unit:
        out.append(f"{e.field_id}: unit {e.unit.value} != catalog unit {spec.unit.value}")
    if (e.period is None) != (spec.periods == "point_in_time"):
        want = "no period" if spec.periods == "point_in_time" else "a period"
        out.append(f"{e.field_id}: catalog says {spec.periods} so entry needs {want}")
    if e.doc_type not in spec.doc_types:
        allowed = [d.value for d in spec.doc_types]
        out.append(f"{e.field_id}: doc_type {e.doc_type.value} not in catalog doc_types {allowed}")
    return out


def _applicability_problems(e: GroundTruthEntry, spec: FieldSpec, structure: str | None) -> list[str]:
    if e.expected_status == "not_applicable" and spec.applies_when is None:
        return [f"{e.field_id}: gold says not_applicable but the catalog has no applies_when"]
    if (
        e.expected_status == "found"
        and structure is not None
        and spec.applies_when is not None
        and structure not in spec.applies_when
    ):
        return [f"{e.field_id}: gold has a value but the case offer_structure {structure} excludes it"]
    return []


def run_check(case_dir: Path, config_dir: Path) -> CheckReport:
    """Run gates 1-2 on every gold entry.

    Scanned pages without a text layer FAIL_GATE1 ("needs OCR") in this phase; no OCR is run.
    A critical field counts as covered only if it has an entry whose row is not a FAIL.
    """
    case_dir = Path(case_dir)
    catalog = load_field_catalog(
        Path(config_dir) / "field_catalog.yaml", Path(config_dir) / "rhp_sections.yaml"
    )
    manifest = yaml.safe_load((case_dir / "manifest.yaml").read_text(encoding="utf-8"))
    gt = load_ground_truth(case_dir / "ground_truth.yaml")
    docs: list[dict] = manifest.get("documents", [])
    report = CheckReport(verified_count=len(gt.scorable()))
    rules_path = Path(config_dir) / "policy_rules.yaml"
    metrics: set[str] = set()
    rules = None
    try:
        rules = load_policy_rules(rules_path, case_dir, config_dir)
    except (OSError, ValueError) as exc:
        report.config_errors.append(f"policy_rules.yaml: {exc}")
    if rules is not None:
        metrics |= {
            i.split(".", 1)[1] for r in rules.rules for i in r.inputs if i.startswith("metric.")
        }
    try:
        om = load_output_map(Path(config_dir) / "output_map.yaml", catalog, rules)
        metrics |= om.metric_ids()
    except (OSError, ValueError) as exc:
        report.config_errors.append(f"output_map.yaml: {exc}")
    report.metrics = sorted(metrics)
    try:
        defined = {m.id for m in load_metrics(Path(config_dir) / "metrics.yaml", catalog)}
        report.metrics_defined = len(defined)
        # policy_conclusion is not a metric: the renderer maps it to the policy conclusion.
        report.unknown_metrics = sorted(metrics - defined - {"policy_conclusion"})
    except (OSError, ValueError) as exc:
        report.config_errors.append(f"metrics.yaml: {exc}")
    structure = None
    if (case_dir / "analysis.yaml").is_file():
        try:
            structure = load_case_config(case_dir / "analysis.yaml").offer_structure
        except (OSError, ValueError) as exc:
            report.config_errors.append(f"analysis.yaml: {exc}")
    open_docs: dict[Path, pymupdf.Document] = {}

    try:
        for e in gt.entries:
            if e.field_id not in catalog.ids():
                if e.field_id not in report.unknown_ids:
                    report.unknown_ids.append(e.field_id)
                continue
            row = CheckRow(e.field_id, e.period, PASS)
            report.rows.append(row)
            spec = catalog.get(e.field_id)
            report.config_errors += _catalog_mismatches(e, spec)
            report.config_errors += _applicability_problems(e, spec, structure)
            if e.expected_status == "missing":
                row.status, row.detail = SKIPPED_MISSING_EXPECTED, e.reason or ""
                continue
            if e.expected_status == "not_applicable":
                row.status, row.detail = SKIPPED_NOT_APPLICABLE, e.reason or ""
                continue
            path, status, detail = _resolve_doc(e, case_dir, docs)
            if status:
                row.status, row.detail = status, detail
                continue
            assert path is not None
            if path not in open_docs:
                open_docs[path] = pymupdf.open(path)
            pdf = open_docs[path]
            assert e.page is not None and e.quote is not None
            if e.page > pdf.page_count:
                row.status, row.detail = FAIL_GATE1, f"page {e.page} > {pdf.page_count} pages"
                continue
            text = pdf[e.page - 1].get_text()
            if not text.strip():
                row.status, row.detail = FAIL_GATE1, "no text layer (needs OCR)"
            elif not quote_on_page(e.quote, text):
                row.status, row.detail = FAIL_GATE1, "quote not found on page"
            elif not value_in_quote(e.value, e.unit, e.quote, e.scale):
                row.status, row.detail = FAIL_GATE2, "value not found in quote"
    finally:
        for d in open_docs.values():
            d.close()

    profile = IssueProfile(manifest["issue_profile"])
    critical = [s.id for s in catalog.for_profile(profile) if s.mandatory == "critical"]
    covered = {r.field_id for r in report.rows if r.status not in _FAILS}
    report.coverage = sum(1 for i in critical if i in covered) / len(critical) if critical else 0.0
    return report
