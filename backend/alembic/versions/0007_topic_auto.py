"""per-topic automatic analyses (story analyses for a topic, recurring topic reports)

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

COLS = [
    ("auto_stories", sa.Boolean(), "false"),
    ("story_min_sources", sa.SmallInteger(), "3"),
    ("story_per_day", sa.SmallInteger(), "5"),
    ("auto_report", sa.Boolean(), "false"),
    ("report_every_h", sa.SmallInteger(), "24"),
    ("report_hour", sa.SmallInteger(), "7"),
    ("report_depth", sa.String(16), "'standard'"),
]


def upgrade() -> None:
    for name, typ, default in COLS:
        op.add_column("favorite_topics", sa.Column(name, typ, nullable=False, server_default=sa.text(default)))
    op.add_column("favorite_topics", sa.Column("story_model", sa.String(128), nullable=True))
    op.add_column("favorite_topics", sa.Column("story_effort", sa.String(8), nullable=True))
    op.add_column("favorite_topics", sa.Column("report_model", sa.String(128), nullable=True))
    op.add_column("favorite_topics", sa.Column("report_last_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("story_analyses", sa.Column("favorite_id", sa.Integer(), nullable=True))
    op.add_column("topic_analyses", sa.Column("favorite_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("topic_analyses", "favorite_id")
    op.drop_column("story_analyses", "favorite_id")
    for c in ["report_last_at", "report_model", "story_effort", "story_model"] + [c[0] for c in COLS]:
        op.drop_column("favorite_topics", c)
