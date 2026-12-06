"""topic groups for the overview start page + grouping settings

Revision ID: 0012
Revises: 0011
"""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "story_groups",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("label", sa.String(96), nullable=False),
        sa.Column("category", sa.String(32), nullable=False, server_default="Panorama"),
        sa.Column("status", sa.String(12), nullable=False, server_default="active"),
        sa.Column("story_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("relevance", sa.Float(), nullable=False, server_default="0"),
        sa.Column("last_updated", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_story_groups_status_updated", "story_groups", ["status", "last_updated"])
    op.add_column("stories", sa.Column("group_id", sa.BigInteger(), sa.ForeignKey("story_groups.id", ondelete="SET NULL"), nullable=True))
    op.create_index("ix_stories_group_id", "stories", ["group_id"])
    for name, typ, default in [
        ("grouping_enabled", sa.Boolean(), "true"),
        ("grouping_model", sa.String(128), "'claude-haiku-5-5'"),
        ("grouping_from_hour", sa.SmallInteger(), "6"),
        ("grouping_to_hour", sa.SmallInteger(), "23"),
        ("grouping_interval_min", sa.Integer(), "120"),
        ("grouping_max_stories", sa.Integer(), "150"),
        ("grouping_min_sources", sa.SmallInteger(), "2"),
        ("grouping_daily_budget_eur", sa.Numeric(10, 4), "0.10"),
        ("grouping_merge", sa.Boolean(), "true"),
        ("grouping_merge_threshold", sa.Float(), "0.895"),
    ]:
        op.add_column("llm_settings", sa.Column(name, typ, nullable=False, server_default=sa.text(default)))
    op.add_column("llm_settings", sa.Column("grouping_last_run_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("llm_settings", sa.Column("grouping_last_status", sa.Text(), nullable=True))


def downgrade() -> None:
    for c in ("grouping_last_status", "grouping_last_run_at", "grouping_merge_threshold", "grouping_merge", "grouping_daily_budget_eur",
              "grouping_min_sources", "grouping_max_stories", "grouping_interval_min", "grouping_to_hour", "grouping_from_hour",
              "grouping_model", "grouping_enabled"):
        op.drop_column("llm_settings", c)
    op.drop_index("ix_stories_group_id", "stories")
    op.drop_column("stories", "group_id")
    op.drop_index("ix_story_groups_status_updated", "story_groups")
    op.drop_table("story_groups")
