"""umbrella topics (Dachthemen): story category for single items, regroup from scratch

Revision ID: 0013
Revises: 0012
"""
from alembic import op
import sqlalchemy as sa

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("stories", sa.Column("category", sa.String(32), nullable=True))
    op.create_index("ix_stories_category", "stories", ["category"])
    # Neuordnung: bisherige (zu feine) Themen archivieren, alle Storys erneut einordnen lassen
    op.execute("UPDATE stories SET group_id = NULL WHERE group_id IS NOT NULL")
    op.execute("UPDATE story_groups SET status = 'archived'")


def downgrade() -> None:
    op.drop_index("ix_stories_category", "stories")
    op.drop_column("stories", "category")
