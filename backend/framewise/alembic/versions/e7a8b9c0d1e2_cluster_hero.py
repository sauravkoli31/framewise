"""face_clusters: hero_face_id + hero_sha for the Review hero landing.

Revision ID: e7a8b9c0d1e2
Revises: d4e5f6a7b8c9
Create Date: 2026-06-11 00:00:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'e7a8b9c0d1e2'
down_revision: Union[str, Sequence[str], None] = 'd4e5f6a7b8c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("face_clusters", sa.Column("hero_face_id", sa.Integer(), nullable=True))
    op.add_column("face_clusters", sa.Column("hero_sha", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("face_clusters", "hero_sha")
    op.drop_column("face_clusters", "hero_face_id")
