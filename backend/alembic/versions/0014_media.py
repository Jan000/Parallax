"""media: source kinds, images, videos/podcasts, transcripts

Revision ID: 0014
Revises: 0013
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sources", sa.Column("kind", sa.String(12), nullable=False, server_default="rss"))
    op.add_column("sources", sa.Column("transcribe", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("sources", sa.Column("media_config", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))
    op.add_column("sources", sa.Column("suggested", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    for name, typ in [
        ("media_type", sa.String(8)), ("image_url", sa.Text()), ("thumb_path", sa.Text()), ("media_url", sa.Text()),
        ("duration_s", sa.Integer()), ("transcript_source", sa.String(12)), ("transcript_state", sa.String(12)),
    ]:
        op.add_column("articles", sa.Column(name, typ, nullable=True))
    op.add_column("articles", sa.Column("transcribed_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE articles SET media_type = 'text'")
    op.alter_column("articles", "media_type", server_default="text", nullable=False)
    # Bilder-Job und Transkript-Job finden ihre Arbeit über Teilindizes
    op.create_index("ix_articles_thumb_todo", "articles", ["id"], postgresql_where=sa.text("image_url IS NOT NULL AND thumb_path IS NULL"))
    op.create_index("ix_articles_transcript_todo", "articles", ["id"], postgresql_where=sa.text("transcript_state = 'pending'"))
    op.add_column("stories", sa.Column("image_article_id", sa.BigInteger(), nullable=True))
    for name, typ, default in [
        ("media_thumbs", sa.Boolean(), "true"),
        ("whisper_enabled", sa.Boolean(), "true"),
        ("whisper_daily_minutes", sa.Integer(), "180"),
        ("youtube_transcripts", sa.Boolean(), "true"),
    ]:
        op.add_column("llm_settings", sa.Column(name, typ, nullable=False, server_default=sa.text(default)))
    op.add_column("llm_settings", sa.Column("youtube_status", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))


def downgrade() -> None:
    for c in ("youtube_status", "youtube_transcripts", "whisper_daily_minutes", "whisper_enabled", "media_thumbs"):
        op.drop_column("llm_settings", c)
    op.drop_column("stories", "image_article_id")
    op.drop_index("ix_articles_transcript_todo", "articles")
    op.drop_index("ix_articles_thumb_todo", "articles")
    for c in ("transcribed_at", "transcript_state", "transcript_source", "duration_s", "media_url", "thumb_path", "image_url", "media_type"):
        op.drop_column("articles", c)
    for c in ("suggested", "media_config", "transcribe", "kind"):
        op.drop_column("sources", c)
