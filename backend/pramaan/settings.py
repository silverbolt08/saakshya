from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PRAMAAN_")

    repo_root: Path = _DEFAULT_REPO_ROOT
    config_dir: Path | None = None
    data_dir: Path | None = None
    storage_dir: Path | None = None
    db_url: str | None = None
    tesseract_cmd: str | None = None

    @model_validator(mode="after")
    def _derive_paths(self) -> "Settings":
        if self.config_dir is None:
            self.config_dir = self.repo_root / "config"
        if self.data_dir is None:
            self.data_dir = self.repo_root / "data"
        if self.storage_dir is None:
            self.storage_dir = self.repo_root / "storage"
        if self.db_url is None:
            self.db_url = f"sqlite:///{(self.storage_dir / 'pramaan.db').as_posix()}"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
