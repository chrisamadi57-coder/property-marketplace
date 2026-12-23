"""Public search: rounded coordinates, comparable prices and indexes.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_ROUNDED = "round({}::numeric, 3)::double precision"
_LIVE = sa.text("status = 'approved' AND paused_at IS NULL")


def upgrade() -> None:
    for axis in ("latitude", "longitude"):
        op.add_column(
            "properties",
            sa.Column(
                f"public_{axis}", sa.Double(), sa.Computed(_ROUNDED.format(axis), persisted=True)
            ),
        )
    op.execute(
        "ALTER TABLE properties ADD COLUMN geo_public geography(Point, 4326) GENERATED ALWAYS AS "
        "(ST_SetSRID(ST_MakePoint("
        + _ROUNDED.format("longitude")
        + ", "
        + _ROUNDED.format("latitude")
        + "), 4326)::geography) STORED"
    )
    op.execute("CREATE INDEX ix_properties_geo_public ON properties USING gist (geo_public)")
    op.add_column(
        "listings",
        sa.Column(
            "annual_price",
            sa.Numeric(16, 2),
            sa.Computed(
                "price * CASE payment_frequency WHEN 'monthly' THEN 12 "
                "WHEN 'quarterly' THEN 4 WHEN 'biannual' THEN 2 ELSE 1 END",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_listings_search_price",
        "listings",
        ["transaction_type", "currency", "annual_price"],
        postgresql_where=_LIVE,
    )
    op.create_index(
        "ix_listings_search_newest", "listings", ["published_at", "id"], postgresql_where=_LIVE
    )


def downgrade() -> None:
    op.drop_index("ix_listings_search_newest", "listings")
    op.drop_index("ix_listings_search_price", "listings")
    op.drop_column("listings", "annual_price")
    op.drop_index("ix_properties_geo_public", "properties")
    for column in ("geo_public", "public_longitude", "public_latitude"):
        op.drop_column("properties", column)
