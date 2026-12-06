"""chat: research assistant sessions, messages, confirmable actions

Revision ID: 0015
Revises: 0014
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False, server_default="Neue Recherche"),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("context", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("cost_eur", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False, server_default="idle"),  # idle | running | waiting
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("session_id", sa.BigInteger(), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("role", sa.String(12), nullable=False),  # user | assistant
        sa.Column("content", JSONB(), nullable=False),  # Anthropic-Content-Blöcke (inkl. tool_use/tool_result/thinking)
        sa.Column("cost_eur", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "chat_actions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("session_id", sa.BigInteger(), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("tool_use_id", sa.String(64), nullable=False),
        sa.Column("tool", sa.String(48), nullable=False),
        sa.Column("input", JSONB(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("quote", JSONB()),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),  # pending | confirmed | declined | done | failed
        sa.Column("result", JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    for name, typ, default in [
        ("chat_enabled", sa.Boolean(), "true"),
        ("chat_model", sa.String(64), "'claude-sonnet-5-5'"),
        ("chat_effort", sa.String(8), "'medium'"),
        ("chat_daily_budget_eur", sa.Numeric(8, 2), "0.50"),
        ("chat_max_rounds", sa.Integer(), "8"),
    ]:
        op.add_column("llm_settings", sa.Column(name, typ, nullable=False, server_default=sa.text(default)))


def downgrade() -> None:
    for c in ("chat_max_rounds", "chat_daily_budget_eur", "chat_effort", "chat_model", "chat_enabled"):
        op.drop_column("llm_settings", c)
    op.drop_table("chat_actions")
    op.drop_table("chat_messages")
    op.drop_table("chat_sessions")
