"""PostgreSQL-only pgvector baseline.

Revision ID: 20260829_pgvector
Revises:
"""

from alembic import op

from framewise.db.models import Base

revision = "20260829_pgvector"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(bind=op.get_bind())
