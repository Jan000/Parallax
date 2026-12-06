"""Story-Analyse: einstellbare Höchstzahl ausgewerteter Artikel

Revision ID: 0018
Revises: 0017
"""
from alembic import op
import sqlalchemy as sa

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("story_max_articles", sa.SmallInteger(), nullable=False, server_default="24"))


def downgrade() -> None:
    op.drop_column("llm_settings", "story_max_articles")
