"""Locations, properties, listings and property images.

Revision ID: 0002
Revises: 0001
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _id() -> sa.Column[Any]:
    return sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False)


def _timestamp(name: str) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _when(name: str) -> sa.Column[Any]:
    return sa.Column(name, sa.DateTime(timezone=True))


def _fk(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column], [f"{target}.id"], name=f"fk_{table}_{column}_{target}", ondelete="RESTRICT"
    )


def _check(table: str, name: str, condition: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(condition, name=op.f(f"ck_{table}_{name}"))


def upgrade() -> None:
    op.create_table(
        "locations",
        _id(),
        sa.Column("state", sa.String(60), nullable=False),
        sa.Column("lga", sa.String(80), nullable=False),
        sa.Column("city", sa.String(80), nullable=False),
        sa.Column("neighbourhood", sa.String(100)),
        sa.Column("key", sa.String(330), nullable=False),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_locations"),
        sa.UniqueConstraint("key", name="uq_locations_key"),
    )

    op.create_table(
        "properties",
        _id(),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("location_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("street_address", sa.String(200)),
        sa.Column("latitude", sa.Double()),
        sa.Column("longitude", sa.Double()),
        sa.Column("bedrooms", sa.SmallInteger()),
        sa.Column("bathrooms", sa.SmallInteger()),
        sa.Column("toilets", sa.SmallInteger()),
        sa.Column("parking_spaces", sa.SmallInteger()),
        sa.Column("furnishing", sa.String(20)),
        sa.Column("condition", sa.String(20)),
        sa.Column(
            "amenities",
            postgresql.ARRAY(sa.String(40)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        _when("deleted_at"),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_properties"),
        _fk("properties", "created_by", "users"),
        _fk("properties", "location_id", "locations"),
        _check(
            "properties",
            "category_valid",
            "category IN ('apartment', 'duplex', 'detached_house', 'terraced_house', 'land', "
            "'warehouse', 'office', 'commercial')",
        ),
        _check(
            "properties",
            "furnishing_valid",
            "furnishing IN ('unfurnished', 'semi_furnished', 'furnished')",
        ),
        _check(
            "properties",
            "condition_valid",
            "condition IN ('new', 'renovated', 'good', 'needs_renovation', 'under_construction')",
        ),
        _check("properties", "coordinates_paired", "(latitude IS NULL) = (longitude IS NULL)"),
        _check(
            "properties",
            "coordinates_range",
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
        ),
        _check(
            "properties",
            "counts_non_negative",
            "bedrooms >= 0 AND bathrooms >= 0 AND toilets >= 0 AND parking_spaces >= 0",
        ),
        _check(
            "properties",
            "land_has_no_rooms",
            "category <> 'land' OR (bedrooms IS NULL AND bathrooms IS NULL "
            "AND toilets IS NULL AND furnishing IS NULL)",
        ),
    )
    op.execute(
        "ALTER TABLE properties ADD COLUMN geo geography(Point, 4326) GENERATED ALWAYS AS "
        "(ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography) STORED"
    )
    op.execute("CREATE INDEX ix_properties_geo ON properties USING gist (geo)")
    op.create_index("ix_properties_created_by", "properties", ["created_by"])
    op.create_index("ix_properties_location_category", "properties", ["location_id", "category"])
    op.create_index("ix_properties_amenities", "properties", ["amenities"], postgresql_using="gin")

    op.create_table(
        "listings",
        _id(),
        sa.Column("property_id", sa.Uuid(), nullable=False),
        sa.Column("provider_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("transaction_type", sa.String(8), nullable=False),
        sa.Column("price", sa.Numeric(14, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("payment_frequency", sa.String(12), nullable=False),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("authority_status", sa.String(16), server_default="unverified", nullable=False),
        _when("paused_at"),
        _when("published_at"),
        _when("expires_at"),
        sa.Column("rejection_reason", sa.String(500)),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_listings"),
        _fk("listings", "property_id", "properties"),
        _fk("listings", "provider_id", "agents"),
        _check(
            "listings",
            "status_valid",
            "status IN ('draft', 'pending_review', 'approved', 'rejected', 'expired', 'rented', "
            "'sold', 'leased', 'suspended')",
        ),
        _check("listings", "transaction_valid", "transaction_type IN ('rent', 'sale', 'lease')"),
        _check(
            "listings",
            "frequency_valid",
            "payment_frequency IN ('one_off', 'monthly', 'quarterly', 'biannual', 'annual')",
        ),
        _check("listings", "price_positive", "price > 0"),
        _check("listings", "currency_format", "currency ~ '^[A-Z]{3}$'"),
        _check(
            "listings",
            "frequency_matches_transaction",
            "(transaction_type <> 'sale' OR payment_frequency = 'one_off') AND "
            "(transaction_type <> 'rent' OR payment_frequency <> 'one_off')",
        ),
    )
    op.create_index("ix_listings_property_id", "listings", ["property_id"])
    op.create_index("ix_listings_provider_id", "listings", ["provider_id"])
    op.create_index(
        "uq_listings_one_open_per_property",
        "listings",
        ["property_id", "transaction_type"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending_review', 'approved', 'suspended')"),
    )

    op.create_table(
        "property_images",
        _id(),
        sa.Column("property_id", sa.Uuid(), nullable=False),
        sa.Column("storage_key", sa.String(200), nullable=False),
        sa.Column("thumbnail_key", sa.String(200), nullable=False),
        sa.Column("mime", sa.String(40), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("ready", sa.Boolean(), server_default=sa.false(), nullable=False),
        _when("deleted_at"),
        _when("purged_at"),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_property_images"),
        _fk("property_images", "property_id", "properties"),
        sa.UniqueConstraint("storage_key", name="uq_property_images_storage_key"),
        sa.UniqueConstraint("thumbnail_key", name="uq_property_images_thumbnail_key"),
    )
    op.create_index("ix_property_images_property_id", "property_images", ["property_id"])


def downgrade() -> None:
    # Object storage contents are not touched by a schema downgrade.
    op.drop_table("property_images")
    op.drop_table("listings")
    op.drop_table("properties")
    op.drop_table("locations")
