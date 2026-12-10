import shutil
from pathlib import Path

import pytest
import yaml
from sqlalchemy import func, select

from saakshya.ingest.manifest import load_manifest, seed_case
from saakshya.models import Case, Document
from tests.fixtures.pdfs import make_text_pdf

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config"

HEADER = {
    "slug": "demo",
    "issuer_name": "Demo Ltd",
    "issue_profile": "mainboard",
    "lifecycle_stage": "post_anchor",
    "as_of": "2026-10-14T18:00:00+05:30",
}
RHP = {
    "path": "public/rhp.pdf",
    "meta": {"doc_type": "rhp", "source_owner": "Issuer", "confidentiality": "public"},
}
RATING = {
    "path": "public/rating_rationale.pdf",
    "optional": True,
    "meta": {"doc_type": "rating_rationale", "source_owner": "CRISIL", "confidentiality": "public"},
}


@pytest.fixture(autouse=True)
def hierarchy_config(settings):
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO_CONFIG / "source_hierarchy.yaml", settings.config_dir)
    shutil.copy(REPO_CONFIG / "rhp_sections.yaml", settings.config_dir)


def _write(tmp_path, docs) -> Path:
    case_dir = tmp_path / "case"
    case_dir.mkdir(exist_ok=True)
    path = case_dir / "manifest.yaml"
    path.write_text(yaml.safe_dump({**HEADER, "documents": docs}), encoding="utf-8")
    return path


def _pdf(tmp_path, rel: str, text: str = "hello") -> None:
    p = tmp_path / "case" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    make_text_pdf(p, [text])


def test_seed_registers_all_present_files(session, settings, tmp_path):
    _pdf(tmp_path, "public/rhp.pdf")
    manifest = _write(tmp_path, [RHP, RATING])
    report = seed_case(session, settings, manifest)
    assert report.registered == 1
    assert report.skipped_missing_optional == ["public/rating_rationale.pdf"]
    assert report.missing_required == []
    case = session.get(Case, report.case_id)
    assert case.as_of.hour == 12 and case.as_of.minute == 30 and case.as_of.tzinfo is None


def test_seed_is_idempotent(session, settings, tmp_path):
    _pdf(tmp_path, "public/rhp.pdf")
    manifest = _write(tmp_path, [RHP])
    first = seed_case(session, settings, manifest)
    count = session.scalar(select(func.count()).select_from(Document))
    second = seed_case(session, settings, manifest)
    assert session.scalar(select(func.count()).select_from(Case)) == 1
    assert session.scalar(select(func.count()).select_from(Document)) == count == 1
    assert (first.registered, second.registered) == (1, 0)
    assert second.case_id == first.case_id


def test_missing_required_reported(session, settings, tmp_path):
    manifest = _write(tmp_path, [RHP])
    report = seed_case(session, settings, manifest)
    assert report.missing_required == ["public/rhp.pdf"]
    assert report.registered == 0


def test_runs_ingest_jobs(session, settings, tmp_path):
    _pdf(tmp_path, "public/rhp.pdf")
    report = seed_case(session, settings, _write(tmp_path, [RHP]))
    doc = session.scalars(select(Document).where(Document.case_id == report.case_id)).one()
    assert doc.parse_status.value in ("parsed", "failed")
    assert doc.page_count == 1


def test_xlsx_registered_not_parsed(session, settings, tmp_path):
    x = tmp_path / "case" / "synthetic" / "cme.xlsx"
    x.parent.mkdir(parents=True)
    x.write_bytes(b"PK fake xlsx")
    entry = {
        "path": "synthetic/cme.xlsx",
        "meta": {
            "doc_type": "cme_summary",
            "source_owner": "Bank",
            "confidentiality": "confidential",
            "is_synthetic": True,
        },
    }
    report = seed_case(session, settings, _write(tmp_path, [entry]))
    doc = session.scalars(select(Document).where(Document.case_id == report.case_id)).one()
    assert doc.parse_status.value == "parsed" and doc.page_count is None


