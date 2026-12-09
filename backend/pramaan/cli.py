import typer
import uvicorn
from sqlalchemy import select

from pramaan.audit import verify_chain
from pramaan.db import init_db, make_engine, make_session_factory
from pramaan.models import Case
from pramaan.settings import get_settings

app = typer.Typer(help="Pramaan IPO-note automation", no_args_is_help=True)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the API server."""
    from pramaan.api.app import create_app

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
