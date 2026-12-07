"""Datenqualität: Abrufstatus je Artikel, durchsuchbarer Volltext, Boilerplate, Belegprüfung im Chat

- articles.extract_status: Ergebnis des Volltextabrufs (ok, feed, jsonld, teaser, consent, paywall, http_403 …),
  damit die Volltextquote je Quelle sichtbar wird.
- source_boilerplate: Zeilen, die eine Quelle in vielen Artikeln wiederholt (Hinweise, Cookie-Texte …).
- articles.body_tsv: eigener Suchindex über Volltext/Transkript (Titel/Vorspann bleiben in tsv, damit
  Story-Suche und App-Suche nicht von beiläufigen Erwähnungen im Fließtext überschwemmt werden).
  Wird der Volltext geleert (Aufbewahrungsfrist), bleibt der Index erhalten.

Revision ID: 0029
Revises: 0028
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("articles", sa.Column("extract_status", sa.String(16), nullable=True))
    op.add_column("articles", sa.Column("body_tsv", TSVECTOR(), nullable=True))
    op.execute(
        """
        CREATE OR REPLACE FUNCTION articles_body_tsv_update() RETURNS trigger AS $$
        BEGIN
          -- Volltext geleert (Aufbewahrung): Index behalten; explizit gesetztes body_tsv bleibt unangetastet
          IF NEW.body_text IS NOT NULL THEN
            NEW.body_tsv := to_tsvector('simple', left(NEW.body_text, 12000));
          END IF;
          RETURN NEW;
        END $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        "CREATE TRIGGER trg_articles_body_tsv BEFORE INSERT OR UPDATE OF body_text ON articles "
        "FOR EACH ROW EXECUTE FUNCTION articles_body_tsv_update()"
    )
    op.execute("UPDATE articles SET body_tsv = to_tsvector('simple', left(body_text, 12000)) WHERE body_text IS NOT NULL")
    op.execute("CREATE INDEX ix_articles_body_tsv ON articles USING gin (body_tsv)")
    # Bestand: Status aus vorhandenen Daten ableiten
    op.execute("UPDATE articles SET extract_status = CASE WHEN body_text IS NOT NULL THEN 'ok' ELSE 'teaser' END WHERE media_type = 'text'")
    # Wiederkehrende Zeilen je Quelle (Boilerplate-Erkennung, app/ingest/boilerplate.py)
    op.create_table(
        "source_boilerplate",
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("line_hash", sa.String(16), primary_key=True),
        sa.Column("line", sa.Text(), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    # UN News: Feed-Links (/feed/view/…) liefern 404, die Artikelseite liegt ohne /feed/view
    op.execute(
        """UPDATE sources SET media_config = media_config || '{"link_rewrite": ["/feed/view/", "/"]}'::jsonb
           WHERE slug = 'un_news' AND NOT media_config ? 'link_rewrite'"""
    )
    # Belegprüfung von Antworten im Modus „Behauptung prüfen“
    op.add_column("chat_messages", sa.Column("verification", JSONB(), nullable=True))
    # Le Monde (English) antwortet ohne Abo mit HTTP 402
    op.execute("UPDATE sources SET paywall = 'hard' WHERE slug = 'lemonde' AND paywall = 'none'")


def downgrade() -> None:
    op.drop_column("chat_messages", "verification")
    op.drop_table("source_boilerplate")
    op.execute("DROP TRIGGER IF EXISTS trg_articles_body_tsv ON articles")
    op.execute("DROP FUNCTION IF EXISTS articles_body_tsv_update()")
    op.drop_index("ix_articles_body_tsv", table_name="articles")
    op.drop_column("articles", "body_tsv")
    op.drop_column("articles", "extract_status")
