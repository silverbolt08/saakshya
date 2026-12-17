from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from saakshya.audit import append_event
from saakshya.db import init_db, make_engine, make_session_factory
from saakshya.domain import ParseStatus
from saakshya.models import Document
from saakshya.settings import Settings, get_settings

INTERRUPTED_ERROR = "interrupted (process restarted)"


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def sweep_interrupted_parses(session_factory: sessionmaker[Session]) -> int:
    """Mark documents left in `parsing` by a dead process as failed (they can be reparsed)."""
    with session_factory() as session:
        stuck = session.scalars(
            select(Document).where(Document.parse_status == ParseStatus.parsing)
        ).all()
        for doc in stuck:
            doc.parse_status = ParseStatus.failed
            doc.parse_error = INTERRUPTED_ERROR
            append_event(
                session,
                case_id=doc.case_id,
                actor="system",
                action="parse_interrupted",
                entity_type="document",
                entity_id=str(doc.id),
                before={"status": "parsing"},
                after={"status": "failed", "error": INTERRUPTED_ERROR},
            )
        session.commit()
        return len(stuck)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    from saakshya.auth import sync_users

    sweep_interrupted_parses(app.state.session_factory)
    from saakshya.pipeline.new_ipo import sweep_interrupted_jobs

    sweep_interrupted_jobs(app.state.session_factory)
    users_file = app.state.settings.config_dir / "users.yaml"
    if users_file.is_file():
        with app.state.session_factory() as session:
            sync_users(session, users_file)
            session.commit()
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    from saakshya.auth import jwt_secret

    settings = settings or get_settings()
    jwt_secret(settings)  # fail fast: no secret and no SAAKSHYA_DEV=1
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.db_url)
    init_db(engine)
    app = FastAPI(title="Saakshya", lifespan=_lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    from saakshya.api.routes_auth import router as auth_router
    from saakshya.api.routes_cases import router as cases_router
    from saakshya.api.routes_documents import router as documents_router
    from saakshya.api.routes_eval import router as eval_router
    from saakshya.api.routes_outputs import router as outputs_router
    from saakshya.api.routes_pipeline import router as pipeline_router
    from saakshya.api.routes_review import router as review_router
    from saakshya.api.routes_workspace import router as workspace_router

    app.include_router(auth_router)
    app.include_router(cases_router)
    app.include_router(documents_router)
    app.include_router(workspace_router)
    app.include_router(review_router)
    app.include_router(outputs_router)
    app.include_router(eval_router)
    app.include_router(pipeline_router)
    return app
