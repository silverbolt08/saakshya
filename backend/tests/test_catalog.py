from pathlib import Path

import pytest
import yaml

from saakshya.catalog import load_field_catalog
from saakshya.domain import IssueProfile

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "config" / "field_catalog.yaml"
SECTIONS = ROOT / "config" / "rhp_sections.yaml"

_BASE = {
    "id": "issue.price_band_upper",
    "label": "Price band upper",
    "category": "issue",
    "unit": "INR_per_share",
    "periods": "point_in_time",
    "mandatory": "critical",
    "applies_to": ["mainboard"],
    "target_sections": ["the_offer"],
    "doc_types": ["rhp"],
    "notes": "x",
}


def _write(tmp_path, *fields):
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump({"fields": list(fields)}), encoding="utf-8")
    return p


def test_loads_repo_catalog():
    cat = load_field_catalog(CATALOG, SECTIONS)
    assert len(cat.fields) >= 75
    cats = {f.category for f in cat.fields}
    assert {"issuer", "issue", "financial", "valuation", "market", "risk", "objects", "anchor"} <= cats
    critical = [f for f in cat.mandatory(IssueProfile.mainboard) if f.mandatory == "critical"]
    assert len(critical) >= 50


def test_rejects_duplicate_id(tmp_path):
    with pytest.raises(ValueError, match="duplicate"):
        load_field_catalog(_write(tmp_path, _BASE, dict(_BASE)), SECTIONS)


def test_rejects_unknown_section_key(tmp_path):
    bad = {**_BASE, "target_sections": ["no_such_section"]}
    with pytest.raises(ValueError, match="unknown target section"):
        load_field_catalog(_write(tmp_path, bad), SECTIONS)


def test_rejects_bad_id_pattern(tmp_path):
    bad = {**_BASE, "id": "Issue.Price"}
    with pytest.raises(ValueError):
        load_field_catalog(_write(tmp_path, bad), SECTIONS)


def test_get_unknown_raises_keyerror():
    cat = load_field_catalog(CATALOG, SECTIONS)
    with pytest.raises(KeyError):
        cat.get("nope.nothing")
    assert cat.get("issue.face_value").unit == "INR_per_share"
