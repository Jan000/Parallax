"""configurable automatic analysis schedule

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name, typ, default in [
        ("auto_enabled", sa.Boolean(), "true"),
        ("auto_from_hour", sa.SmallInteger(), "6"),
        ("auto_to_hour", sa.SmallInteger(), "23"),
        ("auto_interval_min", sa.SmallInteger(), "60"),
        ("auto_per_run", sa.SmallInteger(), "3"),
        ("auto_min_bubbles", sa.SmallInteger(), "2"),
        ("auto_reanalyze", sa.Boolean(), "true"),
    ]:
        op.add_column("llm_settings", sa.Column(name, typ, nullable=False, server_default=sa.text(default)))
    op.add_column("llm_settings", sa.Column("auto_last_run_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("story_analyses", sa.Column("trigger", sa.String(8), nullable=False, server_default="manual"))
    # bisherige automatische Läufe (Cron :20/:50, Start in den ersten Sekunden) nachträglich markieren
    op.execute(
        """UPDATE story_analyses SET trigger = 'auto'
           WHERE extract(minute FROM created_at) IN (20, 21, 50, 51)"""
    )


def downgrade() -> None:
    op.drop_column("story_analyses", "trigger")
    for c in ("auto_last_run_at", "auto_reanalyze", "auto_min_bubbles", "auto_per_run", "auto_interval_min", "auto_to_hour", "auto_from_hour", "auto_enabled"):
        op.drop_column("llm_settings", c)
