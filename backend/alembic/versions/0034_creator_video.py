"""Creator-Modus: animiertes Video (Stimme, Sprechtempo, Renderstatus je Ergebnis)

Revision ID: 0034
Revises: 0033
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("llm_settings", sa.Column("creator_voice", sa.String(20), nullable=False, server_default="thorsten"))
    op.add_column("llm_settings", sa.Column("creator_speech_rate", sa.Float(), nullable=False, server_default="1.0"))
    op.add_column("creator_outputs", sa.Column("video", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("creator_outputs", "video")
    op.drop_column("llm_settings", "creator_speech_rate")
    op.drop_column("llm_settings", "creator_voice")
