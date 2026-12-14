import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from saakshya.db import init_db, make_engine, make_session_factory
from saakshya.settings import Settings


@pytest.fixture
def settings(tmp_path) -> Settings:
    storage = tmp_path / "storage"
    storage.mkdir(parents=True, exist_ok=True)
    return Settings(
        _env_file=None,  # never read backend/.env in tests
        gemini_api_key=None,  # tests can never see a real key
        jwt_secret=None,
        dev=True,  # the dev JWT secret; tests never need a real one
        repo_root=tmp_path,
        tessdata_dir=None,
        storage_dir=storage,
        db_url=f"sqlite:///{(storage / 'test.db').as_posix()}",
    )


@pytest.fixture
def engine(settings):
    eng = make_engine(settings.db_url)
    init_db(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine):
    with make_session_factory(engine)() as s:
        yield s


REPO_USERS = Path(__file__).resolve().parents[2] / "config" / "users.yaml"


@pytest.fixture
def api_client(settings):
    """TestClient over a fresh app whose DB has the seeded users (lifespan syncs them)."""
    settings.config_dir.mkdir(parents=True, exist_ok=True)
    if not (settings.config_dir / "users.yaml").exists():
        shutil.copy(REPO_USERS, settings.config_dir / "users.yaml")
    from saakshya.api.app import create_app

    with TestClient(create_app(settings)) as client:
        yield client


def login(client: TestClient, username: str) -> str:
    """Log in as a seeded demo user, set the bearer header on the client, return the token."""
    r = client.post(
        "/auth/login", json={"username": username, "password": f"{username.split('.')[0]}-demo-pass"}
    )
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return token
