import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from typer.testing import CliRunner

from saakshya.api.app import create_app
from saakshya.audit import verify_chain
from saakshya.cli import app as cli_app
from saakshya.models import AnalysisRun, AuditEvent, MetricRow
from saakshya.pipeline.analyse_job import run_analysis, what_if
from tests.conftest import login
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)

runner = CliRunner()


def _events(session):
    return list(session.scalars(select(AuditEvent).where(AuditEvent.action == "policy.what_if")))


def _rule(report, rid="IP/EQ/4.3.1"):
    return next(r for r in report.results if r.rule_id == rid)


def test_whatif_writes_one_audit_event(analysed_db):  # noqa: F811
    session, cfg, _ = analysed_db
    run = run_analysis(session, "tonbo", settings=cfg)
    n_metrics = session.scalar(select(func.count()).select_from(MetricRow))
    rep = what_if(session, "tonbo", Decimal(15), actor="tester", settings=cfg)
    assert _rule(rep).status == "FAIL"
    ev = _events(session)
    assert len(ev) == 1 and ev[0].actor == "tester" and ev[0].entity_id == run.id
    after = json.loads(ev[0].after_json)
    assert after["bid_amount"] == "15"
    assert after["statuses"]["IP/EQ/4.3.1"] == "FAIL"
    assert after["conclusion"] == rep.conclusion
    # the persisted analysis is untouched
    assert session.scalar(select(func.count()).select_from(AnalysisRun)) == 1
    assert session.scalar(select(func.count()).select_from(MetricRow)) == n_metrics
    assert session.get(AnalysisRun, run.id).bid_amount is None
    assert verify_chain(session).ok


def test_whatif_bid_10_passes_with_near_limit(analysed_db):  # noqa: F811
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    r = _rule(what_if(session, "tonbo", "10", actor="t", settings=cfg))
    assert r.status == "PASS" and r.near_limit


@pytest.mark.parametrize("bad", ["0", "-5", "abc", "NaN", "Infinity", ""])
def test_whatif_rejects_bad_bid(analysed_db, bad):  # noqa: F811
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    with pytest.raises(ValueError):
        what_if(session, "tonbo", bad, actor="t", settings=cfg)
    with pytest.raises(ValueError):
        what_if(session, "tonbo", 15.0, actor="t", settings=cfg)  # a float is never a bid
    assert _events(session) == []


def test_whatif_needs_an_analysis(analysed_db):  # noqa: F811
    session, cfg, _ = analysed_db
    with pytest.raises(LookupError, match="analyse"):
        what_if(session, "tonbo", "10", actor="t", settings=cfg)
    assert _events(session) == []


def test_whatif_cli(analysed_db, monkeypatch):  # noqa: F811
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    monkeypatch.setattr("saakshya.cli.get_settings", lambda: cfg)
    res = runner.invoke(cli_app, ["whatif", "tonbo", "--bid", "15"])
    assert res.exit_code == 0, res.output
    assert "IP/EQ/4.3.1" in res.output and "FAIL" in res.output and "provisional" in res.output
    for bad in ("0", "abc"):
        assert runner.invoke(cli_app, ["whatif", "tonbo", "--bid", bad]).exit_code == 2
    assert runner.invoke(cli_app, ["whatif", "nope", "--bid", "5"]).exit_code == 2
    with session.bind.connect() as c:
        n = c.exec_driver_sql(
            "SELECT count(*) FROM audit_events WHERE action='policy.what_if'"
        ).scalar()
    assert n == 1


def test_analyse_cli(analysed_db, monkeypatch):  # noqa: F811
    _session, cfg, _ = analysed_db
    monkeypatch.setattr("saakshya.cli.get_settings", lambda: cfg)
    res = runner.invoke(cli_app, ["analyse", "tonbo", "--bid", "10"])
    assert res.exit_code == 0, res.output
    for want in ("Facts:", "Metrics:", "IP/EQ/4.3.1", "Conclusion: BLOCKED", "provisional",
                 "Exceptions:", "policy_breach/high"):  # fmt: skip
        assert want in res.output, want
    assert runner.invoke(cli_app, ["analyse", "tonbo", "--bid", "x"]).exit_code == 2
    assert runner.invoke(cli_app, ["analyse", "nope"]).exit_code == 2
    assert runner.invoke(cli_app, ["analyse", "tonbo", "--run", "zzz"]).exit_code == 2


