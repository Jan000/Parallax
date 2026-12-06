"""briefings: regelmäßige Audio-Briefings (Sprechskript, Zeitplan, eigenes Budget)

Revision ID: 0016
Revises: 0015
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "briefings",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("trigger", sa.String(8), nullable=False, server_default="auto"),  # auto | manual
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="running"),  # running | done | empty | failed
        sa.Column("title", sa.Text()),
        sa.Column("sections", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),  # [{heading, text, story_ids}]
        sa.Column("story_ids", ARRAY(sa.BigInteger()), nullable=False, server_default="{}"),
        sa.Column("model", sa.String(64)),
        sa.Column("minutes", sa.SmallInteger(), nullable=False, server_default="5"),
        sa.Column("cost_eur", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("error", sa.Text()),
        sa.Column("heard_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_briefings_created", "briefings", ["created_at"])
    add = lambda *a, **k: op.add_column("llm_settings", sa.Column(*a, **k))  # noqa: E731
    add("briefing_enabled", sa.Boolean(), nullable=False, server_default="true")
    add("briefing_times", ARRAY(sa.String(5)), nullable=False, server_default="{07:00,18:00}")  # feste Uhrzeiten (leer = Takt)
    add("briefing_interval_h", sa.SmallInteger(), nullable=False, server_default="0")  # 0 = feste Uhrzeiten
    add("briefing_from_hour", sa.SmallInteger(), nullable=False, server_default="7")
    add("briefing_to_hour", sa.SmallInteger(), nullable=False, server_default="22")
    add("briefing_minutes", sa.SmallInteger(), nullable=False, server_default="5")
    add("briefing_categories", ARRAY(sa.String(32)), nullable=False, server_default="{}")  # leer = alle Ressorts
    add("briefing_dossiers", sa.Boolean(), nullable=False, server_default="true")
    add("briefing_favorites", sa.Boolean(), nullable=False, server_default="true")
    add("briefing_model", sa.String(64), nullable=False, server_default="claude-sonnet-5-5")
    add("briefing_daily_budget_eur", sa.Numeric(8, 2), nullable=False, server_default="0.15")
    add("briefing_last_run_at", sa.DateTime(timezone=True))
    add("briefing_last_status", sa.Text())


def downgrade() -> None:
    for c in ("briefing_enabled", "briefing_times", "briefing_interval_h", "briefing_from_hour", "briefing_to_hour", "briefing_minutes",
              "briefing_categories", "briefing_dossiers", "briefing_favorites", "briefing_model", "briefing_daily_budget_eur",
              "briefing_last_run_at", "briefing_last_status"):
        op.drop_column("llm_settings", c)
    op.drop_index("ix_briefings_created", "briefings")
    op.drop_table("briefings")
