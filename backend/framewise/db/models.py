from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, REAL,
    String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, validates
from pgvector.sqlalchemy import Vector

from framewise.contracts.bboxes import bbox_vector
from framewise.contracts.embeddings import DIM, embedding_vector
from framewise.contracts.enums import ClusterStatus


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String)
    root_path: Mapped[str] = mapped_column(String)
    type: Mapped[str] = mapped_column(String, default="local")
    status: Mapped[str] = mapped_column(String, default="idle")
    last_scanned_at: Mapped[datetime | None] = mapped_column(default=None)
    # source_ops state-engine columns: lease-fenced owner/expiry/job for the
    # serialized scan/rebuild/delete op currently claiming this source.
    op_worker_id: Mapped[str | None] = mapped_column(String, default=None)
    op_lease_until: Mapped[datetime | None] = mapped_column(default=None)
    op_job_id: Mapped[int | None] = mapped_column(default=None)


class Video(Base):
    __tablename__ = "videos"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    abs_path: Mapped[str] = mapped_column(String)
    content_hash: Mapped[str] = mapped_column(String, index=True)
    filename: Mapped[str] = mapped_column(String)
    container: Mapped[str | None] = mapped_column(String, default=None)
    video_codec: Mapped[str | None] = mapped_column(String, default=None)
    audio_codec: Mapped[str | None] = mapped_column(String, default=None)
    duration: Mapped[float | None] = mapped_column(Float, default=None)
    width: Mapped[int | None] = mapped_column(Integer, default=None)
    height: Mapped[int | None] = mapped_column(Integer, default=None)
    fps: Mapped[float | None] = mapped_column(Float, default=None)
    size: Mapped[int | None] = mapped_column(BigInteger, default=None)  # file bytes; >2GB overflows INT4 on Postgres
    fs_created: Mapped[datetime | None] = mapped_column(default=None)
    fs_modified: Mapped[datetime | None] = mapped_column(default=None)
    thumbnail_sha: Mapped[str | None] = mapped_column(String, default=None, index=True)
    playable: Mapped[bool] = mapped_column(Boolean, default=False)
    pipeline_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String, default="pending")
    error: Mapped[str | None] = mapped_column(Text, default=None)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    added_at: Mapped[datetime] = mapped_column(default=utcnow)

    __table_args__ = (
        Index("ix_videos_source_status", "source_id", "status"),
        Index("ix_videos_deleted", "deleted"),
        # Per-scan-file lookup key in upsert_video — without this a rescan is a
        # full videos scan per file (O(N^2) over the library). Not unique:
        # duplicate abs_path is tolerated (lowest-id wins).
        Index("ix_videos_abs_path", "abs_path"),
        # Default Library sort ("newest" = fs_created desc) and the "On this day"
        # home row order/early-termination.
        Index("ix_videos_fs_created", "fs_created"),
        # Progress-poll snapshot (deleted=False ORDER BY added_at, 1x/sec) and the
        # home feed's recently-added/unwatched rows (deleted=False [+status] added_at).
        Index("ix_videos_deleted_added", "deleted", "added_at"),
        # size_min/size_max range filter and the "largest" sort on the Library grid.
        Index("ix_videos_size", "size"),
        Index(
            "ix_videos_filename_trgm",
            func.lower(filename).label("filename_lower"),
            postgresql_using="gin",
            postgresql_ops={"filename_lower": "gin_trgm_ops"},
        ),
    )


class PreviewFrame(Base):
    __tablename__ = "preview_frames"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    ts_seconds: Mapped[float] = mapped_column(Float)
    image_sha: Mapped[str] = mapped_column(String, index=True)


class DetectionFrame(Base):
    __tablename__ = "detection_frames"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    ts_seconds: Mapped[float] = mapped_column(Float)
    image_sha: Mapped[str] = mapped_column(String, index=True)


