"""On-demand hover-preview WebP. Generates a looping animated WebP from a video's
already-sampled preview frames the first time it's requested, caches it on disk
(keyed by content hash), and serves the cache thereafter. Pillow + ORM only — no
heavy-ML imports (sklearn/onnxruntime/cv2), so the API still boots ml-free."""
import asyncio
import os
import uuid
from collections import defaultdict
from pathlib import Path

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import DataError

from framewise.api.deps import get_engine
from framewise.config import get_settings
from framewise.contracts.envelope import error
from framewise.contracts.paths import ArtifactKind, artifact_path, preview_path
from framewise.db.models import PreviewFrame, Video
from framewise.db.session import make_session_factory
from framewise.media.preview import make_preview_webp

router = APIRouter()

# Dedup concurrent first-hovers of the same video. defaultdict creates a lock on
# first access; distinct content hashes generate in parallel.
_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
# Revalidate (don't blindly cache for hours): the bytes for a given content hash
# can change when the encoder changes (e.g. frame timing), so the browser must
# re-check the ETag. FileResponse adds ETag/Last-Modified and answers unchanged
# requests with a cheap 304, so this costs a round-trip, not a re-download.
_CACHE_HEADERS = {"Cache-Control": "no-cache"}


def _load(video_id: int):
    """(content_hash, [frame_shas]) for a live video, or (None, None)."""
    with make_session_factory(get_engine())() as s:
        try:
            v = s.get(Video, video_id)
        except (OverflowError, ValueError, DataError):
            return None, None
        if v is None or v.deleted:
            return None, None
        shas = [row[0] for row in s.execute(
            select(PreviewFrame.image_sha)
            .where(PreviewFrame.video_id == video_id)
            .order_by(PreviewFrame.ts_seconds)).all()]
        return v.content_hash, shas


def _generate(frame_paths: list[Path], dest: Path) -> bytes:
    data = make_preview_webp(frame_paths)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f"{dest.name}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_bytes(data)
        os.replace(tmp, dest)        # atomic
    finally:
        tmp.unlink(missing_ok=True)
    return data


@router.get("/videos/{video_id}/preview",
            responses={200: {"description": "Animated WebP hover preview"},
                       404: {"description": "Video unavailable or preview not ready"}})
async def preview(video_id: int):
    data_dir = get_settings().data_dir
    content_hash, shas = await run_in_threadpool(_load, video_id)
    if content_hash is None:
        return JSONResponse(error("not_found", "video not available"), status_code=404)
    try:
        dest = preview_path(data_dir, content_hash)
    except ValueError:
        return JSONResponse(error("bad_hash", "invalid content hash"), status_code=404)
    if dest.exists():
        return FileResponse(str(dest), media_type="image/webp", headers=_CACHE_HEADERS)
    if not shas:
        return JSONResponse(error("not_ready", "preview not ready"), status_code=404)
    async with _locks[content_hash]:
        if dest.exists():                      # another request finished while we waited
            return FileResponse(str(dest), media_type="image/webp", headers=_CACHE_HEADERS)
        frame_paths = [artifact_path(data_dir, ArtifactKind.PREVIEW, sha) for sha in shas]
        try:
            await run_in_threadpool(_generate, frame_paths, dest)
        except FileNotFoundError:
            return JSONResponse(error("not_ready", "preview frames missing"), status_code=404)
    return FileResponse(str(dest), media_type="image/webp", headers=_CACHE_HEADERS)
