import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.db.session import make_session_factory
from framewise.jobs.logs import build_activity_snapshot

router = APIRouter()


def _snapshot(after_id: int) -> dict:
    with make_session_factory(get_engine())() as s:
        return build_activity_snapshot(s, after_log_id=after_id)


@router.get("/activity")
def activity(after_id: int = 0):
    """One-shot monitor snapshot (also the SSE fallback + the testable core)."""
    return ok(_snapshot(after_id))


@router.get("/jobs")
def jobs():
    """Running-first + recent jobs (the snapshot minus logs)."""
    snap = _snapshot(0)
    return ok({"running": snap["running"], "recent": snap["recent"], "totals": snap["totals"]})


@router.get("/jobs/logs")
def job_logs(after_id: int = 0):
    snap = _snapshot(after_id)
    return ok({"logs": snap["logs"], "last_log_id": snap["last_log_id"]})


@router.get("/activity/stream", include_in_schema=False)
async def activity_stream(request: Request, after_id: int = 0):
    async def gen():
        last = after_id
        while True:
            if await request.is_disconnected():
                break
            snap = await run_in_threadpool(_snapshot, last)
            last = snap["last_log_id"]
            yield f"data: {json.dumps(snap)}\n\n"
            await asyncio.sleep(1.0)
    return StreamingResponse(
        gen(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                 "X-Accel-Buffering": "no"})
