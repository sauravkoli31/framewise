import os
from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


def _default_frame_workers() -> int:
    return min(8, os.cpu_count() or 4)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FRAMEWISE_", env_file=".env", extra="ignore"
    )

    source_roots_raw: str = Field(default="", validation_alias="FRAMEWISE_SOURCE_ROOTS")
    bind_host: str = "127.0.0.1"
    bind_port: int = 8000
    data_dir: Path = Path("./data")
    # InsightFace model packs. Defaults under data_dir so deployments can keep
    # all persistent application state on the configured data volume/drive.
    model_root: Path | None = None
    # Optional HTTP Basic password gate (issue #8). UNSET = no auth (default);
    # when set to a `pbkdf2_sha256$...` hash (see `python -m framewise.api.auth`)
    # the API requires the password. NOT a substitute for the Host/Origin guard.
    password_hash: str | None = None
    allowed_origins: str = "http://127.0.0.1:8000,http://localhost:8000"
    ml_remote_uri: str = Field(default="", validation_alias="FRAMEWISE_ML_REMOTE_URI")
    ml_remote_token: str = Field(default="", validation_alias="FRAMEWISE_ML_REMOTE_TOKEN")
    database_url: str = Field(validation_alias="FRAMEWISE_DATABASE_URL")
    ref_det_threshold: float = 0.80
    # Maximum face vectors exactly reranked after pgvector HNSW retrieval.
    reference_candidate_limit: int = Field(default=50_000, ge=1)
    # Static SPA build dir override (see api/app.py); unset serves
    # frontend/dist next to the repo root.
    static_dir: str | None = None
    # A job's lease must comfortably exceed the longest single job so a LIVE
    # job is never reclaimed as an orphan (worker/loop.py, jobs/queue.py).
    # Jobs are bounded (frame steps cap at ~600 frames regardless of video
    # length), so minutes; default 20m, override via env.
    job_lease_seconds: int = 1200
    # Worker processes to spawn (worker/__main__.py, worker/launcher.py).
    worker_concurrency: int = 1
    # Queue lane assigned to this worker. ``all`` preserves the legacy single-
    # worker behavior; Compose uses separate general and detection lanes.
    worker_role: Literal["all", "general", "detect"] = "all"
    # Detection-frame coverage floor for sparse-keyframe/short videos: aim for
    # >= 1 frame every `detection_floor_step` seconds, but never demand more
    # than `detection_floor_max` (media/keyframes.py).
    detection_floor_step: float = 4.0
    detection_floor_max: int = 30
    # ffmpeg -hwaccel selection: 'auto' (default, first supported method from
    # a preference list), 'none' (software decode), or an explicit method
    # name (media/keyframes.py).
    ffmpeg_hwaccel: str = "auto"
    # Parallel ffmpeg frame-grab workers (media/frames.py). Defaults to
    # min(8, cpu count).
    frame_workers: int = Field(default_factory=_default_frame_workers)
    # Parallel directory/metadata requests during source discovery. Filesystem
    # calls release the GIL, so a small pool hides SMB/NAS round-trip latency.
    scan_workers: int = Field(default=8, ge=1, le=64)

    @field_validator("database_url")
    @classmethod
    def _postgresql_psycopg_only(cls, value: str) -> str:
        if make_url(value).drivername != "postgresql+psycopg":
            raise ValueError(
                "FRAMEWISE_DATABASE_URL must use postgresql+psycopg://"
            )
        return value

    @model_validator(mode="after")
    def _default_model_root(self) -> "Settings":
        if self.model_root is None:
            self.model_root = self.data_dir / "models"
        return self

    @cached_property
    def source_roots(self) -> list[Path]:
        seen: list[Path] = []
        for part in self.source_roots_raw.split(os.pathsep):
            part = part.strip()
            if not part:
                continue
            root = Path(part).resolve()
            if root not in seen:
                seen.append(root)
        return seen


def get_settings() -> Settings:
    return Settings()
