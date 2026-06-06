"""watch_history unique video_id

Revision ID: c1d2e3f4a5b6
Revises: 376b0c78d5cd
Create Date: 2026-06-06 16:30:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c1d2e3f4a5b6'
down_revision: Union[str, Sequence[str], None] = '376b0c78d5cd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Enforce one watch_history row per video so the watch upsert can't race
    into duplicate rows."""
    with op.batch_alter_table('watch_history', schema=None) as batch_op:
        batch_op.create_unique_constraint('uq_watch_history_video_id', ['video_id'])


def downgrade() -> None:
    with op.batch_alter_table('watch_history', schema=None) as batch_op:
        batch_op.drop_constraint('uq_watch_history_video_id', type_='unique')
