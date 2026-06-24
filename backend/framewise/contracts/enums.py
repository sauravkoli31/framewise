from enum import Enum, IntFlag


class VideoStatus(str, Enum):
    PENDING = "pending"
    PROBING = "probing"
    THUMBNAILING = "thumbnailing"
    SAMPLING = "sampling"
    DETECTING = "detecting"
    CLUSTERING = "clustering"
    READY = "ready"
    FAILED = "failed"


class CardStatus(str, Enum):
    PROBING = "probing"
    DETECTING_FACES = "detecting_faces"
    READY = "ready"
    PREVIEW_ONLY = "preview_only"

    @classmethod
    def from_video(cls, vs: "VideoStatus") -> "CardStatus":
        if vs == VideoStatus.READY:
            return cls.READY
        if vs in (VideoStatus.DETECTING, VideoStatus.CLUSTERING):
            return cls.DETECTING_FACES
        return cls.PROBING


class JobType(str, Enum):
    SCAN_SOURCE = "scan_source"
    REBUILD_SOURCE = "rebuild_source"  # async, resume-by-state source rebuild
    PROBE = "probe"
    THUMBNAIL = "thumbnail"
    SAMPLE_FRAMES = "sample_frames"
    DETECT_FACES = "detect_faces"
    EMBED_FACES = "embed_faces"
    EMBED_REFERENCE = "embed_reference"
    MATCH_REFERENCE = "match_reference"
    RECLUSTER = "recluster"
    HASH_VIDEO = "hash_video"
    NOOP = "noop"  # walking-skeleton placeholder


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ClusterStatus(str, Enum):
    UNREVIEWED = "unreviewed"
    NAMED = "named"
    IGNORED = "ignored"
    NEEDS_REVIEW = "needs_review"


class ConstraintType(str, Enum):
    MUST = "MUST"
    CANNOT = "CANNOT"


class QualityFlag(IntFlag):
    NONE = 0
    LOW_DET = 1
    SMALL = 2
    BLURRY = 4
    BAD_POSE = 8
