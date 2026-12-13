"""Artikel: normalisierte Überschrift (ohne Rubrik-Präfix) mit Trigramm-Index – Signal fürs Clustern
(wortgleiche Agenturmeldungen verschiedener Quellen sicher derselben Story zuordnen)

Revision ID: 0036
Revises: 0035
"""
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    # „Fußball-Bundesliga: Köln schlägt …“ / „Ukraine-Krieg | …“ → „köln schlägt …“: nur kurze Rubriken (≤ 3 Wörter),
    # damit inhaltliche Teile wie „Djokovic zur Tragödie von Baric: …“ erhalten bleiben
    op.execute(r"""ALTER TABLE articles ADD COLUMN title_key text
                   GENERATED ALWAYS AS (lower(regexp_replace(title, '^[^:|\s]+(\s[^:|\s]+){0,2}\s?[:|]\s+', ''))) STORED""")
    op.execute("CREATE INDEX ix_articles_title_trgm ON articles USING gin (title_key gin_trgm_ops)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_articles_title_trgm")
    op.execute("ALTER TABLE articles DROP COLUMN IF EXISTS title_key")
