"""Alert bookkeeping.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listing_matches", sa.Column("alerted_at", sa.DateTime(timezone=True)))
    # Matches made before alerts existed are not announced now.
    op.execute("UPDATE listing_matches SET alerted_at = now()")
    op.create_index(
        "ix_listing_matches_unalerted",
        "listing_matches",
        ["matched_at"],
        postgresql_where=sa.text("alerted_at IS NULL AND seen_at IS NULL"),
    )
    op.add_column("conversation_messages", sa.Column("alert_count", sa.Integer()))


def downgrade() -> None:
    op.drop_column("conversation_messages", "alert_count")
    op.drop_index("ix_listing_matches_unalerted", table_name="listing_matches")
    op.drop_column("listing_matches", "alerted_at")
