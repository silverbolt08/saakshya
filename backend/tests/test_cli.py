from typer.testing import CliRunner

from pramaan.audit import append_event
from pramaan.cli import app
from pramaan.db import init_db, make_engine, make_session_factory

runner = CliRunner()


def test_verify_audit_ok_and_failure(settings, monkeypatch):
    monkeypatch.setattr("pramaan.cli.get_settings", lambda: settings)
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
