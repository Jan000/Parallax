"""Recherche-Assistent: Websuche (Anthropic-Server-Werkzeug) an/aus und Höchstzahl je Antwort

Revision ID: 0028
Revises: 0027
"""
from alembic import op
import sqlalchemy as sa

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("chat_web_search", sa.Boolean(), nullable=False, server_default="true"))
    op.add_column("llm_settings", sa.Column("chat_web_search_max", sa.Integer(), nullable=False, server_default="5"))


def downgrade() -> None:
    op.drop_column("llm_settings", "chat_web_search_max")
    op.drop_column("llm_settings", "chat_web_search")
