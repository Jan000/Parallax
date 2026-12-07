"""Creator-Ergebnisse: Status (Entwurf/veröffentlicht) und Hinweis, wenn neuere Analysen das Video überholen

Revision ID: 0032
Revises: 0031
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("creator_outputs", sa.Column("status", sa.String(12), nullable=False, server_default="draft"))
    op.add_column("creator_outputs", sa.Column("published_at", sa.DateTime(timezone=True)))
    op.add_column("creator_outputs", sa.Column("freshness", JSONB))
    op.create_index("ix_creator_outputs_status", "creator_outputs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_creator_outputs_status", "creator_outputs")
    for c in ("status", "published_at", "freshness"):
        op.drop_column("creator_outputs", c)
