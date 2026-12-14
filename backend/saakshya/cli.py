import sys
from pathlib import Path

import typer
import uvicorn
import yaml
from sqlalchemy import select

from saakshya.audit import verify_chain
from saakshya.db import init_db, make_engine, make_session_factory
from saakshya.groundtruth import load_ground_truth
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
eval_app = typer.Typer(help="Evaluation against the gold set", no_args_is_help=True)
app.add_typer(eval_app, name="eval")
users_app = typer.Typer(help="Demo users", no_args_is_help=True)
app.add_typer(users_app, name="users")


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


PROVIDERS = ("ollama", "gemini", "replay", "none")
_MARK = {"pass": "✓", "fail": "✗", "n/a": "n/a"}


def _shown(value: str | None, unit: str | None) -> str:
    if value is None:
        return "-"
    if unit == "INR_crore":
        return f"₹{value} Cr"
    if unit == "INR_per_share":
        return f"₹{value}"
    if unit == "percent":
        return f"{value}%"
    return value


@app.command()
def extract(
    slug: str,
    provider: str | None = typer.Option(
        None, "--provider", help="ollama | gemini | replay | none (default: settings)"
    ),
    record: bool = typer.Option(False, "--record", help="Record LLM calls to data/replay"),
) -> None:
    """Extract and verify every catalog field for a case; print values with their gates."""
    import json

    from saakshya.llm import ResidencyError
    from saakshya.models import FieldCandidate, FieldValue
    from saakshya.pipeline.extract_job import run_extraction

    if provider is not None and provider not in PROVIDERS:
        typer.echo(f"Unknown provider {provider!r}; use one of {', '.join(PROVIDERS)}", err=True)
        raise typer.Exit(2)
    settings = get_settings()
    resolved = provider or settings.llm_provider
    if record and resolved in ("replay", "none"):
        typer.echo(f"--record does not apply to provider {resolved!r}", err=True)
        raise typer.Exit(2)
    if record:
        settings = settings.model_copy(update={"replay_mode": "record"})
    engine = make_engine(settings.db_url)
    init_db(engine)
    try:
        with make_session_factory(engine)() as session:
            if session.scalar(select(Case.id).where(Case.slug == slug)) is None:
                typer.echo(f"Unknown case: {slug}", err=True)
                raise typer.Exit(2)
            try:
                rep = run_extraction(session, settings, slug, provider)
            except ResidencyError as exc:
                typer.echo(f"REFUSED: {exc}", err=True)
                raise typer.Exit(1) from exc
            rows = session.execute(
                select(FieldValue, FieldCandidate.page_no)
                .outerjoin(FieldCandidate, FieldValue.candidate_id == FieldCandidate.id)
                .where(FieldValue.run_id == rep.run_id)
                .order_by(FieldValue.field_id, FieldValue.period)
            ).all()
            typer.echo(f"{'field':<45} {'period':<9} {'status':<10} {'value':<28} {'page':<6} gates")
            for v, page_no in rows:
                gates = "".join(_MARK.get(g["result"], "?") for g in json.loads(v.gates_json))
                unit = v.unit.value if v.unit is not None else None
                typer.echo(
                    f"{v.field_id:<45} {v.period or '-':<9} {v.status:<10} "
                    f"{_shown(v.value, unit)[:28]:<28} "
                    f"{f'p.{page_no}' if page_no is not None else '-':<6} {gates or '-'}"
                )
    finally:
        engine.dispose()
    typer.echo(
        f"run {rep.run_id}: {rep.seconds:.1f} s; "
        + ", ".join(f"{k} {n}" for k, n in rep.counts_by_status.items())
        + f"; gap hunt found {rep.gap_hunt_found}"
    )
    typer.echo(
        "candidates: " + ", ".join(f"{k} {n}" for k, n in rep.candidates_by_extractor.items())
    )


def _open_case(settings, slug: str):
    """Engine and session factory for a known case, else exit 2."""
    engine = make_engine(settings.db_url)
    init_db(engine)
    factory = make_session_factory(engine)
    with factory() as session:
        known = session.scalar(select(Case.id).where(Case.slug == slug)) is not None
    if not known:
        engine.dispose()
        typer.echo(f"Unknown case: {slug}", err=True)
        raise typer.Exit(2)
    return engine, factory


def _bid_option(bid: str | None):
    from saakshya.pipeline.analyse_job import parse_bid

    if bid is None:
        return None
    try:
        return parse_bid(bid)
    except ValueError as exc:
        typer.echo(f"Bad bid: {exc}", err=True)
        raise typer.Exit(2) from exc


def _echo_rules(report) -> None:
    for r in report.results:
        shown = f" [{r.measure_display}]" if r.measure_display else ""
        near = " (near limit)" if r.near_limit else ""
        typer.echo(f"  {r.rule_id:<14} {r.status:<14}{shown}{near}")
        for why in r.reasons:
            typer.echo(f"      {why}")
    note = " (provisional \u2013 rules not signed off)" if report.provisional else ""
    typer.echo(f"Conclusion: {report.conclusion}{note}")
    if report.interim_loss:
        typer.echo(f"Interim loss: {report.interim_loss}")


