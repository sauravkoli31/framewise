"""Scan progress + adaptive ETA snapshot. Read-only; safe to poll."""
from fastapi import APIRouter

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.db.session import make_session_factory
from framewise.jobs.progress import build_progress_snapshot

router = APIRouter()


@router.get("/progress")
def progress() -> dict:
    with make_session_factory(get_engine())() as s:
        return ok(build_progress_snapshot(s))
