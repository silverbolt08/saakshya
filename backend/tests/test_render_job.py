# ruff: noqa: F811, RUF059
import hashlib
import json

import pytest
from sqlalchemy import func, select
from typer.testing import CliRunner

from saakshya import cli
from saakshya.audit import verify_chain
from saakshya.models import AuditEvent, OutputVersion
from saakshya.pipeline import render_job
from saakshya.pipeline.analyse_job import run_analysis
from saakshya.pipeline.render_job import RenderError, render_outputs
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401

FILES = (
    "IPO_Working_v{n}.xlsx", "IC_Note_v{n}.docx", "IC_Note_v{n}.pdf", "IC_Note_v{n}.json",
    "Exceptions_v{n}.pdf",
    "Exceptions_v{n}.json", "Audit_v{n}.csv", "Audit_v{n}.json", "manifest.json",
)  # fmt: skip


def _render(db, **kw):
    session, cfg, _ = db
    return render_outputs(session, "tonbo", provider_name="none", settings=cfg, **kw)


def _rendered_events(session):
    return list(session.scalars(select(AuditEvent).where(AuditEvent.action == "output.rendered")))


def test_render_creates_v1_then_v2_without_overwrite(analysed_db):
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    v1 = _render(analysed_db)
    first = (cfg.storage_dir / "outputs/tonbo/v1/IC_Note_v1.docx").read_bytes()
    v2 = _render(analysed_db)
    assert (v1.version, v2.version) == (1, 2)
    base = cfg.storage_dir / "outputs/tonbo"
    for n in (1, 2):
        for f in FILES:
            assert (base / f"v{n}" / f.format(n=n)).is_file(), f
    assert (base / "v1/IC_Note_v1.docx").read_bytes() == first
    assert not [p for p in base.iterdir() if p.name.startswith(".tmp")]
    assert len(_rendered_events(session)) == 2 and verify_chain(session).ok


def test_orphan_version_folder_is_skipped_and_untouched(analysed_db):
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    orphan = cfg.storage_dir / "outputs/tonbo/v1"
    orphan.mkdir(parents=True)
    (orphan / "keep.txt").write_bytes(b"orphan")
    row = _render(analysed_db)
    assert row.version == 2
    assert (orphan / "keep.txt").read_bytes() == b"orphan"
    after = json.loads(_rendered_events(session)[0].after_json)
    assert after["orphans"] == ["v1"]


def test_concurrent_version_insert_is_a_render_error(analysed_db, monkeypatch):
    from sqlalchemy.exc import IntegrityError

    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    real = session.commit

    def boom():
        raise IntegrityError("insert", {}, Exception("UNIQUE constraint failed"))

    monkeypatch.setattr(session, "commit", boom)
    with pytest.raises(RenderError, match="concurrent render; retry"):
        _render(analysed_db)
    monkeypatch.setattr(session, "commit", real)
    assert not _rendered_events(session)
    base = cfg.storage_dir / "outputs/tonbo"
    assert not any(base.iterdir())


def test_recalc_mismatch_refuses_render(analysed_db, monkeypatch):
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)

    class Bad:
        checked, mismatches = 3, [("Sheet!A1", "1", "2")]

    monkeypatch.setattr(render_job, "verify_recalc", lambda *a, **k: Bad())
    with pytest.raises(RenderError, match="recalculation mismatch"):
        _render(analysed_db)
    assert session.scalar(select(func.count()).select_from(OutputVersion)) == 0
    assert not _rendered_events(session)
    base = cfg.storage_dir / "outputs/tonbo"
    assert not base.exists() or not any(base.iterdir())
    monkeypatch.undo()
    assert _render(analysed_db).version == 1  # a refusal does not burn the number


def test_late_failure_leaves_nothing(analysed_db, monkeypatch):
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(render_job, "write_audit_json", boom)  # after the event is appended
    with pytest.raises(RuntimeError):
        _render(analysed_db)
    assert not _rendered_events(session)
    assert session.scalar(select(func.count()).select_from(OutputVersion)) == 0
    base = cfg.storage_dir / "outputs/tonbo"
    assert not base.exists() or not any(base.iterdir())
    assert verify_chain(session).ok