@app.command()
def analyse(
    slug: str,
    run: str | None = typer.Option(None, "--run", help="Extraction run id (default: latest finished)"),
    bid: str | None = typer.Option(None, "--bid", help="Proposed bid in INR crore"),
) -> None:
    """Compute metrics, check the policy and list exceptions; saved as one analysis run."""
    from collections import Counter

    from saakshya.pipeline.analyse_job import UnknownRunError, load_analysis, run_analysis

    amount = _bid_option(bid)
    settings = get_settings()
    engine, factory = _open_case(settings, slug)
    try:
        with factory() as session:
            try:
                row = run_analysis(
                    session, slug, extraction_run=run, bid=amount, settings=settings
                )
            except UnknownRunError as exc:
                typer.echo(str(exc), err=True)
                raise typer.Exit(2) from exc
            except ValueError as exc:
                typer.echo(str(exc), err=True)
                raise typer.Exit(1) from exc
            a = load_analysis(session, row.id)
    finally:
        engine.dispose()

    def counts(items):
        return ", ".join(f"{k} {n}" for k, n in sorted(Counter(items).items())) or "none"

    typer.echo(
        f"analysis {a.run.id} (extraction run {a.run.extraction_run_id}, "
        f"bid {a.run.bid_amount or 'none'})"
    )
    typer.echo(f"Facts: {counts(f.status for f in a.facts)}")
    for f in a.facts:
        if f.status == "CONFLICT":
            typer.echo(f"  CONFLICT {f.field_id} {f.period or '-'}: {'; '.join(f.reasons)}")
    typer.echo(f"Metrics: {counts(m.status for m in a.metrics)}")
    typer.echo("Rules:")
    _echo_rules(a.policy)
    typer.echo(
        "Exceptions: " + counts(f"{e.category}/{e.severity}" for _, e in a.exceptions)
        + f"; hard blocks {sum(e.hard_block for _, e in a.exceptions)}"
    )


@app.command()
def render(
    slug: str,
    analysis: str | None = typer.Option(None, "--analysis", help="Analysis id (default: latest)"),
    provider: str = typer.Option("replay", "--provider", help="replay | ollama | gemini | none"),
    record: bool = typer.Option(False, "--record", help="Record LLM calls to data/replay"),
) -> None:
    """Write the output pack (Working, IC Note, exception report, audit) as the next version."""
    import json

    from saakshya.llm import ResidencyError
    from saakshya.pipeline.render_job import render_outputs

    if provider not in PROVIDERS:
        typer.echo(f"Unknown provider {provider!r}; use one of {', '.join(PROVIDERS)}", err=True)
        raise typer.Exit(2)
    if record and provider in ("replay", "none"):
        typer.echo(f"--record does not apply to provider {provider!r}", err=True)
        raise typer.Exit(2)
    settings = get_settings()
    engine, factory = _open_case(settings, slug)
    try:
        with factory() as session:
            try:
                row = render_outputs(
                    session, slug, analysis_id=analysis, provider_name=provider,
                    record=record, settings=settings,
                )  # fmt: skip
            except (ValueError, ResidencyError) as exc:
                typer.echo(f"Render refused: {exc}", err=True)
                raise typer.Exit(1) from exc
            version, aid = row.version, row.analysis_id
    finally:
        engine.dispose()
    folder = settings.storage_dir / "outputs" / slug / f"v{version}"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    rc = manifest["recalc"]
    typer.echo(f"rendered {slug} v{version} from analysis {aid} -> {folder}")
    typer.echo(f"Recalc: {rc['checked']} checked, {rc['mismatches']} mismatches")
    for name, n in manifest["narratives"].items():
        typer.echo(f"  narrative {name}: {n['status']} (attempts {n['attempts']})")


@app.command()
def whatif(
    slug: str,
    bid: str = typer.Option(..., "--bid", help="Proposed bid in INR crore"),
) -> None:
    """Re-run the bid-dependent metrics and policy for another bid; audited, nothing saved."""
    from saakshya.pipeline.analyse_job import what_if

    amount = _bid_option(bid)
    settings = get_settings()
    engine, factory = _open_case(settings, slug)
    try:
        with factory() as session:
            try:
                report = what_if(session, slug, amount, actor="cli", settings=settings)
            except LookupError as exc:
                typer.echo(str(exc), err=True)
                raise typer.Exit(1) from exc
    finally:
        engine.dispose()
    typer.echo(f"What-if bid {amount:f} crore:")
    _echo_rules(report)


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
    for mid in report.unknown_metrics:
        typer.echo(f"UNKNOWN metric: {mid}", err=True)
    typer.echo(f"Metrics: {report.metrics_defined} defined")
    typer.echo(
        f"{len(report.rows)} entries, {report.verified_count} verified, "
        f"critical coverage {report.coverage:.0%}, "
        f"{sum(r.status == 'PASS' for r in report.rows)} PASS, "
        f"{sum(r.status.startswith('FAIL') for r in report.rows)} FAIL, "
        f"{sum(r.status.startswith('SKIPPED') for r in report.rows)} skipped"
    )
    if not report.ok:
        raise typer.Exit(1)