def test_snapshot_glob_uses_sidecars(session, settings, tmp_path):
    entry = {
        "path": "public/snapshots/*.pdf",
        "meta": {"doc_type": "market_snapshot", "source_owner": "NSE", "confidentiality": "public"},
    }
    _pdf(tmp_path, "public/snapshots/a.pdf", "a")
    _pdf(tmp_path, "public/snapshots/b.pdf", "b")
    sidecar = tmp_path / "case" / "public/snapshots/a.pdf.meta.yaml"
    sidecar.write_text(
        "retrieved_at: 2026-10-14T10:00:00+05:30\nsource_url: https://example.com/a\n",
        encoding="utf-8",
    )
    report = seed_case(session, settings, _write(tmp_path, [entry]))
    assert report.registered == 1
    assert report.missing_required == ["public/snapshots/b.pdf"]
    doc = session.scalars(select(Document).where(Document.case_id == report.case_id)).one()
    assert doc.source_url == "https://example.com/a"
    assert doc.retrieved_at.hour == 4 and doc.retrieved_at.minute == 30


def test_load_tonbo_manifest():
    path = Path(__file__).resolve().parents[2] / "data" / "cases" / "tonbo" / "manifest.yaml"
    m = load_manifest(path)
    assert m.slug == "tonbo" and len(m.documents) == 10
    nse = next(d for d in m.documents if d.path == "public/nse_issue_information.pdf")
    assert nse.meta.doc_type.value == "exchange_filing" and not nse.from_sidecar
    assert nse.meta.source_owner == "NSE"


