"""source op columns (op_worker_id / op_lease_until / op_job_id) for source_ops

Revision ID: d4e5f6a7b8c9
Revises: c2d3e4f5a6b7
Create Date: 2026-06-20 13:40:00.000000

The source_ops state engine serializes all source-scoped mutations via a guarded
compare-and-swap on `sources`. `status` already exists; this adds the lease/owner
bookkeeping columns the CAS executor reads and writes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7d2e9a4f1b63'
down_revision: Union[str, Sequence[str], None] = 'c2d3e4f5a6b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # All nullable, no server default: a NULL op_worker_id means "unclaimed".
    # batch mode recreates the table on SQLite (it can't ALTER ADD with the WAL
    # constraints cleanly); plain add_column on Postgres.
    with op.batch_alter_table('sources', schema=None) as batch_op:
        batch_op.add_column(sa.Column('op_worker_id', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('op_lease_until', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('op_job_id', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('sources', schema=None) as batch_op:
        batch_op.drop_column('op_job_id')
        batch_op.drop_column('op_lease_until')
        batch_op.drop_column('op_worker_id')
