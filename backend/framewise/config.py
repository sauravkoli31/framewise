from functools import cached_property
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FRAMEWISE_", env_file=".env", extra="ignore"
    )

    source_roots_raw: str = Field(default="", validation_alias="FRAMEWISE_SOURCE_ROOTS")
    bind_host: str = "127.0.0.1"
    bind_port: int = 8000
    data_dir: Path = Path("./data")
    password_hash: str | None = None
    allowed_origins: str = "http://127.0.0.1:8000,http://localhost:8000"
    ml_remote_uri: str = Field(default="", validation_alias="FRAMEWISE_ML_REMOTE_URI")
    ml_remote_token: str = Field(default="", validation_alias="FRAMEWISE_ML_REMOTE_TOKEN")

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
