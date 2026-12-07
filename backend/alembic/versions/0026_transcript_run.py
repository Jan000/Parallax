"""Letzter Transkriptions-Lauf (Zeit, Ergebnis, YouTube-Drosselung) für die Warteschlangen-Anzeige

Revision ID: 0026
Revises: 0025
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("transcript_run", postgresql.JSONB(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("llm_settings", "transcript_run")
