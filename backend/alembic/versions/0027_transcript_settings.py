"""Transkription einstellbar (Takt, YouTube je Lauf, Abstand) und Bearbeitungsdauer je Beitrag

Revision ID: 0027
Revises: 0026
"""
from alembic import op
import sqlalchemy as sa

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("transcribe_every_min", sa.Integer(), nullable=False, server_default="10"))
    op.add_column("llm_settings", sa.Column("youtube_per_run", sa.Integer(), nullable=False, server_default="6"))
    op.add_column("llm_settings", sa.Column("youtube_gap_s", sa.Integer(), nullable=False, server_default="20"))
    op.add_column("articles", sa.Column("transcribe_s", sa.Float()))  # Bearbeitungszeit des Transkripts


def downgrade() -> None:
    op.drop_column("articles", "transcribe_s")
    for c in ("youtube_gap_s", "youtube_per_run", "transcribe_every_min"):
        op.drop_column("llm_settings", c)
