from fastapi import APIRouter, Body
from pydantic import BaseModel
from sqlalchemy import text
from framewise.api.deps import get_engine
from framewise.db.session import make_session_factory
from framewise.contracts.enums import JobType
from framewise.contracts.envelope import ok
from framewise.jobs import queue as q

router = APIRouter()


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class JobTotals(BaseModel):
    queued: int
    running: int
    done: int
    failed: int


class SummaryData(BaseModel):
    totals: JobTotals
    jobs: list[dict] = []


class SummaryEnvelope(BaseModel):
    ok: bool
    data: SummaryData


class NoopData(BaseModel):
    queued: bool


class NoopEnvelope(BaseModel):
    ok: bool
    data: NoopData


class RetryData(BaseModel):
    requeued: int


class RetryEnvelope(BaseModel):
    ok: bool
    data: RetryData


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/jobs/noop",
    response_model=NoopEnvelope,
    responses={400: {"description": "Malformed request body"}},
)
def create_noop(echo: str = Body("ok", embed=True)):
    engine = get_engine()
    Session = make_session_factory(engine)
    with Session() as s:                     # api = sanctioned rare writer
        q.enqueue(s, JobType.NOOP, {"echo": echo}, priority=10)
        s.commit()
    return ok({"queued": True})


@router.post("/jobs/retry-failed", response_model=RetryEnvelope)
def retry_failed_jobs():
    """Requeue every terminally-failed job (reset to 'queued' with a fresh
    attempts budget) so the worker reprocesses them — e.g. after fixing the
    cause of the failures."""
    engine = get_engine()
    with engine.connect() as conn:                # api = sanctioned rare writer
        n = q.retry_failed(conn)
    return ok({"requeued": n})


@router.get("/jobs/summary", response_model=SummaryEnvelope)
def jobs_summary():
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT status, COUNT(*) FROM jobs GROUP BY status")).fetchall()
    totals = {"queued": 0, "running": 0, "done": 0, "failed": 0}
    for status, count in rows:
        totals[status] = count
    return ok({"totals": totals, "jobs": []})
