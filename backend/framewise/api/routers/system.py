"""System / hardware status: which accelerator the face model runs on, what's
available, and best-effort live metrics. Read-only; safe to poll."""
from fastapi import APIRouter

from framewise.contracts.envelope import ok
from framewise.faces.model import provider_info
from framewise.system.metrics import hardware_metrics

router = APIRouter()


@router.get("/system/hardware")
def system_hardware() -> dict:
    return ok({"accelerator": provider_info(), "metrics": hardware_metrics()})
