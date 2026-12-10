import pytest

from saakshya.db import init_db, make_engine, make_session_factory
from saakshya.settings import Settings


@pytest.fixture
def settings(tmp_path) -> Settings:
    storage = tmp_path / "storage"
    storage.mkdir(parents=True, exist_ok=True)
    return Settings(
        _env_file=None,  # never read backend/.env in tests
        gemini_api_key=None,  # tests can never see a real key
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
