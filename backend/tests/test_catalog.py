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
    assert {
        "issuer",
        "issue",
        "financial",
        "valuation",
        "market",
        "risk",
        "objects",
        "anchor",
    } <= cats
    critical = [f for f in cat.for_profile(IssueProfile.mainboard) if f.mandatory == "critical"]
    assert len(critical) >= 50
    for f in cat.fields:
        if f.periods == "annual_3_plus_stub":
            assert f.unit not in ("text", "date"), f.id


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


def test_sme_excludes_anchor_fields():
    cat = load_field_catalog(CATALOG, SECTIONS)
    sme = cat.for_profile(IssueProfile.sme)
    assert sme
    assert not [f for f in sme if f.category == "anchor"]


def test_rejects_empty_applies_to(tmp_path):
    with pytest.raises(ValueError):
        load_field_catalog(_write(tmp_path, {**_BASE, "applies_to": []}), SECTIONS)


def test_rejects_empty_doc_types(tmp_path):
    with pytest.raises(ValueError):
        load_field_catalog(_write(tmp_path, {**_BASE, "doc_types": []}), SECTIONS)


def test_rejects_category_prefix_mismatch(tmp_path):
    with pytest.raises(ValueError, match="prefix"):
        load_field_catalog(_write(tmp_path, {**_BASE, "category": "risk"}), SECTIONS)


def test_rejects_rhp_field_without_sections(tmp_path):
    with pytest.raises(ValueError, match="target section"):
        load_field_catalog(_write(tmp_path, {**_BASE, "target_sections": []}), SECTIONS)


def test_rejects_section_entry_without_key(tmp_path):
    sec = tmp_path / "s.yaml"
    sec.write_text("- aliases: [x]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="key"):
        load_field_catalog(_write(tmp_path, _BASE), sec)


def test_real_catalog_corrections():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "config"
    cat = load_field_catalog(root / "field_catalog.yaml", root / "rhp_sections.yaml")
    for band in ("upper", "lower"):
        for kind in ("basic", "diluted"):
            f = cat.get(f"valuation.issuer_pe_{kind}_at_{band}_band")
            assert f.periods == "point_in_time" and f.unit.value == "ratio"
    for old in ("valuation.issuer_pe_at_upper_band", "valuation.issuer_pe_at_lower_band"):
        assert old not in cat.ids()
    assert "risk_factors" in cat.get("rating.rating").target_sections
    assert "unrated" not in cat.get("rating.rating").notes.lower()
    top = cat.get("risk.top_customer_concentration")
    assert top.periods == "annual_3_plus_stub" and "top 10" in top.notes


def test_every_multi_period_field_has_aliases():
    cat = load_field_catalog(CATALOG, SECTIONS)
    for f in cat.fields:
        if f.periods == "annual_3_plus_stub":
            assert f.aliases, f.id
            assert all(a.strip() for a in f.aliases), f.id
    assert "Revenue from Operations" in cat.get("financial.revenue_from_operations").aliases


def test_row_labels_never_reach_a_model_or_routing():
    """row_labels widen only the rule extractors and gate 3; prompts and page routing read the
    label and aliases, so adding a row label leaves recorded replay prompts unchanged."""
    from saakshya.extract.gap_hunt import _query
    from saakshya.extract.prompts import field_line

    root = Path(__file__).resolve().parents[2]
    cat = load_field_catalog(root / "config" / "field_catalog.yaml", root / "config" / "rhp_sections.yaml")
    spec = next(s for s in cat.fields if s.id == "financial.pat")
    assert "Profit for the period/year" in spec.row_labels
    bare = spec.model_copy(update={"row_labels": []})
    assert field_line(spec, ["FY2026"]) == field_line(bare, ["FY2026"])
    assert _query(spec) == _query(bare)
