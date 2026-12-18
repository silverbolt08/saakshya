"""build_scorecard / write_scorecard, `saakshya eval all` exit codes."""

# ruff: noqa: F811
import json
from decimal import Decimal
from pathlib import Path

from typer.testing import CliRunner

from saakshya.cli import app
from saakshya.eval import scorecard as sc
from saakshya.eval.checks import DEFAULT_CONFIG, load_eval_config
from saakshya.pipeline.analyse_job import run_analysis
from saakshya.pipeline.render_job import render_outputs
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parents[2]
runner = CliRunner()
EXPECTED_IDS = [
    "extraction", "gate_calibration", "recalc", "cross_checks", "citation_validity",
    "traceability", "policy_coverage", "completeness", "productivity", "residency",
    "audit_chain", "maker_checker",
]  # fmt: skip


def _card(*statuses, verified=True):
    items = [{"id": f"i{n}", "rubric": "R", "label": f"L{n}", "value": "v", "target": "t",
              "status": s, "detail": "d | pipe"} for n, s in enumerate(statuses)]  # fmt: skip
    return {"generated_at": "2026-12-14T00:00:00+00:00", "gold_verified": {"x": verified},
            "cases": {"x": {"items": items}}}  # fmt: skip


def test_default_config_matches_the_yaml():
    cfg = load_eval_config(ROOT / "config" / "eval.yaml")
    assert cfg == DEFAULT_CONFIG and cfg.baseline_hours == Decimal(16)


def test_scorecard_json_and_md_written(analysed_db, tmp_path):
    session, cfg, _case = analysed_db
    run_analysis(session, "tonbo", bid=Decimal(10), settings=cfg)
    render_outputs(session, "tonbo", provider_name="none", actor="vikram.reviewer", settings=cfg)
    card = sc.build_scorecard(session, cfg, ["tonbo"], determinism=False)
    assert set(card) == {"generated_at", "gold_verified", "cases"}
    assert card["gold_verified"] == {"tonbo": True}
    items = card["cases"]["tonbo"]["items"]
    assert [i["id"] for i in items] == EXPECTED_IDS
    assert all(set(i) == {"id", "rubric", "label", "value", "target", "status", "detail"} for i in items)
    assert not [i for i in items if i["value"] == "check crashed"], items
    by = {i["id"]: i for i in items}
    # the repo gold is hand-verified, so extraction is held to its target (pass or fail, never info)
    assert by["extraction"]["status"] in ("pass", "fail") and "UNVERIFIED" not in by["extraction"]["label"]
    assert by["recalc"]["status"] == "pass" and by["audit_chain"]["status"] == "pass"
    jpath, mpath = sc.write_scorecard(card, tmp_path / "eval")
    assert json.loads(jpath.read_text(encoding="utf-8")) == card
    md = mpath.read_text(encoding="utf-8")
    assert "## Case: tonbo" in md and "| Rubric | Item | Value | Target | Status |" in md
    assert "UNVERIFIED GOLD" not in md and md.count("| PASS |") + md.count("| FAIL |") + md.count("| INFO |") == 12


def test_missing_outputs_fail_instead_of_crashing(analysed_db):
    session, cfg, _case = analysed_db
    card = sc.build_scorecard(session, cfg, ["tonbo"], determinism=False)
    by = {i["id"]: i for i in card["cases"]["tonbo"]["items"]}
    assert by["recalc"]["status"] == "fail" and "no analysis" in by["recalc"]["detail"]
    assert by["audit_chain"]["status"] == "pass"
    assert sc.failed_items(card)


def test_markdown_escapes_pipes():
    assert "d \\| pipe" in sc.scorecard_markdown(_card("pass"))


def test_discover_cases(analysed_db):
    _session, cfg, _case = analysed_db
    assert sc.discover_cases(cfg) == ["tonbo"]  # govindah has a gold set but is not seeded here


def _cli(monkeypatch, settings, card, slugs=("x",)):
    monkeypatch.setattr("saakshya.cli.get_settings", lambda: settings)
    monkeypatch.setattr("saakshya.eval.scorecard.discover_cases", lambda _s: list(slugs))
    monkeypatch.setattr("saakshya.eval.scorecard.build_scorecard", lambda *a, **k: card)


def test_eval_all_exit_codes(settings, monkeypatch, tmp_path):
    out = tmp_path / "out"
    _cli(monkeypatch, settings, _card("pass", "info"))
    res = runner.invoke(app, ["eval", "all", "--out", str(out), "--no-determinism"])
    assert res.exit_code == 0, res.output  # info does not fail
    assert (out / "scorecard.json").is_file() and (out / "scorecard.md").is_file()
    _cli(monkeypatch, settings, _card("pass", "fail"))
    res = runner.invoke(app, ["eval", "all", "--out", str(out), "--no-determinism"])
    assert res.exit_code == 1 and "FAILED: x/i1" in res.output  # files are still written
    assert json.loads((out / "scorecard.json").read_text(encoding="utf-8"))["cases"]["x"]["items"][1]["status"] == "fail"
    _cli(monkeypatch, settings, _card("pass"), slugs=())
    res = runner.invoke(app, ["eval", "all", "--out", str(out)])
    assert res.exit_code == 2
    # the default out folder is storage/eval
    _cli(monkeypatch, settings, _card("pass"))
    assert runner.invoke(app, ["eval", "all"]).exit_code == 0
    assert (settings.storage_dir / "eval" / "scorecard.json").is_file()
