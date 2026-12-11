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
    assert runner.invoke(cli_app, ["analyse", "tonbo", "--run", "zzz"]).exit_code == 1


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