def test_cli_seed_exit_codes(settings, monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from saakshya.cli import app

    monkeypatch.setattr("saakshya.cli.get_settings", lambda: settings)
    runner = CliRunner()
    assert runner.invoke(app, ["seed", "nope"]).exit_code == 2
    case_dir = settings.data_dir / "cases" / "demo"
    case_dir.mkdir(parents=True)
    (case_dir / "manifest.yaml").write_text(
        yaml.safe_dump({**HEADER, "documents": [RHP]}), encoding="utf-8"
    )
    assert runner.invoke(app, ["seed", "demo"]).exit_code == 2
    (case_dir / "public").mkdir()
    make_text_pdf(case_dir / "public" / "rhp.pdf", ["x"])
    res = runner.invoke(app, ["seed", "demo"])
    assert res.exit_code == 0 and "registered 1" in res.output


SNAP = {
    "path": "public/nse.pdf",
    "meta": {"doc_type": "market_snapshot", "source_owner": "NSE", "confidentiality": "public"},
}


def test_snapshot_without_sidecar_fails_closed_then_uses_sidecar(session, settings, tmp_path):
    _pdf(tmp_path, "public/nse.pdf")
    manifest = _write(tmp_path, [SNAP])
    report = seed_case(session, settings, manifest)
    assert report.missing_required == ["public/nse.pdf"] and report.registered == 0
    (tmp_path / "case" / "public" / "nse.pdf.meta.yaml").write_text(
        "retrieved_at: 2026-10-14T10:00:00+05:30\nsource_url: https://example.com/n\n",
        encoding="utf-8",
    )
    report = seed_case(session, settings, manifest)
    assert report.registered == 1 and report.missing_required == []
    doc = session.scalars(select(Document).where(Document.case_id == report.case_id)).one()
    assert doc.source_url == "https://example.com/n"
    assert doc.retrieved_at.hour == 4 and doc.retrieved_at.minute == 30


@pytest.mark.parametrize("content", ["a: [unclosed\n", "- just\n- a list\n"])
def test_malformed_sidecar_reported_missing(session, settings, tmp_path, content):
    _pdf(tmp_path, "public/nse.pdf")
    (tmp_path / "case" / "public" / "nse.pdf.meta.yaml").write_text(content, encoding="utf-8")
    report = seed_case(session, settings, _write(tmp_path, [SNAP]))
    assert report.missing_required == ["public/nse.pdf"] and report.registered == 0


def test_reseed_retries_pending_documents(session, settings, tmp_path):
    _pdf(tmp_path, "public/rhp.pdf")
    manifest = _write(tmp_path, [RHP])
    first = seed_case(session, settings, manifest, run_jobs=False)
    doc = session.scalars(select(Document).where(Document.case_id == first.case_id)).one()
    assert doc.parse_status.value == "pending"
    second = seed_case(session, settings, manifest)
    session.refresh(doc)
    assert second.registered == 0
    assert doc.parse_status.value == "parsed" and doc.page_count == 1


def test_naive_manifest_as_of_rejected(tmp_path):
    path = tmp_path / "manifest.yaml"
    path.write_text(
        yaml.safe_dump({**HEADER, "as_of": "2026-10-14T18:00:00", "documents": []}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="timezone"):
        load_manifest(path)


def test_naive_sidecar_timestamp_reported_missing(session, settings, tmp_path):
    _pdf(tmp_path, "public/nse.pdf")
    (tmp_path / "case" / "public" / "nse.pdf.meta.yaml").write_text(
        "retrieved_at: 2026-10-14T10:00:00\nsource_url: https://example.com/n\n", encoding="utf-8"
    )
    report = seed_case(session, settings, _write(tmp_path, [SNAP]))
    assert report.missing_required == ["public/nse.pdf"] and report.registered == 0


def test_sidecar_in_cp1252_reported_missing(session, settings, tmp_path):
    _pdf(tmp_path, "public/nse.pdf")
    (tmp_path / "case" / "public" / "nse.pdf.meta.yaml").write_bytes(
        "retrieved_at: 2026-10-14T10:00:00+05:30\nsource_url: https://example.com/café\n".encode(
            "cp1252"
        )
    )
    report = seed_case(session, settings, _write(tmp_path, [SNAP]))
    assert report.missing_required == ["public/nse.pdf"] and report.registered == 0


def test_reseed_reports_case_drift_without_mutating(session, settings, tmp_path):
    _pdf(tmp_path, "public/rhp.pdf")
    manifest = _write(tmp_path, [RHP])
    first = seed_case(session, settings, manifest, run_jobs=False)
    assert first.case_drift == []
    manifest.write_text(
        yaml.safe_dump(
            {
                **HEADER,
                "issuer_name": "Renamed Ltd",
                "lifecycle_stage": "post_listing",
                "as_of": "2026-10-20T18:00:00+05:30",
                "documents": [RHP],
            }
        ),
        encoding="utf-8",
    )
    second = seed_case(session, settings, manifest, run_jobs=False)
    assert sorted(second.case_drift) == ["as_of", "issuer_name", "lifecycle_stage"]
    case = session.get(Case, first.case_id)
    session.refresh(case)
    assert case.issuer_name == "Demo Ltd" and case.lifecycle_stage.value == "post_anchor"


def test_cli_seed_warns_on_case_drift(settings, monkeypatch):
    from typer.testing import CliRunner

    from saakshya.cli import app

    monkeypatch.setattr("saakshya.cli.get_settings", lambda: settings)
    case_dir = settings.data_dir / "cases" / "demo"
    (case_dir / "public").mkdir(parents=True)
    make_text_pdf(case_dir / "public" / "rhp.pdf", ["x"])
    path = case_dir / "manifest.yaml"
    path.write_text(yaml.safe_dump({**HEADER, "documents": [RHP]}), encoding="utf-8")
    runner = CliRunner()
    assert runner.invoke(app, ["seed", "demo", "--no-jobs"]).exit_code == 0
    path.write_text(
        yaml.safe_dump({**HEADER, "issuer_name": "Renamed", "documents": [RHP]}), encoding="utf-8"
    )
    res = runner.invoke(app, ["seed", "demo", "--no-jobs"])
    assert res.exit_code == 0
    assert "WARNING" in res.output and "issuer_name" in res.output


def test_seed_allow_missing_cli(settings, monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from saakshya.cli import app

    monkeypatch.setattr("saakshya.cli.get_settings", lambda: settings)
    runner = CliRunner()
    case_dir = settings.data_dir / "cases" / "demo"
    (case_dir / "public").mkdir(parents=True)
    anchor = {
        "path": "public/anchor.pdf",
        "meta": {"doc_type": "market_snapshot", "source_owner": "BSE", "confidentiality": "public",
                 "retrieved_at": "2026-10-14T00:00:00+00:00", "source_url": "https://x.test/a"},
    }
    (case_dir / "manifest.yaml").write_text(
        yaml.safe_dump({**HEADER, "documents": [RHP, anchor]}), encoding="utf-8"
    )
    make_text_pdf(case_dir / "public" / "rhp.pdf", ["x"])
    assert runner.invoke(app, ["seed", "demo"]).exit_code == 2
    res = runner.invoke(app, ["seed", "demo", "--allow-missing"])
    assert res.exit_code == 0, res.output
    assert "skipped required (missing): public/anchor.pdf" in res.output
    assert "MISSING required" not in res.output


def test_seed_case_allow_missing_flag(session, settings, tmp_path):
    _pdf(tmp_path, "public/rhp.pdf")
    other = {**RHP, "path": "public/other.pdf"}
    manifest = _write(tmp_path, [RHP, other])
    report = seed_case(session, settings, manifest, allow_missing=True)
    assert report.registered == 1
    assert report.missing_required == []
    assert report.skipped_required_missing == ["public/other.pdf"]
