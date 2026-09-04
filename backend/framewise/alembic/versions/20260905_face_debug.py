"""Add a covering index for ascending face-confidence inspection.

Revision ID: 20260905_face_debug
Revises: 20260903_review_perf
"""

from alembic import op


revision = "20260905_face_debug"
down_revision = "20260903_review_perf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Production can keep inserting detections while the 1M+ row index builds.
    # Fresh databases already have this index through Base.metadata.create_all;
    # IF NOT EXISTS keeps that baseline path idempotent.
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_faces_det_score_id "
            "ON faces (det_score, id) INCLUDE (crop_sha, video_id)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_faces_det_score_id")
