"""favorite topics and saved stories

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "favorite_topics",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column("days", sa.SmallInteger(), nullable=False, server_default="7"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ux_favorite_topics_query", "favorite_topics", [sa.text("lower(query)")], unique=True)
    op.create_table(
        "saved_stories",
        sa.Column("story_id", sa.BigInteger(), sa.ForeignKey("stories.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("saved_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
    )
    op.create_index("ix_llm_usage_ref", "llm_usage", ["purpose", "ref_id"])
    op.add_column("story_analyses", sa.Column("usage_id", sa.BigInteger(), nullable=True))
    # bestehende Analysen ihrem Verbrauchseintrag zuordnen (gleiche Story, gleiches Modell, zeitlich nächster Aufruf)
    op.execute(
        """UPDATE story_analyses sa SET usage_id = (
             SELECT u.id FROM llm_usage u
             WHERE u.purpose = 'story_analysis' AND u.ref_id = sa.story_id AND u.status = 'ok'
               AND coalesce(u.served_model, u.model) = sa.model
             ORDER BY abs(extract(epoch FROM u.ts - sa.created_at)) LIMIT 1)"""
    )


def downgrade() -> None:
    op.drop_column("story_analyses", "usage_id")
    op.drop_index("ix_llm_usage_ref", "llm_usage")
    op.drop_table("saved_stories")
    op.drop_table("favorite_topics")
