"""face_clusters.hero_failed: sticky hero-selection failure marker (issue #23)

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
Create Date: 2026-07-12 00:00:00.000000

compute_cluster_heroes re-selected every unreviewed hero-less cluster on EVERY
recluster pass. A cluster whose candidate detection frames are all purged/
unreadable never earns a hero_sha, so it was fully re-attempted (imread + decode
of its whole candidate set) on every future pass forever. This adds a persistent
boolean marker: pick_hero returning None flips it True and the pass skips it
thereafter.

Additive, NOT NULL with a server default of false, so every existing row reads as
"not failed" without a backfill. batch_alter_table keeps the add SQLite-safe (it
recreates the table under the WAL constraints) and is a plain ALTER TABLE ADD
COLUMN on Postgres — the same idiom as 7d2e9a4f1b63 / 376b0c78d5cd. The column
name matches the ORM mapped_column so Base.metadata.create_all (unit-test schema)
and the migrated schema stay identical.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a3b4c5d6e7f8'
down_revision: Union[str, Sequence[str], None] = 'f2a3b4c5d6e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('face_clusters', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('hero_failed', sa.Boolean(), nullable=False,
                      server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table('face_clusters', schema=None) as batch_op:
        batch_op.drop_column('hero_failed')
