"""Quellen: optionale zweite Bubble („Grenzfall“) für Medien, die nicht eindeutig in eine Schublade passen

Erstbelegung nach den bereits im Katalog stehenden Werten (lean_lr, establishment), ohne neue Einzelwertung:
1. Leitmedium mit establishment ≤ 0,8 und |lean_lr| ≥ 0,9 → angrenzende Alternativ-Bubble derselben Seite
2. Alternativmedium mit establishment ≥ 0,5 → Leitmedien derselben Seite
3. Boulevard mit |lean_lr| ≥ 0,8 → Leitmedien (establishment ≥ 0,8) bzw. Alternativ derselben Seite

Revision ID: 0035
Revises: 0034
"""
from alembic import op
import sqlalchemy as sa

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

RULE = """
UPDATE sources s SET secondary_bubble_id = (SELECT id FROM bubbles WHERE slug = x.target)
FROM (
  SELECT s.id,
    CASE
      WHEN b.slug IN ('leitmedien_links', 'leitmedien_rechts') AND s.establishment <= 0.8 AND abs(s.lean_lr) >= 0.9
        THEN 'alternativ_' || CASE WHEN s.lean_lr < 0 THEN 'links' ELSE 'rechts' END
      WHEN b.slug IN ('alternativ_links', 'alternativ_rechts') AND s.establishment >= 0.5
        THEN 'leitmedien_' || CASE WHEN s.lean_lr < 0 THEN 'links' ELSE 'rechts' END
      WHEN b.slug = 'boulevard' AND abs(s.lean_lr) >= 0.8
        THEN CASE WHEN s.establishment >= 0.8 THEN 'leitmedien_' ELSE 'alternativ_' END
             || CASE WHEN s.lean_lr < 0 THEN 'links' ELSE 'rechts' END
    END AS target
  FROM sources s JOIN bubbles b ON b.id = s.bubble_id
  WHERE s.lean_lr IS NOT NULL AND s.establishment IS NOT NULL
) x
WHERE x.id = s.id AND x.target IS NOT NULL
"""


def upgrade() -> None:
    op.add_column("sources", sa.Column("secondary_bubble_id", sa.Integer, sa.ForeignKey("bubbles.id"), nullable=True))
    op.execute(RULE)


def downgrade() -> None:
    op.drop_column("sources", "secondary_bubble_id")
