from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger, Boolean, Float, ForeignKey, Index, Integer, LargeBinary, String, Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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


class PersonReference(Base):
    __tablename__ = "person_references"
    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"), default=None, index=True)
    status: Mapped[str] = mapped_column(String, default="pending")
    failure_reason: Mapped[str | None] = mapped_column(String, default=None)
    bbox: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_w: Mapped[int | None] = mapped_column(nullable=True)
    image_h: Mapped[int | None] = mapped_column(nullable=True)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    crop_sha: Mapped[str | None] = mapped_column(String, default=None, index=True)
    image_sha: Mapped[str | None] = mapped_column(String, default=None, index=True)
    det_score: Mapped[float | None] = mapped_column(Float, default=None)
    quality_flags: Mapped[int | None] = mapped_column(Integer, default=None)
    faces_detected: Mapped[int | None] = mapped_column(Integer, default=None)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    __table_args__ = (
        Index("ix_person_references_status_created", "status", "created_at"),
    )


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
    centroid: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    medoid_face_ids: Mapped[str | None] = mapped_column(Text, default=None)
    size: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String, default="unreviewed")
    version: Mapped[int] = mapped_column(Integer, default=1)
    superseded_by: Mapped[int | None] = mapped_column(default=None)
    hero_face_id: Mapped[int | None] = mapped_column(default=None)
    hero_sha: Mapped[str | None] = mapped_column(String, default=None, index=True)


class Face(Base):
    __tablename__ = "faces"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    frame_id: Mapped[int] = mapped_column(ForeignKey("detection_frames.id"))
    det_index: Mapped[int] = mapped_column(Integer, default=0)
    bbox: Mapped[str] = mapped_column(String)
    det_score: Mapped[float] = mapped_column(Float)
    crop_sha: Mapped[str] = mapped_column(String, index=True)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    quality_flags: Mapped[int] = mapped_column(Integer, default=0)
    aligned: Mapped[bool] = mapped_column(Boolean, default=False)
    cluster_id: Mapped[int | None] = mapped_column(ForeignKey("face_clusters.id"), default=None, index=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"), default=None)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    ignored: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (
        Index("ix_faces_person_video", "person_id", "video_id"),
        Index("uq_faces_natural", "video_id", "frame_id", "det_index", unique=True),
        Index("ix_faces_ignored", "ignored"),
        Index("ix_faces_match_scan", "quality_flags", "ignored"),
    )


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

    __table_args__ = (Index("ix_jobs_status_priority", "status", "priority"),)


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
    __table_args__ = (UniqueConstraint("video_id", name="uq_watch_history_video_id"),)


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
