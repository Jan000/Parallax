"""Belegprüfung von Analysen

Revision ID: 0020
Revises: 0019
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("story_analyses", sa.Column("verification", postgresql.JSONB()))
    op.add_column("topic_analyses", sa.Column("verification", postgresql.JSONB()))
    add = lambda *a, **k: op.add_column("llm_settings", sa.Column(*a, **k))  # noqa: E731
    add("verify_enabled", sa.Boolean(), nullable=False, server_default="true")
    add("verify_model", sa.String(128), nullable=False, server_default="claude-haiku-5-5")
    add("verify_daily_budget_eur", sa.Numeric(10, 4), nullable=False, server_default="0.30")


def downgrade() -> None:
    op.drop_column("story_analyses", "verification")
    op.drop_column("topic_analyses", "verification")
    for c in ("verify_enabled", "verify_model", "verify_daily_budget_eur"):
        op.drop_column("llm_settings", c)
