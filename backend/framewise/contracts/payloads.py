from typing import Literal

from pydantic import BaseModel, ConfigDict
from framewise.contracts.enums import JobType


class ScanSourcePayload(BaseModel):
    source_id: int


class RebuildSourcePayload(BaseModel):
    """Payload for the async REBUILD_SOURCE orchestrator job (§P1.2).

    Phase 1 supports a single ``mode``: ``"rescan"`` (purge derived data, keep the
    Source row, then re-scan). The ``reset`` mode (drop identity/clusters too) is
    deferred to a later phase. ``extra="forbid"`` so a stray/typo field is rejected
    rather than silently ignored — the payload is the job's only resume input.

    ``next_poll_at`` (an isoformat UTC deadline) is set on a self-re-enqueued
    RESCANNING continuation so the orchestrator backs off the rescan poll until it
    elapses instead of busy-spinning (the queue has no run_after fence). Optional —
    the initial claim and the purge phase omit it."""
    model_config = ConfigDict(extra="forbid")

    source_id: int
    mode: Literal["rescan"]
    next_poll_at: str | None = None


class VideoJobPayload(BaseModel):
    video_id: int


class ReclusterPayload(BaseModel):
    reason: str = "scheduled"


class NoopPayload(BaseModel):
    echo: str = "ok"


class EmbedReferencePayload(BaseModel):
    reference_id: int


class MatchReferencePayload(BaseModel):
    search_id: int


class HashVideoPayload(BaseModel):
    video_id: int


PAYLOAD_MODELS: dict[JobType, type[BaseModel]] = {
    JobType.SCAN_SOURCE: ScanSourcePayload,
    JobType.REBUILD_SOURCE: RebuildSourcePayload,
    JobType.PROBE: VideoJobPayload,
    JobType.THUMBNAIL: VideoJobPayload,
    JobType.SAMPLE_FRAMES: VideoJobPayload,
    JobType.DETECT_FACES: VideoJobPayload,
    JobType.EMBED_FACES: VideoJobPayload,
    JobType.EMBED_REFERENCE: EmbedReferencePayload,
    JobType.MATCH_REFERENCE: MatchReferencePayload,
    JobType.RECLUSTER: ReclusterPayload,
    JobType.HASH_VIDEO: HashVideoPayload,
    JobType.NOOP: NoopPayload,
}


def validate_payload(job_type: JobType, data: dict) -> BaseModel:
    return PAYLOAD_MODELS[job_type].model_validate(data)
