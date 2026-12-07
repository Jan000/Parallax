"""Recherche-Assistent: wählbare Recherchetiefe (Standard in den Einstellungen, zuletzt gewählte je Gespräch)

Revision ID: 0033
Revises: 0032
"""
from alembic import op
import sqlalchemy as sa

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("chat_depth", sa.String(12), nullable=False, server_default="gruendlich"))
    op.add_column("chat_sessions", sa.Column("depth", sa.String(12), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("chat_sessions", "depth")
    op.drop_column("llm_settings", "chat_depth")
