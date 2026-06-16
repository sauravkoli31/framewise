"""videos.size -> BigInteger (file bytes overflow INT4 on Postgres for >2GB files)

Revision ID: a2b3c4d5e6f7
Revises: f1a2b3c4d5e6
Create Date: 2026-06-16 19:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a2b3c4d5e6f7'
down_revision: Union[str, Sequence[str], None] = 'f1a2b3c4d5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Postgres INTEGER is 32-bit (max ~2.15e9); a video file size in bytes
    # exceeds it past ~2GB. Widen to BIGINT. (SQLite INTEGER is already 64-bit,
    # so this is a no-op there; batch mode recreates the table.)
    with op.batch_alter_table('videos', schema=None) as batch_op:
        batch_op.alter_column('size', existing_type=sa.Integer(),
                              type_=sa.BigInteger(), existing_nullable=True)


def downgrade() -> None:
    with op.batch_alter_table('videos', schema=None) as batch_op:
        batch_op.alter_column('size', existing_type=sa.BigInteger(),
                              type_=sa.Integer(), existing_nullable=True)