def test_manifest_hashes_match_files(analysed_db):
    session, cfg, case = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    row = _render(analysed_db)
    folder = cfg.storage_dir / "outputs/tonbo/v1"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["recalc"]["mismatches"] == 0 and manifest["recalc"]["checked"] > 0
    assert "after the output.rendered event" in manifest["note"]
    listed = [*manifest["files"], *manifest["audit_files"]]
    for e in listed:
        data = (folder / e["name"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == e["sha256"] and len(data) == e["bytes"]
    stored = {e["name"]: e["sha256"] for e in json.loads(row.files_json)}
    full = {f.format(n=1) for f in FILES}
    assert set(stored) == full | {f"internal/{n}" for n in full - {"manifest.json"}}
    for name, sha in stored.items():
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == sha
    ev = _rendered_events(session)[0]
    after = json.loads(ev.after_json)
    assert after["version"] == 1 and after["analysis_id"] == row.analysis_id
    assert all(stored[n] == h for n, h in after["files"].items())
    audit = json.loads((folder / "Audit_v1.json").read_text(encoding="utf-8"))
    assert audit["chain_ok"] is True
    assert any(e["action"] == "output.rendered" for e in audit["events"])


def test_output_version_is_append_only(analysed_db):
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    row = _render(analysed_db)
    row.provider = "x"
    with pytest.raises(Exception, match="append-only"):
        session.commit()
    session.rollback()


def test_render_needs_analysis(analysed_db, monkeypatch):
    session, cfg, _ = analysed_db
    with pytest.raises(ValueError, match="tonbo"):
        _render(analysed_db)
    monkeypatch.setattr(cli, "get_settings", lambda: cfg)
    res = CliRunner().invoke(cli.app, ["render", "tonbo", "--provider", "none"])
    assert res.exit_code == 1 and "tonbo" in res.output


def test_cli_render_prints_summary(analysed_db, monkeypatch):
    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    monkeypatch.setattr(cli, "get_settings", lambda: cfg)
    res = CliRunner().invoke(cli.app, ["render", "tonbo", "--provider", "none"])
    assert res.exit_code == 0, res.output
    assert "v1" in res.output and "0 mismatches" in res.output and "narrative" in res.output
    bad = CliRunner().invoke(cli.app, ["render", "tonbo", "--provider", "nope"])
    assert bad.exit_code == 2


def test_sweep_keeps_fresh_tmp_and_removes_old(analysed_db):
    import os
    import time

    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    base = cfg.storage_dir / "outputs/tonbo"
    fresh, old = base / ".tmp-v7-fresh000", base / ".tmp-v8-old00000"
    fresh.mkdir(parents=True)
    old.mkdir()
    past = time.time() - 2 * 3600
    os.utime(old, (past, past))
    _render(analysed_db)
    assert fresh.exists() and not old.exists()


def test_missing_tmp_at_rename_is_a_render_error(analysed_db, monkeypatch):
    from pathlib import Path

    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)

    def gone(self, target):
        raise FileNotFoundError("tmp vanished")

    monkeypatch.setattr(Path, "rename", gone)
    with pytest.raises(RenderError, match="concurrent render; retry"):
        _render(analysed_db)
    monkeypatch.undo()
    assert not _rendered_events(session)
    assert session.scalar(select(func.count()).select_from(OutputVersion)) == 0
    base = cfg.storage_dir / "outputs/tonbo"
    assert not any(p.name.startswith(".tmp") or p.name == "v1" for p in base.iterdir())


def test_caller_owned_transaction_survives_render_failure(analysed_db, monkeypatch):
    from saakshya.audit import append_event

    session, cfg, case = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    append_event(session, case_id=case.id, actor="me", action="test.pending",
                 entity_type="t", entity_id="1")  # fmt: skip
    assert session.in_transaction()

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(render_job, "write_audit_json", boom)
    with pytest.raises(RuntimeError):
        _render(analysed_db)
    session.commit()
    actions = [e.action for e in session.scalars(select(AuditEvent))]
    assert "test.pending" in actions and "output.rendered" not in actions
    assert verify_chain(session).ok
