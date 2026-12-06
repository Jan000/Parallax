"""bubble side for blindspot detection

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bubbles", sa.Column("side", sa.String(8), nullable=False, server_default="none"))
    op.add_column("stories", sa.Column("blindspot_side", sa.String(8), nullable=True))


def downgrade() -> None:
    op.drop_column("stories", "blindspot_side")
    op.drop_column("bubbles", "side")