class Person(Base):
    __tablename__ = "people"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    cover_face_id: Mapped[int | None] = mapped_column(default=None)
    cover_crop_sha: Mapped[str | None] = mapped_column(String, default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    __table_args__ = (
        Index(
            "ix_people_name_trgm",
            func.lower(name).label("name_lower"),
            postgresql_using="gin",
            postgresql_ops={"name_lower": "gin_trgm_ops"},
        ),
    )


class PersonReference(Base):
    __tablename__ = "person_references"
    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"), default=None, index=True)
    status: Mapped[str] = mapped_column(String, default="pending")
    failure_reason: Mapped[str | None] = mapped_column(String, default=None)
    bbox: Mapped[list[float] | None] = mapped_column(ARRAY(REAL), nullable=True)
    image_w: Mapped[int | None] = mapped_column(nullable=True)
    image_h: Mapped[int | None] = mapped_column(nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIM), default=None)
    crop_sha: Mapped[str | None] = mapped_column(String, default=None, index=True)
    image_sha: Mapped[str | None] = mapped_column(String, default=None, index=True)
    det_score: Mapped[float | None] = mapped_column(Float, default=None)
    quality_flags: Mapped[int | None] = mapped_column(Integer, default=None)
    faces_detected: Mapped[int | None] = mapped_column(Integer, default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    __table_args__ = (
        Index("ix_person_references_status_created", "status", "created_at"),
        CheckConstraint(
            "bbox IS NULL OR (cardinality(bbox) = 4 "
            "AND bbox[1] > '-Infinity'::real AND bbox[1] < 'Infinity'::real "
            "AND bbox[2] > '-Infinity'::real AND bbox[2] < 'Infinity'::real "
            "AND bbox[3] > '-Infinity'::real AND bbox[3] < 'Infinity'::real "
            "AND bbox[4] > '-Infinity'::real AND bbox[4] < 'Infinity'::real "
            "AND bbox[3] > bbox[1] AND bbox[4] > bbox[2])",
            name="ck_person_references_bbox",
        ),
    )

    @validates("bbox")
    def _validate_bbox(self, _key, value):
        return bbox_vector(value, nullable=True)

    @validates("embedding")
    def _validate_embedding(self, _key, value):
        return None if value is None else embedding_vector(value)


class ReferenceSearch(Base):
    __tablename__ = "reference_searches"
    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"), nullable=True)
    reference_ids: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(default="pending")
    scanned: Mapped[int] = mapped_column(default=0)
    total: Mapped[int] = mapped_column(default=0)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class FaceCluster(Base):
    __tablename__ = "face_clusters"
    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"), default=None)
    centroid: Mapped[list[float] | None] = mapped_column(Vector(DIM), default=None)
    medoid_face_ids: Mapped[str | None] = mapped_column(Text, default=None)
    size: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String, default=ClusterStatus.UNREVIEWED.value)
    version: Mapped[int] = mapped_column(Integer, default=1)
    superseded_by: Mapped[int | None] = mapped_column(default=None)
    hero_face_id: Mapped[int | None] = mapped_column(default=None)
    hero_sha: Mapped[str | None] = mapped_column(String, default=None, index=True)
    # Sticky failure marker (issue #23): set when hero selection found NO usable
    # candidate frame (all purged/unreadable). compute_cluster_heroes then skips
    # this cluster on future passes instead of re-decoding the whole candidate set
    # forever. A superseded/rebuilt cluster is a new row, so it starts False again.
    hero_failed: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (
        # status is the primary filter for the whole review-queue feature (listing +
        # its COUNT, reference-candidate load, hero computation) — all full-scanned today.
        Index("ix_face_clusters_status", "status"),
        # person_id: _apply_merge reassigns clusters WHERE person_id IN(gone) on every
        # auto_merge, and the purge/delete path deletes clusters by person_id.
        Index("ix_face_clusters_person_id", "person_id"),
    )

    @validates("centroid")
    def _validate_centroid(self, _key, value):
        return None if value is None else embedding_vector(value)


