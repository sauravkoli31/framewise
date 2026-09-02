"""Bound review-query resource use and enable PostgreSQL query observability.

Revision ID: 20260903_review_perf
Revises: 20260829_pgvector
"""

from alembic import op


revision = "20260903_review_perf"
down_revision = "20260829_pgvector"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
    # The baseline intentionally calls current Base.metadata.create_all(), so a
    # brand-new database may already own these indexes before this revision is
    # stamped. IF NOT EXISTS keeps both fresh installs and real upgrades valid.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_faces_cluster_video "
        "ON faces (cluster_id, video_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_faces_cluster_score "
        "ON faces (cluster_id, det_score DESC, id) INCLUDE (crop_sha)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_faces_person_rep_input "
        "ON faces (person_id, id DESC) "
        "WHERE person_id IS NOT NULL AND embedding IS NOT NULL AND quality_flags = 0"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_faces_person_rep_input")
    op.execute("DROP INDEX IF EXISTS ix_faces_cluster_score")
    op.execute("DROP INDEX IF EXISTS ix_faces_cluster_video")
    # pg_stat_statements is database-wide and may be used by operators/other
    # schemas, so a feature rollback deliberately leaves the extension installed.
