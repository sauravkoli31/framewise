from pathlib import Path

from fastapi import APIRouter, Body
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import DataError, IntegrityError

from framewise.api.deps import get_engine
from framewise.config import get_settings
from framewise.contracts.envelope import error, ok
from framewise.contracts.paths import ArtifactKind, artifact_path, is_valid_sha
from framewise.db.models import Source, Video, WatchHistory, utcnow
from framewise.db.session import make_session_factory
from framewise.player.stream import StreamError, resolve_video_path

router = APIRouter()


@router.get("/videos/{video_id}/stream",
            responses={200: {"description": "Video stream (full or partial)"},
                       206: {"description": "Partial content (range request)"},
                       404: {"description": "Video not found or not available"}})
def stream(video_id: int):
    with make_session_factory(get_engine())() as s:
        roots = [Path(src.root_path) for src in s.scalars(select(Source))]
        try:
            path = resolve_video_path(s, video_id, roots)
        except (StreamError, OverflowError, ValueError, DataError):
            return JSONResponse(error("not_found", "video not available"), status_code=404)
    # FileResponse handles HTTP Range (206 / Content-Range / Accept-Ranges) natively.
    return FileResponse(str(path))


@router.get("/artifacts/{kind}/{sha}",
            responses={200: {"description": "Artifact image"},
                       404: {"description": "Artifact not found, invalid sha, or unknown kind"}})
def artifact(kind: str, sha: str):
    if not is_valid_sha(sha):
        return JSONResponse(error("bad_sha", "invalid sha"), status_code=404)
    try:
        ak = ArtifactKind(kind)
    except ValueError:
        return JSONResponse(error("bad_kind", "unknown artifact kind"), status_code=404)
    path = artifact_path(get_settings().data_dir, ak, sha)
    if not path.exists():
        return JSONResponse(error("not_found", "artifact not found"), status_code=404)
    # Artifacts (esp. REFERENCE face photos) are biometric data — never let a
    # shared/proxy/browser cache persist the bytes. private + no-store.
    return FileResponse(str(path), media_type="image/jpeg",
                        headers={"Cache-Control": "private, no-store"})


def _apply_watch(s, video_id: int, position_s: float, completed: bool) -> None:
    wh = s.scalar(select(WatchHistory).where(WatchHistory.video_id == video_id))
    if wh is None:
        wh = WatchHistory(video_id=video_id)
        s.add(wh)
    wh.position_s = position_s
    wh.completed = completed
    wh.watched_at = utcnow()


@router.post("/videos/{video_id}/watch",
             responses={200: {"description": "Watch position saved"},
                        400: {"description": "Request body parse error"},
                        404: {"description": "Video not found"}})
def watch(video_id: int, position_s: float = Body(...), completed: bool = Body(False)):
    try:
        with make_session_factory(get_engine())() as s:
            v = s.get(Video, video_id)
            if v is None or v.deleted:   # symmetry with /stream and detail: no writes to tombstoned videos
                return JSONResponse(error("not_found", "video not found"), status_code=404)
            _apply_watch(s, video_id, position_s, completed)
            try:
                s.commit()
            except IntegrityError:
                # a concurrent request inserted the row first; the UNIQUE(video_id)
                # constraint fired — re-read and update the now-existing row.
                s.rollback()
                _apply_watch(s, video_id, position_s, completed)
                s.commit()
    except (OverflowError, ValueError, DataError):
        return JSONResponse(error("not_found", "video not found"), status_code=404)
    return ok({"saved": True})
