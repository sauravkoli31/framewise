"""query-path indexes (audit 2026-07-11)

Revision ID: f2a3b4c5d6e7
Revises: 9f3a1c7b2e84
Create Date: 2026-07-11 00:00:00.000000

A query→index audit found hot paths doing full-table scans on unindexed columns
of tables that grow with the library. Each index below is named to match its ORM
Index() so ``Base.metadata.create_all`` (unit-test schema) and the migrated schema
stay identical (same convention as 9f3a1c7b2e84_sha_indexes).

Indexes added and the paths they serve:
  videos.abs_path                 -> upsert_video per-scan-file lookup (was O(N^2) rescan)
  videos.fs_created               -> default Library sort + "On this day" home row
  videos.(deleted, added_at)      -> progress-poll snapshot (1x/sec) + home feed rows
  videos.size                     -> size_min/max filter + "largest" sort
  jobs.(type, status)             -> progress snapshot type-IN + enqueue-dedupe guard
  jobs.finished_at                -> activity "recent" terminal-jobs sort
  face_clusters.status            -> review-queue listing/COUNT + candidate load + hero
  face_clusters.person_id         -> auto_merge cluster reassignment + purge delete
  faces.(frame_id)                -> FK: parent detection_frames DELETE existence check
  faces.(locked, person_id)       -> confirmed_person_ids_subq on every list/detail
  watch_history.watched_at        -> recent_watch sort + continue-watching lookup

On Postgres each index is built CREATE INDEX CONCURRENTLY (no ACCESS EXCLUSIVE lock
on the live table); CONCURRENTLY cannot run inside a transaction, so the PG path uses
an autocommit block with if_not_exists for idempotency. On SQLite a plain create_index
is used (must NOT be nested in batch_alter_table, which would copy the whole table).
"""
from typing import Sequence, Union

from alembic import op


revision: str = 'f2a3b4c5d6e7'
down_revision: Union[str, Sequence[str], None] = '9f3a1c7b2e84'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (table, index_name, [columns]). Names match the ORM Index() names exactly.
_INDEXES = [
    ("videos", "ix_videos_abs_path", ["abs_path"]),
    ("videos", "ix_videos_fs_created", ["fs_created"]),
    ("videos", "ix_videos_deleted_added", ["deleted", "added_at"]),
    ("videos", "ix_videos_size", ["size"]),
    ("jobs", "ix_jobs_type_status", ["type", "status"]),
    ("jobs", "ix_jobs_finished_at", ["finished_at"]),
    ("face_clusters", "ix_face_clusters_status", ["status"]),
    ("face_clusters", "ix_face_clusters_person_id", ["person_id"]),
    ("faces", "ix_faces_frame_id", ["frame_id"]),
    ("faces", "ix_faces_locked_person", ["locked", "person_id"]),
    ("watch_history", "ix_watch_history_watched_at", ["watched_at"]),
]


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for table, name, cols in _INDEXES:
                op.create_index(
                    name, table, cols,
                    postgresql_concurrently=True, if_not_exists=True,
                )
    else:
        for table, name, cols in _INDEXES:
            op.create_index(name, table, cols)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for table, name, _cols in _INDEXES:
                op.drop_index(
                    name, table_name=table,
                    postgresql_concurrently=True, if_exists=True,
                )
    else:
        for table, name, _cols in _INDEXES:
            op.drop_index(name, table_name=table)
