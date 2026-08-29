#!/usr/bin/env python
"""Seed a deterministic, fully-processed Framewise library for the golden-path
e2e — WITHOUT insightface or the worker. Inserts exactly enough rows for the UI
flow: Review -> name a cluster -> People -> filter Library -> play the video.

Reads two env vars (set by scripts/run_golden_path.sh):
  FRAMEWISE_DATA_DIR     -> crop artifacts live here
  FRAMEWISE_DATABASE_URL -> dedicated PostgreSQL test database
  FRAMEWISE_SOURCE_ROOTS -> first ':'-separated path is the media root; the
                            streamable mp4 is written there (path-safety needs
                            the video's abs_path confined under a source root).

Run it once locally to confirm it inserts without error:
  export FRAMEWISE_DATA_DIR=$(mktemp -d)
  export FRAMEWISE_SOURCE_ROOTS=$(mktemp -d)
  (cd backend && . .venv/bin/activate && python ../scripts/seed_golden.py)
"""
import io
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image

from framewise.contracts.paths import ArtifactKind
from framewise.config import get_settings
from framewise.db.models import (
    Base, DetectionFrame, Face, FaceCluster, Source, Video,
)
from framewise.db.session import make_engine, make_session_factory
from framewise.media.artifacts import save_image_bytes


def _jpeg_bytes(color: tuple[int, int, int]) -> bytes:
    """A 64x64 solid-color JPEG — a stand-in crop with no real face."""
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="JPEG")
    return buf.getvalue()


def _write_mp4(dest: Path) -> None:
    """A real, streamable 2s H.264/yuv420p mp4 via ffmpeg's lavfi testsrc."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=10",
            "-pix_fmt", "yuv420p", "-c:v", "libx264",
            str(dest),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def main() -> None:
    data_dir = Path(os.environ["FRAMEWISE_DATA_DIR"]).resolve()
    roots_raw = os.environ["FRAMEWISE_SOURCE_ROOTS"]
    root = Path(roots_raw.split(":")[0].strip()).resolve()

    data_dir.mkdir(parents=True, exist_ok=True)
    root.mkdir(parents=True, exist_ok=True)

    # ── media: a real streamable mp4 confined under the source root ───────────
    mp4 = root / "golden.mp4"
    _write_mp4(mp4)

    # ── two crop artifacts (content-addressed JPEGs) ─────────────────────────
    sha_a = save_image_bytes(data_dir, ArtifactKind.CROP, _jpeg_bytes((220, 40, 40)))
    sha_b = save_image_bytes(data_dir, ArtifactKind.CROP, _jpeg_bytes((40, 120, 220)))

    # ── schema + rows ────────────────────────────────────────────────────────
    engine = make_engine(get_settings().database_url)
    Base.metadata.create_all(engine)
    Session = make_session_factory(engine)
    with Session() as s:
        source = Source(label="golden", root_path=str(root), type="local", status="idle")
        s.add(source)
        s.flush()

        video = Video(
            source_id=source.id,
            abs_path=str(mp4),
            content_hash="golden-content-hash",
            filename="golden.mp4",
            container="mp4",
            video_codec="h264",
            duration=2.0,
            playable=True,
            status="ready",
        )
        s.add(video)
        s.flush()

        frame = DetectionFrame(video_id=video.id, ts_seconds=1.0, image_sha=sha_a)
        s.add(frame)
        s.flush()

        cluster = FaceCluster(size=2, status="unreviewed", version=1)
        s.add(cluster)
        s.flush()

        s.add_all([
            Face(
                video_id=video.id, frame_id=frame.id, det_index=0,
                bbox=[0, 0, 64, 64], det_score=0.99, crop_sha=sha_a,
                aligned=True, quality_flags=0, cluster_id=cluster.id,
            ),
            Face(
                video_id=video.id, frame_id=frame.id, det_index=1,
                bbox=[64, 0, 128, 64], det_score=0.95, crop_sha=sha_b,
                aligned=True, quality_flags=0, cluster_id=cluster.id,
            ),
        ])
        s.commit()

    print("seeded golden library")


if __name__ == "__main__":
    try:
        main()
    except KeyError as exc:
        sys.exit(f"missing required env var: {exc}")
