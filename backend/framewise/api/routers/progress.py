"""Scan progress + adaptive ETA. A one-shot snapshot (safe to poll) plus an SSE
stream the UI opens only while something is processing."""
import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.db.session import make_session_factory
from framewise.jobs.progress import build_progress_snapshot

router = APIRouter()


def _snapshot() -> dict:
    with make_session_factory(get_engine())() as s:
        return build_progress_snapshot(s)


@router.get("/progress")
def progress() -> dict:
    return ok(_snapshot())


@router.get("/progress/stream", include_in_schema=False)
async def progress_stream(request: Request):
    """Server-Sent Events: pushes the (un-enveloped) progress snapshot ~1×/s until
    the client disconnects. The client opens this only while processing is active
    (it polls /jobs/summary cheaply to decide) and closes it when idle."""
    async def gen():
        while True:
            if await request.is_disconnected():
                break
            snap = await run_in_threadpool(_snapshot)
            yield f"data: {json.dumps(snap)}\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(
        gen(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                 "X-Accel-Buffering": "no"})
