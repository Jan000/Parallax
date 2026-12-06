"""anthropic credit tracking and topic analyses

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, ARRAY

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("credit_usd", sa.Numeric(12, 4), nullable=True))
    op.add_column("llm_settings", sa.Column("credit_set_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("llm_settings", sa.Column("credit_warn_usd", sa.Numeric(12, 4), nullable=False, server_default="5"))
    op.add_column("llm_settings", sa.Column("credit_exhausted", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("llm_usage", sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"))
    op.execute("UPDATE llm_usage SET cost_usd = cost_eur / 0.92")
    op.create_table(
        "topic_analyses",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("days", sa.SmallInteger(), nullable=False),
        sa.Column("depth", sa.String(16), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),  # queued | running | done | error | blocked
        sa.Column("article_ids", ARRAY(sa.BigInteger()), nullable=False, server_default="{}"),
        sa.Column("stats", JSONB(), nullable=False, server_default="{}"),
        sa.Column("est_cost_eur", sa.Numeric(12, 6), nullable=True),
        sa.Column("cost_eur", sa.Numeric(12, 6), nullable=True),
        sa.Column("result", JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("usage_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_topic_analyses_created", "topic_analyses", ["created_at"])


def downgrade() -> None:
    op.drop_table("topic_analyses")
    op.drop_column("llm_usage", "cost_usd")
    for c in ("credit_usd", "credit_set_at", "credit_warn_usd", "credit_exhausted"):
        op.drop_column("llm_settings", c)
