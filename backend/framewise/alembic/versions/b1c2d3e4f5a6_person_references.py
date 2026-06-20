"""person_references table + people.cover_crop_sha

Revision ID: b1c2d3e4f5a6
Revises: a2b3c4d5e6f7
Create Date: 2026-06-20 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b1c2d3e4f5a6'
down_revision: Union[str, Sequence[str], None] = 'a2b3c4d5e6f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'person_references',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('person_id', sa.Integer(), sa.ForeignKey('people.id'), nullable=True),
        sa.Column('status', sa.String(), nullable=False, server_default='pending'),
        sa.Column('failure_reason', sa.String(), nullable=True),
        sa.Column('embedding', sa.LargeBinary(), nullable=True),
        sa.Column('crop_sha', sa.String(), nullable=True),
        sa.Column('image_sha', sa.String(), nullable=True),
        sa.Column('det_score', sa.Float(), nullable=True),
        sa.Column('quality_flags', sa.Integer(), nullable=True),
        sa.Column('faces_detected', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_person_references_person_id', 'person_references', ['person_id'])
    op.create_index('ix_person_references_status_created', 'person_references',
                    ['status', 'created_at'])

    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cover_crop_sha', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_index('ix_person_references_status_created', table_name='person_references')
    op.drop_index('ix_person_references_person_id', table_name='person_references')
    op.drop_table('person_references')

    with op.batch_alter_table('people', schema=None) as batch_op:
        batch_op.drop_column('cover_crop_sha')
