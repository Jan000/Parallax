"""Creator-Profil: Name/Handle und Akzentfarbe auf den Faktenkarten, Standard für Format, Ton und Länge

Revision ID: 0031
Revises: 0030
"""
from alembic import op
import sqlalchemy as sa

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("creator_handle", sa.String(60), nullable=False, server_default=""))
    op.add_column("llm_settings", sa.Column("creator_accent", sa.String(7), nullable=False, server_default="#E0A23A"))
    op.add_column("llm_settings", sa.Column("creator_format", sa.String(8), nullable=False, server_default="9x16"))
    op.add_column("llm_settings", sa.Column("creator_tone", sa.String(10), nullable=False, server_default="sachlich"))
    op.add_column("llm_settings", sa.Column("creator_seconds", sa.SmallInteger(), nullable=False, server_default="60"))


def downgrade() -> None:
    for c in ("creator_handle", "creator_accent", "creator_format", "creator_tone", "creator_seconds"):
        op.drop_column("llm_settings", c)
