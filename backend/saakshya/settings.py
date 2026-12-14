from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"  # backend/.env, whatever the cwd


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SAAKSHYA_", env_file=_ENV_FILE, env_file_encoding="utf-8", extra="ignore",
        populate_by_name=True,
    )

    repo_root: Path = _DEFAULT_REPO_ROOT
    config_dir: Path
    data_dir: Path
    storage_dir: Path
    db_url: str
    tesseract_cmd: str | None = None
    tessdata_dir: Path | None = None
    gemini_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("SAAKSHYA_GEMINI_API_KEY", "GEMINI_API_KEY")
    )
    llm_provider: str = "ollama"
    ollama_model: str = "qwen2.5:7b"
    ollama_host: str = "http://127.0.0.1:11434"
    gemini_model: str = "gemini-2.5-flash"
    replay_dir: Path
    replay_private_dir: Path  # sensitive recordings; gitignored, never next to replay_dir
    replay_source: str = "ollama"  # provider a "replay" provider impersonates
    replay_mode: Literal["off", "record", "replay"] = "off"
    render_provider: str = "replay"  # the narrative provider of an API regenerate
    jwt_secret: SecretStr | None = None
    dev: bool = False  # SAAKSHYA_DEV=1 allows the dev JWT secret
    jwt_ttl_minutes: int = 480

    @field_validator("jwt_secret", mode="before")
    @classmethod
    def _blank_secret_is_unset(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return v

    @model_validator(mode="before")
    @classmethod
    def _derive_paths(cls, values: Any) -> Any:
        if not isinstance(values, dict):
            return values
        values = dict(values)
        root = Path(values.get("repo_root") or _DEFAULT_REPO_ROOT)
        values.setdefault("config_dir", root / "config")
        values.setdefault("data_dir", root / "data")
        values.setdefault("storage_dir", root / "storage")
        values.setdefault("replay_dir", root / "data" / "replay")
        values.setdefault("replay_private_dir", root / "data" / "replay_private")
        if values.get("db_url") is None:
            storage = Path(values["storage_dir"])
            values["db_url"] = f"sqlite:///{(storage / 'saakshya.db').as_posix()}"
        return values

    def storage_rel(self, path: Path) -> str:
        """Path under storage_dir as stored in the DB: relative, posix separators."""
        return path.relative_to(self.storage_dir).as_posix()

    def storage_abs(self, stored: str) -> Path:
        """Resolve a stored path (relative to storage_dir; legacy absolute paths pass through)."""
        return self.storage_dir / stored


@lru_cache
def get_settings() -> Settings:
    return Settings()
