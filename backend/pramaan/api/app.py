from collections.abc import Iterator

from fastapi import FastAPI, Request
from sqlalchemy.orm import Session

from pramaan.db import init_db, make_engine, make_session_factory
from pramaan.settings import Settings, get_settings


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.db_url)
    init_db(engine)
    app = FastAPI(title="Pramaan")
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    from pramaan.api.routes_cases import router as cases_router
    from pramaan.api.routes_documents import router as documents_router

    app.include_router(cases_router)
    app.include_router(documents_router)
    return app
