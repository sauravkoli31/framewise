from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from framewise.api.deps import get_engine
from framewise.config import get_settings
from framewise.contracts.enums import JobType
from framewise.contracts.envelope import error, ok
from framewise.db.models import Source
from framewise.db.session import make_session_factory
from framewise.jobs import queue as q
from framewise.sources.service import SourceError, add_source, list_sources, purge_source

router = APIRouter()


class SourceOut(BaseModel):
    id: int
    label: str
    root_path: str
    type: str
    status: str


class SourceEnvelope(BaseModel):
    ok: bool
    data: SourceOut


class SourceListData(BaseModel):
    items: list[SourceOut]


class SourceListEnvelope(BaseModel):
    ok: bool
    data: SourceListData


def _out(src) -> dict:
    return {"id": src.id, "label": src.label, "root_path": src.root_path,
            "type": src.type, "status": src.status}


@router.get("/sources", response_model=SourceListEnvelope)
def get_sources():
    Session = make_session_factory(get_engine())
    with Session() as s:
        return ok({"items": [_out(x) for x in list_sources(s)]})


@router.post("/sources", response_model=SourceEnvelope,
             responses={400: {"description": "Invalid source path"}})
def post_source(sub_path: str = Body(..., embed=True),
                label: str = Body(..., embed=True)):
    roots = get_settings().source_roots
    Session = make_session_factory(get_engine())
    with Session() as s:
        try:
            src = add_source(s, sub_path, label, roots=roots)
            # Auto-start processing: enqueue an initial scan so the worker
            # discovers + processes the source's videos without a manual rescan.
            q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}, priority=5)
            s.commit()
            return ok(_out(src))
        except SourceError as exc:
            return JSONResponse(error("invalid_source", str(exc)), status_code=400)


@router.post("/sources/{source_id}/rescan",
             responses={404: {"description": "Source not found"}})
def rescan(source_id: int):
    """Incremental rescan: pick up newly added files and tombstone deleted ones.
    Non-destructive — keeps existing videos' metadata/faces (the SCAN_SOURCE
    handler upserts new files and marks missing ones deleted)."""
    Session = make_session_factory(get_engine())
    with Session() as s:
        # A source id outside SQLite's 64-bit INTEGER range can't exist; treat
        # any lookup that can't resolve to a row as not-found rather than 500.
        try:
            found = s.get(Source, source_id) is not None
        except (OverflowError, ValueError):
            found = False
        if not found:
            return JSONResponse(error("source_not_found", "no such source"),
                                status_code=404)
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": source_id}, priority=5)
        s.commit()
    return ok({"queued": True})


@router.delete("/sources/{source_id}",
               responses={404: {"description": "Source not found"}})
def delete_source(source_id: int):
    Session = make_session_factory(get_engine())
    with Session() as s:
        try:
            counts = purge_source(s, source_id, get_settings().data_dir, keep_source=False)
            s.commit()
        except SourceError:
            return JSONResponse(error("source_not_found", "no such source"), status_code=404)
        except (OverflowError, ValueError):
            return JSONResponse(error("source_not_found", "no such source"), status_code=404)
    return ok({"deleted": True, **counts})


@router.post("/sources/{source_id}/rebuild",
             responses={404: {"description": "Source not found"}})
def rebuild(source_id: int):
    """Rebuild from scratch: purge all of the source's indexed data (keeping the
    source registration) and re-scan. Destructive (confirm-gated in the UI)."""
    Session = make_session_factory(get_engine())
    with Session() as s:
        try:
            counts = purge_source(s, source_id, get_settings().data_dir, keep_source=True)
            q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": source_id}, priority=5)
            s.commit()
        except SourceError:
            return JSONResponse(error("source_not_found", "no such source"), status_code=404)
        except (OverflowError, ValueError):
            return JSONResponse(error("source_not_found", "no such source"), status_code=404)
    return ok({"rebuilt": True, **counts})
