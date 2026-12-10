import shutil
from pathlib import Path

import pytest
import yaml

from saakshya.catalog import load_field_catalog
from saakshya.output_map import NOTE_SECTIONS, WORKING_TABS, load_output_map
from saakshya.policy.rules import load_policy_rules

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
CASE = ROOT / "data" / "cases" / "tonbo"
CATALOG = load_field_catalog(CONFIG / "field_catalog.yaml", CONFIG / "rhp_sections.yaml")
RULES = load_policy_rules(CONFIG / "policy_rules.yaml", CASE, CONFIG)


def _variant(tmp_path, mutate):
    data = yaml.safe_load((CONFIG / "output_map.yaml").read_text(encoding="utf-8"))
    mutate(data)
    shutil.copy(CONFIG / "rhp_sections.yaml", tmp_path / "rhp_sections.yaml")
    p = tmp_path / "output_map.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return p


def _load(p=CONFIG / "output_map.yaml"):
    return load_output_map(p, CATALOG, RULES)


def test_repo_map_has_7_tabs_and_10_sections_in_order():
    om = _load()
    assert [t.name for t in om.working_tabs] == WORKING_TABS
    assert [s.name for s in om.note_sections] == NOTE_SECTIONS
    assert len(om.working_tabs) == 7 and len(om.note_sections) == 10


def test_unknown_field_ref_rejected(tmp_path):
    p = _variant(
        tmp_path,
        lambda d: d["working_tabs"][0]["rows"].append({"label": "x", "ref": "field:issuer.nope"}),
    )
    with pytest.raises(ValueError, match="unknown field ref"):
        _load(p)


def test_unknown_rule_ref_rejected(tmp_path):
    p = _variant(
        tmp_path, lambda d: d["note_sections"][8]["verified_facts"].append("rule:IP/EQ/9.9.9")
    )
    with pytest.raises(ValueError, match="unknown rule ref"):
        _load(p)


def test_unknown_source_section_rejected(tmp_path):
    p = _variant(tmp_path, lambda d: d["note_sections"][1]["source_sections"].append("nope"))
    with pytest.raises(ValueError, match="unknown source section"):
        _load(p)


def test_period_on_point_in_time_field_rejected(tmp_path):
    p = _variant(
        tmp_path,
        lambda d: d["working_tabs"][0]["rows"].append(
            {"label": "x", "ref": "field:issuer.cin@FY2026"}
        ),
    )
    with pytest.raises(ValueError, match="takes no period"):
        _load(p)


def test_recommendation_has_no_narrative_topics(tmp_path):
    om = _load()
    assert om.note_sections[-1].narrative_topics == []
    p = _variant(tmp_path, lambda d: d["note_sections"][9].update(narrative_topics=["invest"]))
    with pytest.raises(ValueError, match="Recommendation"):
        _load(p)


def test_every_critical_field_is_referenced():
    om = _load()
    critical = {s.id for s in CATALOG.fields if s.mandatory == "critical"}
    assert critical <= om.field_ids()


def test_metric_ids_cover_policy_metric_inputs():
    om = _load()
    policy = {i.split(".", 1)[1] for r in RULES.rules for i in r.inputs if i.startswith("metric.")}
    assert policy <= om.metric_ids()


def test_recommendation_is_text_only(tmp_path):
    for key in ("verified_facts", "calculated_facts"):
        (tmp_path / key).mkdir()
        p = _variant(
            tmp_path / key,
            lambda d, key=key: d["note_sections"][9][key].append("metric:policy_conclusion"),
        )
        with pytest.raises(ValueError, match="only text"):
            _load(p)


def test_cme_and_proposal_refs_validated(tmp_path):
    def add(ref):
        return lambda d: d["working_tabs"][5]["rows"].append({"label": "x", "ref": ref})

    (tmp_path / "a").mkdir()
    with pytest.raises(ValueError, match="unknown cme ref"):
        _load(_variant(tmp_path / "a", add("cme:nope")))
    (tmp_path / "b").mkdir()
    with pytest.raises(ValueError, match="unknown proposal ref"):
        _load(_variant(tmp_path / "b", add("proposal:nope")))
    (tmp_path / "c").mkdir()
    om = load_output_map(_variant(tmp_path / "c", add("cme:issuer_utilised")), CATALOG, None)
    assert "cme:issuer_utilised" in om.refs()
    (tmp_path / "d").mkdir()
    load_output_map(_variant(tmp_path / "d", add("proposal:anything_snake")), CATALOG, None)


def test_limits_tab_shows_limit_existing_bid_after_and_headroom_per_rule():
    om = _load()
    refs = [r.ref for r in next(t for t in om.working_tabs if t.name.startswith("Limits")).rows]
    assert "proposal:bid_amount" in refs and "metric:proposed_bid_amount" not in om.refs()
    for rule in ("4.2.5", "4.3.1", "4.4.1", "4.4.2", "4.4.3"):
        assert f"rule:IP/EQ/{rule}" in refs
    for ref in (
        "cme:issuer_existing_holding", "cme:industry_exposure_existing", "cme:issuer_utilised",
        "cme:annual_ipo_utilised", "cme:equity_cme_utilised",
        "metric:bank_holding_pct", "metric:industry_exposure_after_bid",
        "metric:issuer_exposure_after_bid", "metric:annual_ipo_after_bid",
        "metric:equity_cme_after_bid", "metric:bank_holding_headroom_pct",
        "metric:industry_headroom", "metric:issuer_headroom", "metric:annual_ipo_headroom",
        "metric:equity_cme_headroom",
    ):  # fmt: skip
        assert ref in refs
