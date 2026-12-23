"""Saved searches, matches, the outbox and notification consent.

Revision ID: 0006
Revises: 0005
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _id() -> sa.Column[Any]:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False)


def _timestamp(name: str) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _fk(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column], [f"{target}.id"], name=f"fk_{table}_{column}_{target}", ondelete="CASCADE"
    )


def upgrade() -> None:
    op.create_table(
        "saved_searches",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_type", sa.String(8), nullable=False),
        sa.Column(
            "categories",
            postgresql.ARRAY(sa.String(20)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("state", sa.String(100)),
        sa.Column("lga", sa.String(100)),
        sa.Column("city", sa.String(100)),
        sa.Column("neighbourhood", sa.String(100)),
        sa.Column("min_price", sa.Numeric(16, 2)),
        sa.Column("max_price", sa.Numeric(16, 2)),
        sa.Column("currency", sa.String(3)),
        sa.Column("min_bedrooms", sa.Integer()),
        sa.Column("min_bathrooms", sa.Integer()),
        sa.Column("min_parking", sa.Integer()),
        sa.Column("furnishing", sa.String(16)),
        sa.Column("condition", sa.String(20)),
        sa.Column(
            "amenities",
            postgresql.ARRAY(sa.String(40)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("authority_verified", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("latitude", sa.Float()),
        sa.Column("longitude", sa.Float()),
        sa.Column("radius_km", sa.Float()),
        sa.Column("frequency", sa.String(8), nullable=False),
        sa.Column("status", sa.String(8), server_default="active", nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_saved_searches"),
        _fk("saved_searches", "user_id", "users"),
        sa.CheckConstraint(
            "transaction_type IN ('rent', 'sale', 'lease')",
            name=op.f("ck_saved_searches_transaction_valid"),
        ),
        sa.CheckConstraint(
            "frequency IN ('instant', 'daily', 'weekly')",
            name=op.f("ck_saved_searches_frequency_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'paused')", name=op.f("ck_saved_searches_status_valid")
        ),
        sa.CheckConstraint("min_price <= max_price", name=op.f("ck_saved_searches_price_range")),
        sa.CheckConstraint(
            "(min_price IS NULL AND max_price IS NULL) OR currency IS NOT NULL",
            name=op.f("ck_saved_searches_price_needs_currency"),
        ),
        sa.CheckConstraint(
            "num_nulls(latitude, longitude, radius_km) IN (0, 3)",
            name=op.f("ck_saved_searches_circle_complete"),
        ),
    )
    op.create_index(
        "uq_saved_searches_user_criteria",
        "saved_searches",
        ["user_id", "fingerprint"],
        unique=True,
    )
    op.create_index(
        "ix_saved_searches_active",
        "saved_searches",
        ["transaction_type"],
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "listing_matches",
        _id(),
        sa.Column("saved_search_id", sa.Uuid(), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        _timestamp("matched_at"),
        sa.Column("seen_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id", name="pk_listing_matches"),
        _fk("listing_matches", "saved_search_id", "saved_searches"),
        _fk("listing_matches", "listing_id", "listings"),
    )
    op.create_index(
        "uq_listing_matches_search_listing",
        "listing_matches",
        ["saved_search_id", "listing_id"],
        unique=True,
    )
    op.create_index("ix_listing_matches_listing_id", "listing_matches", ["listing_id"])

    op.create_table(
        "outbox_events",
        _id(),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        _timestamp("next_attempt_at"),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_outbox_events"),
        sa.CheckConstraint(
            "status IN ('pending', 'processed', 'failed')",
            name=op.f("ck_outbox_events_status_valid"),
        ),
    )
    op.create_index(
        "ix_outbox_events_pending",
        "outbox_events",
        ["seq"],
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "notification_consents",
        _id(),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        _timestamp("granted_at"),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id", name="pk_notification_consents"),
        _fk("notification_consents", "user_id", "users"),
    )
    op.create_index("ix_notification_consents_user_id", "notification_consents", ["user_id"])
    op.create_index(
        "uq_notification_consents_current",
        "notification_consents",
        ["user_id", "channel"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("notification_consents")
    op.drop_table("outbox_events")
    op.drop_table("listing_matches")
    op.drop_table("saved_searches")
