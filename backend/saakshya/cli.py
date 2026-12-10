import sys

import typer
import uvicorn
import yaml
from sqlalchemy import select

from saakshya.audit import verify_chain
from saakshya.db import init_db, make_engine, make_session_factory
from saakshya.models import Case
from saakshya.settings import get_settings

app = typer.Typer(help="Saakshya IPO-note automation", no_args_is_help=True)


@app.callback()
def _utf8_console() -> None:
    """Print ₹ and other non-ASCII text on Windows consoles (cp1252) instead of crashing."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


groundtruth_app = typer.Typer(help="Gold-set tools", no_args_is_help=True)
app.add_typer(groundtruth_app, name="groundtruth")


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the API server."""
    from saakshya.api.app import create_app

    uvicorn.run(create_app(), host=host, port=port)


@app.command("verify-audit")
def verify_audit(case: str | None = typer.Option(None, "--case", help="Case slug")) -> None:
    """Verify the audit hash chain; exit 1 on the first bad event."""
    settings = get_settings()
    engine = make_engine(settings.db_url)
    init_db(engine)
    with make_session_factory(engine)() as session:
        case_id = None
        if case is not None:
            case_id = session.scalar(select(Case.id).where(Case.slug == case))
            if case_id is None:
                typer.echo(f"Unknown case: {case}", err=True)
                raise typer.Exit(2)
        report = verify_chain(session, case_id)
    engine.dispose()
    if report.ok:
        typer.echo(f"ok ({report.checked} events)")
        return
    typer.echo(f"audit chain broken at event {report.first_bad_event_id}")
    raise typer.Exit(1)


@app.command()
def seed(
    slug: str,
    no_jobs: bool = typer.Option(False, "--no-jobs", help="Register only"),
    allow_missing: bool = typer.Option(
        False, "--allow-missing", help="Report missing required files and carry on (exit 0)"
    ),
) -> None:
    """Seed a case from data/cases/<slug>/manifest.yaml; exit 2 if required files are missing."""
    from saakshya.ingest.manifest import seed_case

    settings = get_settings()
    manifest_path = settings.data_dir / "cases" / slug / "manifest.yaml"
    if not manifest_path.is_file():
        typer.echo(f"No manifest at {manifest_path}", err=True)
        raise typer.Exit(2)
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.db_url)
    init_db(engine)
    with make_session_factory(engine)() as session:
        report = seed_case(session, settings, manifest_path, run_jobs=not no_jobs, allow_missing=allow_missing)
    engine.dispose()
    typer.echo(f"case {report.case_id}: registered {report.registered}")
    if report.case_drift:
        typer.echo(
            "WARNING: manifest differs from the stored case (not applied): "
            + ", ".join(report.case_drift),
            err=True,
        )
    for p in report.skipped_missing_optional:
        typer.echo(f"skipped optional (missing): {p}")
    for p in report.skipped_required_missing:
        typer.echo(f"skipped required (missing): {p}")
    for p in report.missing_required:
        typer.echo(f"MISSING required: {p}", err=True)
    if report.missing_required:
        raise typer.Exit(2)


@groundtruth_app.command("check")
def groundtruth_check(slug: str) -> None:
    """Run gates 1-2 over data/cases/<slug>/ground_truth.yaml; exit 1 on any failure."""
    from saakshya.groundtruth_check import run_check

    settings = get_settings()
    case_dir = settings.data_dir / "cases" / slug
    if not (case_dir / "ground_truth.yaml").is_file():
        typer.echo(f"No ground_truth.yaml in {case_dir}", err=True)
        raise typer.Exit(2)
    try:
        report = run_check(case_dir, settings.config_dir)
    except (OSError, ValueError, KeyError, yaml.YAMLError) as exc:
        typer.echo(f"INPUT problem: {exc}", err=True)
        raise typer.Exit(2) from exc
    for r in report.rows:
        typer.echo(f"{r.status:<26} {r.field_id:<40} {r.period or '-':<10} {r.detail}")
    for fid in report.unknown_ids:
        typer.echo(f"UNKNOWN field_id: {fid}", err=True)
    for msg in report.config_errors:
        typer.echo(f"CONFIG problem: {msg}", err=True)
    typer.echo("Metrics to define in Phase 3: " + ", ".join(report.metrics))
    typer.echo(
        f"{len(report.rows)} entries, {report.verified_count} verified, "
        f"critical coverage {report.coverage:.0%}, "
        f"{sum(r.status == 'PASS' for r in report.rows)} PASS, "
        f"{sum(r.status.startswith('FAIL') for r in report.rows)} FAIL, "
        f"{sum(r.status.startswith('SKIPPED') for r in report.rows)} skipped"
    )
    if not report.ok:
        raise typer.Exit(1)
