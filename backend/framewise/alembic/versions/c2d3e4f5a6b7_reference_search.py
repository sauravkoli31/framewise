from alembic import op
import sqlalchemy as sa

revision = "c2d3e4f5a6b7"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("person_references", sa.Column("bbox", sa.Text(), nullable=True))
    op.add_column("person_references", sa.Column("image_w", sa.Integer(), nullable=True))
    op.add_column("person_references", sa.Column("image_h", sa.Integer(), nullable=True))
    op.create_index("ix_faces_match_scan", "faces", ["quality_flags", "ignored"])
    op.create_table(
        "reference_searches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("person_id", sa.Integer(), sa.ForeignKey("people.id"), nullable=True),
        sa.Column("reference_ids", sa.Text(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("result", sa.Text(), nullable=True),
        sa.Column("failure_reason", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )


def downgrade() -> None:
    op.drop_table("reference_searches")
    op.drop_index("ix_faces_match_scan", table_name="faces")
    op.drop_column("person_references", "image_h")
    op.drop_column("person_references", "image_w")
    op.drop_column("person_references", "bbox")
