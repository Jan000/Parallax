"""Zitierte Studien je Story-Analyse

Revision ID: 0021
Revises: 0020
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("story_analyses", sa.Column("cited_studies", postgresql.JSONB()))


def downgrade() -> None:
    op.drop_column("story_analyses", "cited_studies")
