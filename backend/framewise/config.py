from functools import cached_property
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FRAMEWISE_", env_file=".env", extra="ignore"
    )

    source_roots_raw: str = Field(default="", validation_alias="FRAMEWISE_SOURCE_ROOTS")
    bind_host: str = "127.0.0.1"
    bind_port: int = 8000
    data_dir: Path = Path("./data")
    # Optional HTTP Basic password gate (issue #8). UNSET = no auth (default);
    # when set to a `pbkdf2_sha256$...` hash (see `python -m framewise.api.auth`)
    # the API requires the password. NOT a substitute for the Host/Origin guard.
    password_hash: str | None = None
    allowed_origins: str = "http://127.0.0.1:8000,http://localhost:8000"
    ml_remote_uri: str = Field(default="", validation_alias="FRAMEWISE_ML_REMOTE_URI")
    ml_remote_token: str = Field(default="", validation_alias="FRAMEWISE_ML_REMOTE_TOKEN")
    database_url: str | None = Field(default=None, validation_alias="FRAMEWISE_DATABASE_URL")
    ref_det_threshold: float = 0.80

    @model_validator(mode="after")
    def _default_database_url(self) -> "Settings":
        if not self.database_url:
            self.database_url = f"sqlite:///{self.data_dir}/framewise.db"
        return self

    @cached_property
    def source_roots(self) -> list[Path]:
        seen: list[Path] = []
        for part in self.source_roots_raw.split(":"):
            part = part.strip()
            if not part:
                continue
            root = Path(part).resolve()
            if root not in seen:
                seen.append(root)
        return seen


def get_settings() -> Settings:
    return Settings()
