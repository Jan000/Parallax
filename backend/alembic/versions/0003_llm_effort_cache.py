"""llm effort setting and cache token accounting

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("effort", sa.String(8), nullable=False, server_default="medium"))
    op.add_column("llm_settings", sa.Column("min_sources", sa.SmallInteger(), nullable=False, server_default="4"))
    op.add_column("llm_usage", sa.Column("cache_read_tokens", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("llm_usage", sa.Column("cache_write_tokens", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("llm_usage", sa.Column("served_model", sa.String(128), nullable=True))
    op.add_column("llm_usage", sa.Column("duration_ms", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE llm_settings SET primary_model = 'claude-opus-5-5', fallback_model = 'claude-sonnet-5-5' WHERE primary_model = ''"
    )


def downgrade() -> None:
    for c in ("cache_read_tokens", "cache_write_tokens", "served_model", "duration_ms"):
        op.drop_column("llm_usage", c)
    op.drop_column("llm_settings", "min_sources")
    op.drop_column("llm_settings", "effort")
