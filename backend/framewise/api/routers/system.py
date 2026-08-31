"""Read-only System settings endpoints for storage and hardware status."""
from fastapi import APIRouter, HTTPException

from framewise.contracts.envelope import ok
from framewise.config import get_settings
from framewise.faces.model import provider_info
from framewise.system.metrics import hardware_metrics
from framewise.system.storage import get_storage_snapshot_cache, storage_snapshot

router = APIRouter()


@router.get("/system/storage")
def system_storage(refresh: bool = False) -> dict:
    from framewise.api.deps import get_engine
    from framewise.db.session import make_session_factory

    data_dir = get_settings().data_dir
    if not data_dir.is_dir():
        raise HTTPException(status_code=503, detail="Storage metrics unavailable")

    session_factory = make_session_factory(get_engine())

    def measure() -> dict:
        with session_factory() as session:
            return storage_snapshot(session, data_dir)

    result = get_storage_snapshot_cache(data_dir).get(
        measure, force_refresh=refresh
    )
    return ok(result)


@router.get("/system/hardware")
def system_hardware() -> dict:
    from framewise.db.session import make_session_factory
    from framewise.api.deps import get_engine
    from framewise.faces.backends import resolve_ml_config

    with make_session_factory(get_engine())() as s:
        cfg = resolve_ml_config(s)
    metrics = hardware_metrics()
    if cfg.mode == "remote":
        import httpx
        try:
            base = cfg.remote_uri.rstrip("/")
            with httpx.Client(timeout=3.0) as client:
                client.get(f"{base}/healthz").raise_for_status()
                hw = client.get(f"{base}/v1/hardware",
                                headers={"Authorization": f"Bearer {cfg.remote_token}"})
                hw.raise_for_status()
            return ok({"mode": "remote", "health": "healthy",
                       "accelerator": hw.json(), "metrics": metrics})
        except Exception:  # noqa: BLE001 — display-only; never 500 the panel
            return ok({"mode": "remote", "health": "unreachable",
                       "accelerator": None, "metrics": metrics})
    return ok({"mode": "local", "health": "healthy",
               "accelerator": provider_info(), "metrics": metrics})
