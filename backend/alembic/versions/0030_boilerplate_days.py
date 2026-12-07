"""Boilerplate-Erkennung: Zeitspanne, über die eine Zeile vorkam

Wiederholte Inhalte (mehrere Fassungen desselben Artikels, Liveticker) stehen meist nur ein, zwei Tage lang in vielen
Artikeln, echte Boilerplate dagegen dauerhaft. Gelernt wird daher erst, wenn eine Zeile über mehrere Tage
(Erscheinungsdatum der Artikel) auftaucht.

Revision ID: 0030
Revises: 0029
"""
from alembic import op
import sqlalchemy as sa

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("source_boilerplate", sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))


def downgrade() -> None:
    op.drop_column("source_boilerplate", "first_seen")
