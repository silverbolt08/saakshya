from typer.testing import CliRunner

from saakshya.audit import append_event
from saakshya.cli import app
from saakshya.db import init_db, make_engine, make_session_factory

runner = CliRunner()


def test_verify_audit_ok_and_failure(settings, monkeypatch):
    monkeypatch.setattr("saakshya.cli.get_settings", lambda: settings)
    eng = make_engine(settings.db_url)
    init_db(eng)
    with make_session_factory(eng)() as s:
        append_event(s, case_id=None, actor="t", action="a", entity_type="x", entity_id="1")
        s.commit()
    res = runner.invoke(app, ["verify-audit"])
    assert res.exit_code == 0 and "ok" in res.output
    with eng.begin() as c:
        c.exec_driver_sql("UPDATE audit_events SET actor='evil'")
    res = runner.invoke(app, ["verify-audit"])
    assert res.exit_code == 1
    eng.dispose()


def test_groundtruth_check_empty_tonbo(settings, monkeypatch):
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    monkeypatch.setattr(
        "saakshya.cli.get_settings",
        lambda: settings.model_copy(
            update={"data_dir": root / "data", "config_dir": root / "config"}
        ),
    )
    res = runner.invoke(app, ["groundtruth", "check", "tonbo"])
    assert res.exit_code == 0, res.output
    assert "coverage" in res.output.lower()
    res = runner.invoke(app, ["groundtruth", "check", "nope"])
    assert res.exit_code == 2
