"""index content-addressed sha columns (purge/GC perf)

Revision ID: 9f3a1c7b2e84
Revises: 7d2e9a4f1b63
Create Date: 2026-06-24 11:00:00.000000

The set-based orphan-sha computation and the deferred GC sweeper probe every
holder table's sha column library-wide (one correlated membership query per holder
in framewise.sources.purge.HOLDERS). Without an index each probe is a full table
scan; on a large library that turns purge/GC into an O(rows) sequential scan per
kind. Add a plain b-tree index on each content-addressed sha column.

PORT NOTE (reconciled to current master schema): the source branch indexed five
holder columns; on master the PersonReference model adds two MORE content-addressed
sha holders (``person_references.crop_sha`` as a second CROP holder,
``person_references.image_sha`` as the sole REFERENCE holder). Both are probed by
``orphan_shas`` / the GC sweeper, so they get indexes too. The column list here is
the exact union of every sha column in ``purge.HOLDERS``.

On Postgres the indexes are built with CREATE INDEX CONCURRENTLY so the build
does not take an ACCESS EXCLUSIVE lock on a live table. CONCURRENTLY cannot run
inside a transaction block, and Alembic wraps the whole migration in one txn, so
we open an autocommit block for the PG path. On SQLite (tests, single-writer) a
plain create_index is fine — and it must NOT be nested in batch_alter_table,
which would copy the whole table.
"""
from typing import Sequence, Union

from alembic import op


revision: str = '9f3a1c7b2e84'
down_revision: Union[str, Sequence[str], None] = '7d2e9a4f1b63'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (table, sha column) for every content-addressed artifact holder on master.
# Exactly the union of sha columns in framewise.sources.purge.HOLDERS. Index names
# match the ORM auto-names (ix_<table>_<col>) so create_all stays in sync.
_SHA_COLS = [
    ("faces", "crop_sha"),
    ("detection_frames", "image_sha"),
    ("preview_frames", "image_sha"),
    ("videos", "thumbnail_sha"),
    ("face_clusters", "hero_sha"),
    ("person_references", "crop_sha"),
    ("person_references", "image_sha"),
]


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # CONCURRENTLY can't run in a txn -> autocommit block. if_not_exists keeps
        # the migration idempotent if a manual/partial index already exists.
        with op.get_context().autocommit_block():
            for table, col in _SHA_COLS:
                op.create_index(
                    f"ix_{table}_{col}", table, [col],
                    postgresql_concurrently=True, if_not_exists=True,
                )
    else:
        for table, col in _SHA_COLS:
            op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for table, col in _SHA_COLS:
                op.drop_index(
                    f"ix_{table}_{col}", table_name=table,
                    postgresql_concurrently=True, if_exists=True,
                )
    else:
        for table, col in _SHA_COLS:
            op.drop_index(f"ix_{table}_{col}", table_name=table)
