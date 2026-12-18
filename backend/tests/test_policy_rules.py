from pathlib import Path

import pytest
import yaml

from saakshya.policy.rules import load_policy_rules

ROOT = Path(__file__).resolve().parents[2]
CASE = ROOT / "data" / "cases" / "tonbo"
RULES = ROOT / "config" / "policy_rules.yaml"
CONFIG = ROOT / "config"
CLAUSES = ["IP/EQ/4.2.1", "IP/EQ/4.2.2", "IP/EQ/4.2.3", "IP/EQ/4.2.4", "IP/EQ/4.2.5"]


def _load(path=RULES):
    return load_policy_rules(path, CASE, CONFIG)


def _variant(tmp_path, mutate):
    data = yaml.safe_load(RULES.read_text(encoding="utf-8"))
    mutate(data)
    p = tmp_path / "rules.yaml"
    p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return p


def test_repo_rules_load_with_all_clauses_and_limits():
    rs = _load()
    ids = [r.id for r in rs.rules]
    for want in [*CLAUSES, "IP/EQ/4.3.1", "IP/EQ/5.1.1"]:
        assert want in ids
    assert {r.id for r in rs.rules if r.kind == "limit"} == {
        "IP/EQ/4.4.1",
        "IP/EQ/4.4.2",
        "IP/EQ/4.4.3",
    }
    assert rs.version == "3.2" and str(rs.effective_date) == "2026-04-01"
    assert rs.signed_off_by == "silverbolt08" and str(rs.signed_off_at) == "2026-12-18"
    assert (CASE / rs.source_path).is_file()


def test_thresholds_match_policy_text():
    by = {r.id: r for r in _load().rules}
    assert by["IP/EQ/4.2.1"].threshold == "BBB-"
    assert by["IP/EQ/4.2.2"].threshold == "2000"
    assert by["IP/EQ/4.2.4"].threshold == "10"
    assert by["IP/EQ/4.2.5"].threshold == "1" and by["IP/EQ/4.2.5"].comparator == "<"
    assert by["IP/EQ/4.3.1"].threshold == "50" and by["IP/EQ/4.3.1"].comparator == "<="
    assert by["IP/EQ/4.4.1"].threshold == "25"
    assert by["IP/EQ/4.4.2"].threshold == "300"
    assert by["IP/EQ/4.4.3"].threshold == "1000"
    for r in by.values():
        if r.threshold:
            assert r.threshold.replace(",", "") in r.clause_text.replace(",", "")
        if r.kind == "limit":
            assert r.comparator == "<=" and "proposal.bid_amount" in r.inputs


def test_judgement_calls_and_stop_loss():
    by = {r.id: r for r in _load().rules}
    assert {"no rating", "rating licence not cleared"} <= set(by["IP/EQ/4.2.1"].manual_review_when)
    assert by["IP/EQ/4.2.1"].judgement_call
    assert "interim" in (by["IP/EQ/4.2.3"].judgement_call or "").lower()
    assert by["IP/EQ/5.1.1"].comparator == "monitor"
    assert by["IP/EQ/5.1.1"].status == "CONDITIONAL"
    assert by["IP/EQ/5.1.1"].conditional_when


def test_altered_clause_text_rejected(tmp_path):
    def mutate(d):
        d["rules"][0]["clause_text"] = d["rules"][0]["clause_text"].replace("BBB-", "BB")

    with pytest.raises(ValueError, match="whole clause"):
        _load(_variant(tmp_path, mutate))


def test_unknown_field_input_rejected(tmp_path):
    def mutate(d):
        d["rules"][0]["inputs"].append("rating.no_such_field")

    with pytest.raises(ValueError, match="unknown input"):
        _load(_variant(tmp_path, mutate))


def test_half_signoff_rejected(tmp_path):
    with pytest.raises(ValueError, match="together"):
        _load(_variant(tmp_path, lambda d: d.update(signed_off_by="A. Checker", signed_off_at=None)))


def test_truncated_clause_rejected(tmp_path):
    def mutate(d):
        r = d["rules"][0]
        r["clause_text"] = r["clause_text"].split(". A rating")[0] + "."

    with pytest.raises(ValueError, match="whole clause"):
        _load(_variant(tmp_path, mutate))


def test_threshold_must_appear_in_clause(tmp_path):
    def mutate(d):
        next(r for r in d["rules"] if r["id"] == "IP/EQ/4.3.1")["threshold"] = "60"

    with pytest.raises(ValueError, match="threshold"):
        _load(_variant(tmp_path, mutate))


def test_threshold_must_be_decimal(tmp_path):
    def mutate(d):
        next(r for r in d["rules"] if r["id"] == "IP/EQ/4.3.1")["threshold"] = "fifty"

    with pytest.raises(ValueError, match="decimal"):
        _load(_variant(tmp_path, mutate))


def test_manual_review_triggers_and_notes():
    by = {r.id: r for r in _load().rules}
    assert any("existing holding" in m for m in by["IP/EQ/4.2.5"].manual_review_when)
    assert any("post-issue paid-up" in m for m in by["IP/EQ/4.2.5"].manual_review_when)
    assert any("older than 12 months" in m for m in by["IP/EQ/4.2.1"].manual_review_when)
    assert any("fewer than three" in m for m in by["IP/EQ/4.2.3"].manual_review_when)
    assert any("group exposure" in m for m in by["IP/EQ/4.3.1"].manual_review_when)
    assert "10%" in (by["IP/EQ/4.3.1"].notes or "")


def test_measures_load_and_unknown_measure_rejected(tmp_path):
    by = {r.id: r for r in _load().rules}
    assert by["IP/EQ/4.3.1"].measure == "metric.industry_exposure_after_bid"
    assert by["IP/EQ/4.2.1"].measure == "rating.rating"
    assert all(r.measure for r in by.values())

    for bad in ("metric.no_such_metric", "financial.no_such_field"):

        def mutate(d, bad=bad):
            d["rules"][0]["measure"] = bad

        with pytest.raises(ValueError, match="unknown measure"):
            _load(_variant(tmp_path, mutate))
