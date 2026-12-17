from pathlib import Path

import pymupdf
import yaml

from saakshya.groundtruth_check import run_check

ROOT = Path(__file__).resolve().parents[2]
PAGE = "Offer for Sale of up to 12,174,046 Equity Shares\nPrice band 100 to 105"


def _make_case(tmp_path: Path, entries: list[dict], extra_docs: list[dict] | None = None) -> Path:
    case = tmp_path / "case"
    (case / "public").mkdir(parents=True)
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), PAGE)
    pdf.save(case / "public" / "rhp.pdf")
    docs = [
        {"path": "public/rhp.pdf", "meta": {"doc_type": "rhp"}},
        {"path": "public/missing.pdf", "meta": {"doc_type": "anchor_filing"}},
        {"path": "public/snapshots/*.pdf", "meta": {"doc_type": "market_snapshot"}},
        *(extra_docs or []),
    ]
    (case / "manifest.yaml").write_text(
        yaml.safe_dump({"slug": "case", "issue_profile": "mainboard", "documents": docs})
    )
    (case / "ground_truth.yaml").write_text(yaml.safe_dump({"case": "case", "entries": entries}))
    return case


def _entry(**kw) -> dict:
    base = {
        "field_id": "issue.ofs_shares",
        "value": "12174046",
        "unit": "shares",
        "doc_type": "rhp",
        "page": 1,
        "quote": "Offer for Sale of up to 12,174,046 Equity Shares",
    }
    return base | kw


def _status(tmp_path, entries):
    rep = run_check(_make_case(tmp_path, entries), ROOT / "config")
    return rep, [r.status for r in rep.rows]


def test_pass(tmp_path):
    rep, st = _status(tmp_path, [_entry()])
    assert st == ["PASS"] and rep.ok and rep.unknown_ids == []


def test_wrong_value_fails_gate2(tmp_path):
    rep, st = _status(tmp_path, [_entry(value="12174047")])
    assert st == ["FAIL_GATE2"] and not rep.ok


def test_wrong_quote_fails_gate1(tmp_path):
    rep, st = _status(tmp_path, [_entry(quote="Offer for Sale of up to 99 Equity Shares")])
    assert st == ["FAIL_GATE1"] and not rep.ok


def test_page_out_of_range_fails_gate1(tmp_path):
    _, st = _status(tmp_path, [_entry(page=7)])
    assert st == ["FAIL_GATE1"]


def test_missing_doc_skipped(tmp_path):
    ent = _entry(
        field_id="anchor.anchor_price", unit="INR_per_share", value="100", doc_type="anchor_filing"
    )
    rep, st = _status(tmp_path, [ent])
    assert st == ["SKIPPED_DOC_MISSING"] and rep.ok


def test_glob_doctype_needs_doc_path(tmp_path):
    rep, st = _status(tmp_path, [_entry(doc_type="market_snapshot")])
    assert st == ["FAIL_GATE1"] and "doc_path" in rep.rows[0].detail


def test_unknown_field_id(tmp_path):
    rep, _ = _status(tmp_path, [_entry(field_id="issue.no_such_field")])
    assert rep.unknown_ids == ["issue.no_such_field"] and not rep.ok


def test_expected_missing_skipped(tmp_path):
    rep, st = _status(
        tmp_path,
        [_entry(expected_status="missing", page=None, quote=None, value=None)],
    )
    assert st == ["SKIPPED_MISSING_EXPECTED"] and rep.ok


def test_coverage_and_verified(tmp_path):
    rep, _ = _status(tmp_path, [_entry(verified_by="me", verified_at="2026-12-10")])
    assert 0 < rep.coverage < 1 and rep.verified_count == 1


def test_coverage_ignores_failing_entries(tmp_path):
    good, _ = _status(tmp_path / "a", [_entry()])
    bad, _ = _status(tmp_path / "b", [_entry(value="1")])
    assert good.coverage > 0 and bad.coverage == 0
    ent = _entry(
        field_id="anchor.anchor_price", unit="INR_per_share", value="100", doc_type="anchor_filing"
    )
    skipped, _ = _status(tmp_path / "c", [ent])
    assert skipped.coverage == good.coverage


def test_real_tonbo_case_passes():
    rep = run_check(ROOT / "data" / "cases" / "tonbo", ROOT / "config")
    assert rep.ok and not [r for r in rep.rows if r.status.startswith("FAIL")]
    assert sum(r.status == "PASS" for r in rep.rows) >= 130


def test_not_applicable_skipped_and_covers(tmp_path):
    ent = _entry(
        expected_status="not_applicable",
        value=None,
        page=None,
        quote=None,
        reason="pure OFS",
    )
    rep, st = _status(tmp_path, [ent])
    assert st == ["SKIPPED_NOT_APPLICABLE"] and rep.ok and rep.coverage > 0


def test_policy_problem_reported_as_not_ok(tmp_path):
    import shutil

    cfg = tmp_path / "config"
    shutil.copytree(ROOT / "config", cfg)
    shutil.copytree(
        ROOT / "data" / "cases" / "_synthetic", tmp_path / "data" / "cases" / "_synthetic"
    )
    text = (cfg / "policy_rules.yaml").read_text(encoding="utf-8")
    (cfg / "policy_rules.yaml").write_text(
        text.replace("BBB- or better", "BB or better", 1), "utf-8"
    )
    rep = run_check(ROOT / "data" / "cases" / "tonbo", cfg)
    assert not rep.ok
    assert any("whole clause" in e for e in rep.config_errors)


