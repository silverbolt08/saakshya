"""The second, SME case (Govindah Nutrition Limited, BSE SME): its files load and fit the catalog."""

from pathlib import Path

import pytest
import yaml

from saakshya.analyse.policy import load_case_config
from saakshya.catalog import load_field_catalog
from saakshya.domain import IssueProfile
from saakshya.groundtruth import load_ground_truth
from saakshya.ingest.manifest import load_manifest

ROOT = Path(__file__).resolve().parents[2]
CASE = ROOT / "data" / "cases" / "govindah"
CATALOG = load_field_catalog(
    ROOT / "config" / "field_catalog.yaml", ROOT / "config" / "rhp_sections.yaml"
)

pytestmark = pytest.mark.skipif(
    not (CASE / "public" / "rhp.pdf").is_file(), reason="SME case RHP not present"
)


def test_sme_gold_loads_and_has_40ish_entries():
    gold = load_ground_truth(CASE / "ground_truth.yaml", case="govindah")
    assert 30 <= len(gold.entries) <= 60
    assert sum(e.expected_status == "found" for e in gold.entries) >= 25
    assert all(e.verified_by is None for e in gold.entries)  # pre-filled, not yet hand-checked


def test_sme_catalog_has_no_anchor_fields_for_profile():
    fields = CATALOG.for_profile(IssueProfile.sme)
    assert fields
    assert not [s.id for s in fields if s.category == "anchor"]
    gold = load_ground_truth(CASE / "ground_truth.yaml", case="govindah")
    sme_ids = {s.id for s in fields}
    assert {e.field_id for e in gold.entries} <= sme_ids  # no gold for a field SME lacks


def test_sme_manifest_profile_sme():
    m = load_manifest(CASE / "manifest.yaml")
    assert m.slug == "govindah"
    assert m.issue_profile is IssueProfile.sme
    assert m.lifecycle_stage == "pre_anchor"
    assert m.as_of.isoformat() == "2026-12-10T18:00:00+05:30"
    synthetic = [d for d in m.documents if d.meta.is_synthetic]
    assert {d.meta.confidentiality.value for d in synthetic} == {"confidential"}
    cfg = load_case_config(CASE / "analysis.yaml")
    assert cfg.offer_structure == "fresh_only"
    assert cfg.industry_mapping_confirmed_by is None
    assert cfg.rating_licence_cleared is False
    raw = yaml.safe_load((CASE / "analysis.yaml").read_text(encoding="utf-8"))
    assert raw["cme_issuer_label"] == "Govindah"
