import pytest

from pramaan.settings import Settings


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(repo_root=tmp_path)
