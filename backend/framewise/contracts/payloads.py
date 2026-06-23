from pydantic import BaseModel
from framewise.contracts.enums import JobType


class ScanSourcePayload(BaseModel):
    source_id: int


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