def _cfg_copy(tmp_path):
    import shutil

    cfg = tmp_path / "config"
    shutil.copytree(ROOT / "config", cfg)
    shutil.copytree(
        ROOT / "data" / "cases" / "_synthetic", tmp_path / "data" / "cases" / "_synthetic"
    )
    return cfg


def test_catalog_unit_mismatch_is_config_error(tmp_path):
    rep, _ = _status(tmp_path, [_entry(unit="INR_crore", value="12174046")])
    assert not rep.ok
    assert any("issue.ofs_shares" in e and "unit" in e for e in rep.config_errors)


def test_catalog_period_mismatch_is_config_error(tmp_path):
    rep, _ = _status(tmp_path, [_entry(period="FY2026")])
    assert any("issue.ofs_shares" in e and "period" in e for e in rep.config_errors)
    rep, _ = _status(
        tmp_path / "b",
        [
            _entry(
                field_id="financial.revenue_from_operations",
                unit="INR_crore",
                value="12174046",
            )
        ],
    )
    assert any(
        "financial.revenue_from_operations" in e and "period" in e for e in rep.config_errors
    )


def test_catalog_doc_type_mismatch_is_config_error(tmp_path):
    rep, _ = _status(tmp_path, [_entry(doc_type="anchor_filing")])
    assert any("issue.ofs_shares" in e and "doc_type" in e for e in rep.config_errors)


def test_output_map_errors_visible_when_policy_broken(tmp_path):
    cfg = _cfg_copy(tmp_path)
    text = (cfg / "policy_rules.yaml").read_text(encoding="utf-8")
    (cfg / "policy_rules.yaml").write_text(
        text.replace("BBB- or better", "BB or better", 1), "utf-8"
    )
    om = (cfg / "output_map.yaml").read_text(encoding="utf-8")
    (cfg / "output_map.yaml").write_text(
        om.replace("field:issuer.cin", "field:issuer.nope", 1), "utf-8"
    )
    rep = run_check(ROOT / "data" / "cases" / "tonbo", cfg)
    assert any("whole clause" in e for e in rep.config_errors)
    assert any("output_map.yaml" in e and "issuer.nope" in e for e in rep.config_errors)


def test_unknown_field_ref_in_output_map_makes_report_not_ok(tmp_path):
    cfg = _cfg_copy(tmp_path)
    om = (cfg / "output_map.yaml").read_text(encoding="utf-8")
    (cfg / "output_map.yaml").write_text(
        om.replace("field:issuer.cin", "field:issuer.nope", 1), "utf-8"
    )
    rep = run_check(ROOT / "data" / "cases" / "tonbo", cfg)
    assert not rep.ok
    assert any("issuer.nope" in e for e in rep.config_errors)


def test_real_metrics_all_defined():
    rep = run_check(ROOT / "data" / "cases" / "tonbo", ROOT / "config")
    assert rep.metrics_defined == 32 and rep.unknown_metrics == []
    assert "policy_conclusion" in rep.metrics  # referenced, but exempt


def test_unknown_metric_ref_is_a_fail(tmp_path):
    cfg = _cfg_copy(tmp_path)
    om = (cfg / "output_map.yaml").read_text(encoding="utf-8")
    (cfg / "output_map.yaml").write_text(
        om.replace("metric:pat_margin", "metric:pat_margn", 1), "utf-8"
    )
    rep = run_check(ROOT / "data" / "cases" / "tonbo", cfg)
    assert not rep.ok and rep.unknown_metrics == ["pat_margn"]


def test_cli_prints_metrics_defined():
    from typer.testing import CliRunner

    from saakshya.cli import app

    res = CliRunner().invoke(app, ["groundtruth", "check", "tonbo"])
    assert "Metrics: 32 defined" in res.output


def _na(field_id, unit):
    return _entry(
        field_id=field_id, unit=unit, expected_status="not_applicable", value=None, page=None,
        quote=None, reason="pure OFS",
    )  # fmt: skip


def test_groundtruth_not_applicable_matches_catalog(tmp_path):
    # not_applicable on a field that always applies is a config problem
    rep, _ = _status(tmp_path / "a", [_na("issue.issue_type", "text")])
    assert any("issue.issue_type" in e and "applies_when" in e for e in rep.config_errors)
    assert not rep.ok
    # a found entry that the case's offer_structure excludes is a config problem
    case = _make_case(tmp_path / "b", [_entry()])  # issue.ofs_shares, found
    (case / "analysis.yaml").write_text(
        yaml.safe_dump({"cme_issuer_label": "x", "bank_industry": "y", "offer_structure": "fresh_only"})
    )
    rep = run_check(case, ROOT / "config")
    assert any("issue.ofs_shares" in e and "excludes" in e for e in rep.config_errors)
    # the right structure and a correctly not_applicable field: no problem
    case = _make_case(tmp_path / "c", [_entry(), _na("objects.capex_amount", "INR_crore")])
    (case / "analysis.yaml").write_text(
        yaml.safe_dump({"cme_issuer_label": "x", "bank_industry": "y", "offer_structure": "ofs_only"})
    )
    assert run_check(case, ROOT / "config").config_errors == []
    # Tonbo's real files give no such problem
    assert run_check(ROOT / "data" / "cases" / "tonbo", ROOT / "config").config_errors == []
