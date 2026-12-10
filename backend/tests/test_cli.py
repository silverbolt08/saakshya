from pathlib import Path

import yaml
from typer.testing import CliRunner

from saakshya.audit import append_event
from saakshya.cli import app
from saakshya.db import init_db, make_engine, make_session_factory

runner = CliRunner()
ROOT = Path(__file__).resolve().parents[2]


def _use_dirs(settings, monkeypatch, data_dir):
    monkeypatch.setattr(
        "saakshya.cli.get_settings",
        lambda: settings.model_copy(update={"data_dir": data_dir, "config_dir": ROOT / "config"}),
    )


def _case(tmp_path, *, manifest=True, gold=None):
    case = tmp_path / "data" / "cases" / "c"
    case.mkdir(parents=True)
    if manifest is not False:
        m = {"slug": "c", "issue_profile": "mainboard", "documents": []}
        if manifest == "no_profile":
            del m["issue_profile"]
        (case / "manifest.yaml").write_text(yaml.safe_dump(m), encoding="utf-8")
    (case / "ground_truth.yaml").write_text(
        gold if gold is not None else yaml.safe_dump({"case": "c", "entries": []}),
        encoding="utf-8",
    )
    return tmp_path / "data"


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


def test_groundtruth_check_real_tonbo_passes(settings, monkeypatch):
    _use_dirs(settings, monkeypatch, ROOT / "data")
    res = runner.invoke(app, ["groundtruth", "check", "tonbo"])
    assert res.exit_code == 0, res.output
    assert "coverage" in res.output.lower()
    res = runner.invoke(app, ["groundtruth", "check", "nope"])
    assert res.exit_code == 2


def test_groundtruth_check_missing_manifest_exits_2(settings, monkeypatch, tmp_path):
    _use_dirs(settings, monkeypatch, _case(tmp_path, manifest=False))
    res = runner.invoke(app, ["groundtruth", "check", "c"])
    assert res.exit_code == 2 and "INPUT problem" in res.output


def test_groundtruth_check_invalid_yaml_exits_2(settings, monkeypatch, tmp_path):
    _use_dirs(settings, monkeypatch, _case(tmp_path, gold="entries: [unclosed\n"))
    res = runner.invoke(app, ["groundtruth", "check", "c"])
    assert res.exit_code == 2 and "INPUT problem" in res.output


def test_groundtruth_check_manifest_without_profile_exits_2(settings, monkeypatch, tmp_path):
    _use_dirs(settings, monkeypatch, _case(tmp_path, manifest="no_profile"))
    res = runner.invoke(app, ["groundtruth", "check", "c"])
    assert res.exit_code == 2 and "INPUT problem" in res.output


def test_groundtruth_check_failing_gold_exits_1(settings, monkeypatch, tmp_path):
    gold = yaml.safe_dump(
        {
            "case": "c",
            "entries": [
                {
                    "field_id": "issue.ofs_shares",
                    "value": "1",
                    "unit": "shares",
                    "doc_type": "rhp",
                    "page": 1,
                    "quote": "Offer for Sale of up to 1 Equity Shares",
                    "doc_path": "rhp.pdf",
                }
            ],
        }
    )
    data = _case(tmp_path, gold=gold)
    import pymupdf

    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "Offer for Sale of up to 2 Equity Shares")
    pdf.save(data / "cases" / "c" / "rhp.pdf")
    _use_dirs(settings, monkeypatch, data)
    res = runner.invoke(app, ["groundtruth", "check", "c"])
    assert res.exit_code == 1, res.output
    assert "FAIL_GATE1" in res.output
