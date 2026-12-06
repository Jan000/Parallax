"""live progress of running LLM calls

Revision ID: 0008
Revises: 0007
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_progress",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("ref_id", sa.BigInteger(), nullable=True),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("phase", sa.String(16), nullable=False, server_default="start"),
        sa.Column("section", sa.String(32), nullable=True),
        sa.Column("counts", JSONB(), nullable=False, server_default="{}"),
        sa.Column("headline", sa.Text(), nullable=True),
        sa.Column("thinking", sa.Text(), nullable=False, server_default=""),
        sa.Column("output_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expected_ms", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(16), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_llm_progress_ref", "llm_progress", ["purpose", "ref_id", "started_at"])


def downgrade() -> None:
    op.drop_table("llm_progress")
