"""Namensregister für Einblicke: Typ aus der Namenserkennung (spaCy) und KI-Normalform/-Art je erkanntem Namen;
Schalter für die KI-Aufbereitung der Einblicke (Namen vereinheitlichen, Beziehungen benennen).

Revision ID: 0038
Revises: 0037
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "entity_names",
        sa.Column("name", sa.Text, primary_key=True),  # Schreibweise wie in articles.entities
        sa.Column("ner_counts", JSONB, nullable=False, server_default="{}"),  # {"PER": 12, "ORG": 1}
        sa.Column("ner_label", sa.String(8)),  # häufigstes Label
        sa.Column("canonical", sa.Text),  # KI: Normalform (z. B. „Benjamin Netanjahu“)
        sa.Column("kind", sa.String(12)),  # KI: person | party | organization | place | event | role | other | noise
        sa.Column("ai_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_entity_names_lower", "entity_names", [sa.text("lower(name)")])
    op.add_column("llm_settings", sa.Column("insights_ai", sa.Boolean, nullable=False, server_default="true"))
    op.add_column("llm_settings", sa.Column("insights_ai_last_run_at", sa.DateTime(timezone=True)))
    op.add_column("llm_settings", sa.Column("insights_ai_last_status", sa.Text))


def downgrade() -> None:
    op.drop_column("llm_settings", "insights_ai_last_status")
    op.drop_column("llm_settings", "insights_ai_last_run_at")
    op.drop_column("llm_settings", "insights_ai")
    op.drop_index("ix_entity_names_lower", "entity_names")
    op.drop_table("entity_names")
