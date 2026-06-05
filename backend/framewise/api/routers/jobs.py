from fastapi import APIRouter, Body
from sqlalchemy import text
from framewise.api.deps import get_engine
from framewise.db.session import make_session_factory
from framewise.contracts.enums import JobType
from framewise.contracts.envelope import ok
from framewise.jobs import queue as q

router = APIRouter()


@router.post("/jobs/noop", responses={400: {"description": "Malformed request body"}})
def create_noop(echo: str = Body("ok", embed=True)):
    engine = get_engine()
    Session = make_session_factory(engine)
    with Session() as s:                     # api = sanctioned rare writer
        q.enqueue(s, JobType.NOOP, {"echo": echo}, priority=10)
        s.commit()
    return ok({"queued": True})


@router.get("/jobs/summary")
def jobs_summary():
    engine = get_engine()
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT status, COUNT(*) FROM jobs GROUP BY status")).fetchall()
    totals = {"queued": 0, "running": 0, "done": 0, "failed": 0}
    for status, count in rows:
        totals[status] = count
    return ok({"totals": totals, "jobs": []})
