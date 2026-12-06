"""persist summarized thinking with analyses

Revision ID: 0009
Revises: 0008
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("story_analyses", sa.Column("thinking", sa.Text(), nullable=True))
    op.add_column("topic_analyses", sa.Column("thinking", sa.Text(), nullable=True))
    # bereits mitgeschnittene Denk-Zusammenfassungen übernehmen (soweit noch vorhanden)
    op.execute(
        """UPDATE topic_analyses t SET thinking = p.thinking FROM llm_progress p
           WHERE p.purpose = 'topic_analysis' AND p.ref_id = t.id AND p.status = 'ok' AND p.thinking <> ''"""
    )


def downgrade() -> None:
    op.drop_column("topic_analyses", "thinking")
    op.drop_column("story_analyses", "thinking")
