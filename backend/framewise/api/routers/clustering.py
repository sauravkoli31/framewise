"""Grouping-quality metric (read-only). Wraps the clustering diagnostic so the UI
can show a plain-language verdict plus the key separation / noise numbers.

Computed on demand (the diagnostic scans faces + builds per-person reps), so this
is not a poll-every-second endpoint — fetch it when a screen opens / on refresh.
"""
from fastapi import APIRouter

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.db.session import make_session_factory
from framewise.faces.diagnostics import analyze, quality_verdict

router = APIRouter()


@router.get("/clustering/quality")
def clustering_quality() -> dict:
    with make_session_factory(get_engine())() as s:
        report = analyze(s)
    return ok({**report, "verdict": quality_verdict(report)})
