"""Resolve the ML inference config (DB row -> env -> built-in default) and pick
the backend from it. `resolve_ml_config` is the single read point shared by the
worker (per-job) and the ml-config API."""
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.db.models import AppConfig
from framewise.faces.inference import InferenceBackend, LocalBackend, RemoteBackend

_DEFAULTS = {
    "ml.mode": "local",
    "ml.remote_uri": "",
    "ml.remote_token": "",
    "ml.timeout_seconds": "60",
    "ml.batch_size": "16",
}


@dataclass(frozen=True)
class MlConfig:
    mode: str            # "local" | "remote"
    remote_uri: str
    remote_token: str
    timeout_seconds: float
    batch_size: int


def resolve_ml_config(session: Session) -> MlConfig:
    """DB value -> env default -> built-in default, per key."""
    rows = {r.key: r.value for r in session.scalars(select(AppConfig))}
    s = get_settings()

    def pick(key: str, env: str = "") -> str:
        db_val = rows.get(key)
        if db_val:
            return db_val
        if env:
            return env
        return _DEFAULTS[key]

    return MlConfig(
        mode=pick("ml.mode", "remote" if s.ml_remote_uri else ""),
        remote_uri=pick("ml.remote_uri", s.ml_remote_uri),
        remote_token=pick("ml.remote_token", s.ml_remote_token),
        timeout_seconds=float(pick("ml.timeout_seconds")),
        batch_size=int(pick("ml.batch_size")),
    )


def backend_for(cfg: MlConfig) -> InferenceBackend:
    if cfg.mode == "remote":
        return RemoteBackend(cfg.remote_uri, cfg.remote_token, timeout=cfg.timeout_seconds)
    return LocalBackend()


def resolve_backend(session: Session) -> InferenceBackend:
    return backend_for(resolve_ml_config(session))
