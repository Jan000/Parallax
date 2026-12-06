"""Studien-Archiv: alle je abgerufenen Studien (Metadaten, Abstract, Volltext, Originaldatei)

Revision ID: 0019
Revises: 0018
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "studies",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("openalex_id", sa.String(32), unique=True),
        sa.Column("doi", sa.String(255), index=True),
        sa.Column("title", sa.Text()),
        sa.Column("year", sa.SmallInteger()),
        sa.Column("meta", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("abstract", sa.Text()),
        sa.Column("fulltext", sa.Text()),
        sa.Column("fulltext_source", sa.String(16)),  # europepmc | core | pdf | html
        sa.Column("fulltext_url", sa.Text()),
        sa.Column("fulltext_status", sa.Text()),
        sa.Column("file_path", sa.Text()),  # Originaldatei unter /data/media/studies/
        sa.Column("file_bytes", sa.Integer()),
        sa.Column("fulltext_at", sa.DateTime(timezone=True)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("use_count", sa.Integer(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    op.drop_table("studies")
