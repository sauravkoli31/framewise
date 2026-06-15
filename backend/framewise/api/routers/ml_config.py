"""Read/write the ML processing config (app_config rows) and preflight a remote.
The token is stored as-is (a shared secret, single-user local-first) but NEVER
echoed back — responses only report whether one is set."""
from fastapi import APIRouter, Body

from framewise.api.deps import get_engine
from framewise.contracts.envelope import error, ok
from framewise.db.models import AppConfig
from framewise.db.session import make_session_factory
from framewise.faces.backends import resolve_ml_config

router = APIRouter()

_KEYS = {
    "mode": "ml.mode",
    "remote_uri": "ml.remote_uri",
    "remote_token": "ml.remote_token",
    "timeout_seconds": "ml.timeout_seconds",
    "batch_size": "ml.batch_size",
}


def _public(cfg) -> dict:
    return {
        "mode": cfg.mode,
        "remote_uri": cfg.remote_uri,
        "token_set": bool(cfg.remote_token),
        "timeout_seconds": cfg.timeout_seconds,
        "batch_size": cfg.batch_size,
    }


@router.get("/ml-config")
def get_ml_config():
    with make_session_factory(get_engine())() as s:
        return ok(_public(resolve_ml_config(s)))


@router.put("/ml-config", responses={400: {"description": "Malformed request body"}})
def put_ml_config(
    mode: str = Body(...),
    remote_uri: str = Body(""),
    remote_token: str | None = Body(None),
    timeout_seconds: float = Body(60),
    batch_size: int = Body(16),
):
    if mode not in ("local", "remote"):
        return error("bad_mode", "mode must be local or remote")
    updates = {
        "ml.mode": mode,
        "ml.remote_uri": remote_uri,
        "ml.timeout_seconds": str(timeout_seconds),
        "ml.batch_size": str(batch_size),
    }
    # Only overwrite the token when a new one is supplied (None = leave as-is).
    if remote_token is not None:
        updates["ml.remote_token"] = remote_token
    with make_session_factory(get_engine())() as s:
        for key, value in updates.items():
            row = s.get(AppConfig, key)
            if row is None:
                s.add(AppConfig(key=key, value=value))
            else:
                row.value = value
        s.commit()
        return ok(_public(resolve_ml_config(s)))


@router.post("/ml-config/test", responses={400: {"description": "Malformed request body"}})
def test_ml_config(
    remote_uri: str = Body(...),
    remote_token: str | None = Body(None),
    timeout_seconds: float = Body(10),
):
    import httpx
    with make_session_factory(get_engine())() as s:
        cfg = resolve_ml_config(s)
    token = remote_token if remote_token is not None else cfg.remote_token
    base = remote_uri.rstrip("/")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            h = client.get(f"{base}/healthz")
            h.raise_for_status()
            hw = client.get(f"{base}/v1/hardware", headers=headers)
            hw.raise_for_status()
        return ok({"ok": True, "hardware": hw.json(), "error": None})
    except Exception as e:  # noqa: BLE001 — surface any preflight failure to the UI
        return ok({"ok": False, "hardware": None, "error": str(e)})