@eval_app.command("all")
def eval_all(
    out: str | None = typer.Option(None, "--out", help="Output folder (default storage/eval)"),
    no_determinism: bool = typer.Option(
        False, "--no-determinism", help="Skip the twice-replayed determinism check (slow)"
    ),
) -> None:
    """Score every seeded case against the rubric; write scorecard.json and scorecard.md.

    Exit 0 when no item failed (info items never fail), 1 when any item failed, 2 when there
    is nothing to score.
    """
    from saakshya.eval.scorecard import (
        build_scorecard,
        discover_cases,
        failed_items,
        write_scorecard,
    )

    settings = get_settings()
    slugs = discover_cases(settings)
    if not slugs:
        typer.echo("No seeded case with a ground_truth.yaml; run saakshya seed first.", err=True)
        raise typer.Exit(2)
    engine = make_engine(settings.db_url)
    try:
        with make_session_factory(engine)() as session:
            card = build_scorecard(session, settings, slugs, determinism=not no_determinism)
    finally:
        engine.dispose()
    jpath, mpath = write_scorecard(card, Path(out) if out else settings.storage_dir / "eval")
    for slug, body in card["cases"].items():
        typer.echo(f"{slug}{'' if card['gold_verified'][slug] else ' (UNVERIFIED GOLD)'}:")
        for it in body["items"]:
            typer.echo(f"  {it['status'].upper():<5} {it['label']}: {it['value']} (target {it['target']})")
    typer.echo(f"wrote {jpath} and {mpath}")
    failed = failed_items(card)
    if failed:
        typer.echo("FAILED: " + ", ".join(f"{s}/{i}" for s, i in failed), err=True)
        raise typer.Exit(1)


@eval_app.command("extraction")
def eval_extraction(
    slug: str,
    run: str | None = typer.Option(None, "--run", help="Run id (default: latest finished run)"),
    include_unverified: bool = typer.Option(
        False, "--include-unverified", help="Also score gold entries nobody has verified yet"
    ),
) -> None:
    """Score a run's field values against the gold set (verified entries only by default)."""
    from saakshya.eval.extraction import score_extraction

    settings = get_settings()
    gt_path = settings.data_dir / "cases" / slug / "ground_truth.yaml"
    if not gt_path.is_file():
        typer.echo(f"No ground_truth.yaml at {gt_path}", err=True)
        raise typer.Exit(2)
    try:
        gold = load_ground_truth(gt_path, slug)
    except (OSError, ValueError) as exc:
        typer.echo(f"INPUT problem: {exc}", err=True)
        raise typer.Exit(2) from exc
    engine = make_engine(settings.db_url)
    init_db(engine)
    try:
        with make_session_factory(engine)() as session:
            try:
                sc = score_extraction(
                    session, slug, run, gold, include_unverified=include_unverified
                )
            except ValueError as exc:
                typer.echo(str(exc), err=True)
                raise typer.Exit(2) from exc
    finally:
        engine.dispose()
    if include_unverified:
        typer.echo("UNVERIFIED GOLD: the answer key has not been hand-checked; treat as provisional.")
    if sc.n == 0:
        typer.echo(
            f"run {sc.run_id}: no verified gold entries to score. "
            "Pass --include-unverified to score against the unverified pre-fill."
        )
        return
    typer.echo(
        f"run {sc.run_id}: accuracy {sc.accuracy * 100:.1f}% ({sc.correct}/{sc.n} correct); "
        f"wrong {sc.wrong} (usable {sc.wrong_usable}, review {sc.wrong_review}); "
        f"flagged {sc.flagged}; missed {sc.missed}"
    )
    for cat, c in sorted(sc.by_category.items()):
        typer.echo(
            f"  {cat:<14} n {c['n']:<4} correct {c['correct']:<4} wrong {c['wrong']:<3} "
            f"flagged {c['flagged']:<3} missed {c['missed']}"
        )
    for w in sc.wrong_rows:
        typer.echo(
            f"  WRONG [{w.status}] {w.field_id} {w.period or '-'}: got {w.got!r}, gold {w.expected!r}"
        )


@users_app.command("sync")
def users_sync() -> None:
    """Insert or update the users in config/users.yaml (no-op when unchanged)."""
    from saakshya.auth import sync_users

    settings = get_settings()
    path = settings.config_dir / "users.yaml"
    if not path.is_file():
        typer.echo(f"No users file at {path}", err=True)
        raise typer.Exit(2)
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.db_url)
    init_db(engine)
    with make_session_factory(engine)() as session:
        changed = sync_users(session, path)
        session.commit()
    typer.echo(f"synced {len(changed)} user(s): {', '.join(changed) or '-'}")


@users_app.command("hash-password")
def users_hash_password() -> None:
    """Print a scrypt hash for a password read from the prompt (paste it into users.yaml)."""
    from saakshya.auth import hash_password

    typer.echo(hash_password(typer.prompt("Password", hide_input=True, confirmation_prompt=True)))
