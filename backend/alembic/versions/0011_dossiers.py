"""living dossiers: schedule, model choice, richer versions

Revision ID: 0011
Revises: 0010
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("dossiers", sa.Column("auto_update", sa.Boolean(), nullable=False, server_default=sa.text("true")))
    op.add_column("dossiers", sa.Column("update_hour", sa.SmallInteger(), nullable=False, server_default="7"))
    op.add_column("dossiers", sa.Column("model", sa.String(128), nullable=True))
    op.add_column("dossiers", sa.Column("effort", sa.String(8), nullable=True))
    op.add_column("dossiers", sa.Column("max_articles", sa.SmallInteger(), nullable=False, server_default="40"))
    op.add_column("dossiers", sa.Column("days_initial", sa.SmallInteger(), nullable=False, server_default="14"))
    op.add_column("dossiers", sa.Column("last_update_status", sa.String(16), nullable=True))
    op.add_column("dossiers", sa.Column("last_update_detail", sa.Text(), nullable=True))
    op.alter_column("dossiers", "update_interval_h", server_default="24")
    op.alter_column("dossiers", "match_threshold", server_default="0.87")
    for name, typ, default in [
        ("open_questions", JSONB(), "'[]'::jsonb"),
        ("trigger", sa.String(8), "'auto'"),
        ("new_article_count", sa.Integer(), "0"),
    ]:
        op.add_column("dossier_versions", sa.Column(name, typ, nullable=False, server_default=sa.text(default)))
    op.add_column("dossier_versions", sa.Column("cost_eur", sa.Numeric(12, 6), nullable=True))
    op.add_column("dossier_versions", sa.Column("usage_id", sa.BigInteger(), nullable=True))
    op.add_column("dossier_versions", sa.Column("thinking", sa.Text(), nullable=True))
    op.create_index("ix_ticker_matched_at", "dossier_ticker", ["matched_at"])


def downgrade() -> None:
    op.drop_index("ix_ticker_matched_at", "dossier_ticker")
    for c in ("thinking", "usage_id", "cost_eur", "new_article_count", "trigger", "open_questions"):
        op.drop_column("dossier_versions", c)
    for c in ("last_update_detail", "last_update_status", "days_initial", "max_articles", "effort", "model", "update_hour", "auto_update"):
        op.drop_column("dossiers", c)
