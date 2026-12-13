"""Option „KI-Feinzuordnung“: Haiku prüft kleine, neue Storys gegen nahe Kandidaten (eigenes Tagesbudget);
stories.judged_at merkt geprüfte Storys. Außerdem strengere Dubletten-Zusammenführung der Gruppierung (0,93).

Revision ID: 0037
Revises: 0036
"""
from alembic import op
import sqlalchemy as sa

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("cluster_judge_enabled", sa.Boolean, nullable=False, server_default="false"))
    op.add_column("llm_settings", sa.Column("cluster_judge_model", sa.String(128), nullable=False, server_default="claude-haiku-5-5"))
    op.add_column("llm_settings", sa.Column("cluster_judge_daily_budget_eur", sa.Numeric(10, 4), nullable=False, server_default="0.10"))
    op.add_column("llm_settings", sa.Column("cluster_judge_last_run_at", sa.DateTime(timezone=True)))
    op.add_column("llm_settings", sa.Column("cluster_judge_last_status", sa.Text))
    op.add_column("stories", sa.Column("judged_at", sa.DateTime(timezone=True)))
    # Auswertung 12/2026: Zusammenführen unter 0,93 mittlerer Ähnlichkeit betraf nur zu 56–67 % dasselbe Ereignis
    op.execute("UPDATE llm_settings SET grouping_merge_threshold = 0.93 WHERE grouping_merge_threshold < 0.93")
    op.alter_column("llm_settings", "grouping_merge_threshold", server_default="0.93")


def downgrade() -> None:
    op.alter_column("llm_settings", "grouping_merge_threshold", server_default="0.895")
    op.drop_column("stories", "judged_at")
    for c in ("cluster_judge_last_status", "cluster_judge_last_run_at", "cluster_judge_daily_budget_eur", "cluster_judge_model", "cluster_judge_enabled"):
        op.drop_column("llm_settings", c)
