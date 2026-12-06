"""hardening: Backups, Datenaufbewahrung, Abo-Login je Quelle, Dossier-Benachrichtigungen

Revision ID: 0017
Revises: 0016
"""
from alembic import op
import sqlalchemy as sa

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    add = lambda *a, **k: op.add_column("llm_settings", sa.Column(*a, **k))  # noqa: E731
    add("backup_hour", sa.SmallInteger(), nullable=False, server_default="3")
    add("backup_keep_days", sa.SmallInteger(), nullable=False, server_default="14")
    add("retention_fulltext_days", sa.Integer(), nullable=False, server_default="180")  # 0 = nie kürzen
    add("retention_briefings_days", sa.Integer(), nullable=False, server_default="90")
    add("retention_jobs_days", sa.Integer(), nullable=False, server_default="14")
    add("retention_last_run_at", sa.DateTime(timezone=True))
    add("retention_last_status", sa.Text())
    op.add_column("dossiers", sa.Column("notify", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("sources", sa.Column("login_at", sa.DateTime(timezone=True)))
    op.add_column("sources", sa.Column("login_status", sa.Text()))


def downgrade() -> None:
    for c in ("backup_hour", "backup_keep_days", "retention_fulltext_days", "retention_briefings_days", "retention_jobs_days",
              "retention_last_run_at", "retention_last_status"):
        op.drop_column("llm_settings", c)
    op.drop_column("dossiers", "notify")
    op.drop_column("sources", "login_at")
    op.drop_column("sources", "login_status")
