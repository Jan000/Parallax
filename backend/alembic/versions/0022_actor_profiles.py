"""Zwischenspeicher für Akteursprofile (KI-gestützte Aussagen-Zuordnung)

Revision ID: 0022
Revises: 0021
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "actor_profiles",
        sa.Column("key", sa.String(160), primary_key=True),  # name|days
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("actor_profiles")
