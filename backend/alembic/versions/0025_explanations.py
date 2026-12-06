"""Erklärstufen (einfach/standard/experte) mit Glossar und Vorgeschichte

Revision ID: 0025
Revises: 0024
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "explanations",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),  # story | topic
        sa.Column("ref_id", sa.BigInteger(), nullable=False),  # Analyse-ID
        sa.Column("level", sa.String(10), nullable=False),  # einfach | standard | experte
        sa.Column("result", postgresql.JSONB(), nullable=False),
        sa.Column("model", sa.String(64)),
        sa.Column("cost_eur", sa.Numeric(12, 6)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("kind", "ref_id", "level"),
    )


def downgrade() -> None:
    op.drop_table("explanations")
