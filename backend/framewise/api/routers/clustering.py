"""Grouping-quality metric (read-only). Wraps the clustering diagnostic so the UI
can show a plain-language verdict plus the key separation / noise numbers.

Computed on demand (the diagnostic scans faces + builds per-person reps), so this
is not a poll-every-second endpoint — fetch it when a screen opens / on refresh.
"""
from fastapi import APIRouter

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.db.session import make_session_factory

router = APIRouter()


@router.get("/clustering/quality")
def clustering_quality() -> dict:
    # Imported lazily: the diagnostic pulls in scikit-learn (via faces.core), and
    # the API must boot WITHOUT the ml extras (e.g. the CPU-only Docker image,
    # where only the worker gets the ml deps). Deferring keeps app startup ml-free.
    from framewise.faces.diagnostics import analyze, quality_verdict
    with make_session_factory(get_engine())() as s:
        report = analyze(s)
    return ok({**report, "verdict": quality_verdict(report)})