class Face(Base):
    __tablename__ = "faces"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    frame_id: Mapped[int] = mapped_column(ForeignKey("detection_frames.id"))
    det_index: Mapped[int] = mapped_column(Integer, default=0)
    bbox: Mapped[list[float]] = mapped_column(ARRAY(REAL))
    det_score: Mapped[float] = mapped_column(Float)
    crop_sha: Mapped[str] = mapped_column(String, index=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIM), default=None)
    quality_flags: Mapped[int] = mapped_column(Integer, default=0)
    aligned: Mapped[bool] = mapped_column(Boolean, default=False)
    cluster_id: Mapped[int | None] = mapped_column(ForeignKey("face_clusters.id"), default=None, index=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"), default=None)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    ignored: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (
        Index("ix_faces_person_video", "person_id", "video_id"),
        Index("ix_faces_cluster_video", "cluster_id", "video_id"),
        Index("ix_faces_cluster_score", "cluster_id", det_score.desc(), "id",
              postgresql_include=["crop_sha"]),
        # Global low-to-high confidence browsing for the internal face-debug
        # page. Included columns keep each 50-row page index-only until the
        # active-video check joins through videos.
        Index("ix_faces_det_score_id", "det_score", "id",
              postgresql_include=["crop_sha", "video_id"]),
        Index("ix_faces_person_rep_input", "person_id", id.desc(),
              postgresql_where=text(
                  "person_id IS NOT NULL AND embedding IS NOT NULL AND quality_flags = 0"
              )),
        Index("uq_faces_natural", "video_id", "frame_id", "det_index", unique=True),
        Index("ix_faces_ignored", "ignored"),
        Index("ix_faces_match_scan", "quality_flags", "ignored"),
        # FK to detection_frames was unindexed: on rescan/purge the parent DELETE
        # (detection_frames) does an FK existence check that full-scans faces per
        # deleted frame. (uq_faces_natural has frame_id as a non-leading column, so
        # it does not serve a frame_id lookup.)
        Index("ix_faces_frame_id", "frame_id"),
        # confirmed_person_ids_subq (locked=True AND person_id NOT NULL) is re-run on
        # nearly every people/video list + detail endpoint; locked was unindexed.
        Index("ix_faces_locked_person", "locked", "person_id"),
        Index(
            "ix_faces_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_where=text(
                "embedding IS NOT NULL AND quality_flags = 0 AND ignored = false"
            ),
        ),
        CheckConstraint(
            "cardinality(bbox) = 4 "
            "AND bbox[1] > '-Infinity'::real AND bbox[1] < 'Infinity'::real "
            "AND bbox[2] > '-Infinity'::real AND bbox[2] < 'Infinity'::real "
            "AND bbox[3] > '-Infinity'::real AND bbox[3] < 'Infinity'::real "
            "AND bbox[4] > '-Infinity'::real AND bbox[4] < 'Infinity'::real "
            "AND bbox[3] > bbox[1] AND bbox[4] > bbox[2]",
            name="ck_faces_bbox",
        ),
    )

    @validates("bbox")
    def _validate_bbox(self, _key, value):
        return bbox_vector(value)

    @validates("embedding")
    def _validate_embedding(self, _key, value):
        return None if value is None else embedding_vector(value)


class FaceConstraint(Base):
    __tablename__ = "face_constraints"
    id: Mapped[int] = mapped_column(primary_key=True)
    face_a: Mapped[int] = mapped_column(ForeignKey("faces.id"))
    face_b: Mapped[int] = mapped_column(ForeignKey("faces.id"))
    type: Mapped[str] = mapped_column(String)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String)
    payload: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String, default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=100)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    worker_id: Mapped[str | None] = mapped_column(String, default=None)
    lease_until: Mapped[datetime | None] = mapped_column(default=None)
    lease_epoch: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)

    __table_args__ = (
        Index("ix_jobs_status_priority", "status", "priority"),
        # type was unindexed: the progress snapshot filters `type IN (step chain)`
        # every SSE poll, the enqueue-dedupe guard filters `type=X AND status IN(...)`
        # per scanned file, and the recluster duration/active probes filter type+status.
        Index("ix_jobs_type_status", "type", "status"),
        # The activity "recent" list sorts every terminal job by finished_at desc on
        # every poll; without this it full-sorts the (unpruned, growing) jobs table.
        Index("ix_jobs_finished_at", "finished_at"),
    )


class JobLog(Base):
    __tablename__ = "job_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int | None] = mapped_column(default=None, index=True)
    video_id: Mapped[int | None] = mapped_column(default=None, index=True)
    kind: Mapped[str] = mapped_column(String, default="")     # job type / step
    level: Mapped[str] = mapped_column(String, default="info")  # info|warn|error
    message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class WatchHistory(Base):
    __tablename__ = "watch_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    position_s: Mapped[float] = mapped_column(Float, default=0.0)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    watched_at: Mapped[datetime] = mapped_column(default=utcnow)

    # one row per video — makes the watch upsert race-proof at the DB layer
    __table_args__ = (
        UniqueConstraint("video_id", name="uq_watch_history_video_id"),
        # "recent_watch" library sort and the continue-watching lookup both ORDER BY
        # watched_at desc; watched_at was unindexed.
        Index("ix_watch_history_watched_at", "watched_at"),
    )


class CacheVersion(Base):
    __tablename__ = "cache_version"
    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    version: Mapped[int] = mapped_column(Integer, default=0)


class ActionLog(Base):
    __tablename__ = "action_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String)            # name|merge|eject|not_a_person|bulk_assign
    snapshot: Mapped[str] = mapped_column(Text)          # JSON: prior face/person/constraint state
    undone: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class AppConfig(Base):
    """Small key-value store for runtime config that both the API and worker
    processes read (e.g. ml.mode, ml.remote_uri). Survives restart; one source
    of truth across processes."""
    __tablename__ = "app_config"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