def test_analyse_cli_without_extraction_exits_1(session, real_cfg, monkeypatch):  # noqa: F811
    from datetime import datetime

    from saakshya.domain import IssueProfile, LifecycleStage
    from saakshya.models import Case

    session.add(Case(slug="tonbo", issuer_name="T", issue_profile=IssueProfile.mainboard,
                     lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14)))  # fmt: skip
    session.commit()
    monkeypatch.setattr("saakshya.cli.get_settings", lambda: real_cfg)
    assert runner.invoke(cli_app, ["analyse", "tonbo"]).exit_code == 1


def test_whatif_api(analysed_db):  # noqa: F811
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    with TestClient(create_app(cfg)) as client:
        assert client.post("/cases/tonbo/what-if", json={"bid_amount": "15"}).status_code == 401
        login(client, "asha.analyst")
        r = client.post("/cases/tonbo/what-if", json={"bid_amount": "15"})
        assert r.status_code == 200, r.text
        body = r.json()
        by = {x["rule_id"]: x for x in body["results"]}
        assert by["IP/EQ/4.3.1"]["status"] == "FAIL"
        assert body["conclusion"] == "BLOCKED" and body["provisional"] is True
        for bad in ("0", "-5", "abc"):
            assert client.post("/cases/tonbo/what-if", json={"bid_amount": bad}).status_code == 422
        assert client.post("/cases/tonbo/what-if", json={"bid_amount": 15}).status_code == 422
        assert client.post("/cases/nope/what-if", json={"bid_amount": "15"}).status_code == 404
    assert len(_events(session)) == 1


def test_bid_format():
    from saakshya.pipeline.analyse_job import parse_bid

    for bad in ("1e3", "1e999999", "-5", "0", "10.123", "1000000", " 10", "1 0", "+5", "0.00", ".5",
                "10\n", "\u0661\u0660", "\uff11\uff10", "1\u06f05"):
        with pytest.raises(ValueError):
            parse_bid(bad)
    assert parse_bid("10") == Decimal(10) and parse_bid("15.5") == Decimal("15.5")
    assert parse_bid("999999.99") == Decimal("999999.99")


def test_whatif_unchanged_inputs_no_reason(analysed_db):  # noqa: F811
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    rep = what_if(session, "tonbo", "10", actor="t", settings=cfg)
    assert not any("inputs changed" in r for r in rep.reasons)
    assert _rule(rep).status == "PASS"
    fin = session.scalars(select(AuditEvent).where(AuditEvent.action == "analysis.finished")).one()
    keys = {"cme_document_id", "cme_sha256", "cme_as_on", "policy_rules_sha256",
            "policy_signed_off", "metrics_sha256", "analysis_cfg_sha256"}  # fmt: skip
    assert set(json.loads(fin.after_json)["inputs"]) == keys
    assert json.loads(_events(session)[0].after_json)["inputs"] == json.loads(fin.after_json)["inputs"]


def test_whatif_changed_cme_forces_manual_review(analysed_db):  # noqa: F811
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    p = cfg.storage_dir / "cme.xlsx"
    p.write_bytes(p.read_bytes() + b"\0")  # trailing bytes: still a valid xlsx, new hash
    rep = what_if(session, "tonbo", "10", actor="t", settings=cfg)
    r = _rule(rep)
    assert r.status == "MANUAL_REVIEW" and any("inputs changed since analysis" in x for x in r.reasons)
    assert rep.conclusion == "BLOCKED"
    assert any("inputs changed since analysis" in x and "cme_sha256" in x for x in rep.reasons)
    after = json.loads(_events(session)[0].after_json)
    assert "cme_sha256" in after["inputs_changed"]
    # a rule that does not read the CME is not touched by a CME change
    assert _rule(rep, "IP/EQ/5.1.1").status == "CONDITIONAL"


def test_whatif_changed_policy_config_flags_all_rules(analysed_db, tmp_path):  # noqa: F811
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    cfg2 = cfg.model_copy(update={"data_dir": tmp_path / "data"})
    case_dir = tmp_path / "data" / "cases" / "tonbo"
    case_dir.mkdir(parents=True)
    src = cfg.data_dir / "cases" / "tonbo" / "analysis.yaml"
    (case_dir / "analysis.yaml").write_text(src.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    rep = what_if(session, "tonbo", "10", actor="t", settings=cfg2)
    assert all(r.status == "MANUAL_REVIEW" for r in rep.results)
    assert "analysis_cfg_sha256" in json.loads(_events(session)[0].after_json)["inputs_changed"]
