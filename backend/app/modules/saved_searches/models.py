import uuid
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String, false, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, Timestamps, UUIDPrimaryKey


class SavedSearch(UUIDPrimaryKey, Timestamps, Base):
    """Search criteria as columns, so a new listing can be matched against all of them at once."""

    __tablename__ = "saved_searches"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint("transaction_type IN ('rent', 'sale', 'lease')", name="transaction_valid"),
        CheckConstraint("frequency IN ('instant', 'daily', 'weekly')", name="frequency_valid"),
        CheckConstraint("status IN ('active', 'paused')", name="status_valid"),
        CheckConstraint("min_price <= max_price", name="price_range"),
        CheckConstraint(
            "(min_price IS NULL AND max_price IS NULL) OR currency IS NOT NULL",
            name="price_needs_currency",
        ),
        CheckConstraint(
            "num_nulls(latitude, longitude, radius_km) IN (0, 3)", name="circle_complete"
        ),
        Index("uq_saved_searches_user_criteria", "user_id", "fingerprint", unique=True),
        Index(
            "ix_saved_searches_active",
            "transaction_type",
            postgresql_where=text("status = 'active'"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    transaction_type: Mapped[str] = mapped_column(String(8))
    categories: Mapped[list[str]] = mapped_column(ARRAY(String(20)), server_default=text("'{}'"))
    # Lower case, as compared.
    state: Mapped[str | None] = mapped_column(String(100))
    lga: Mapped[str | None] = mapped_column(String(100))
    city: Mapped[str | None] = mapped_column(String(100))
    neighbourhood: Mapped[str | None] = mapped_column(String(100))
    min_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    max_price: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    min_bedrooms: Mapped[int | None]
    min_bathrooms: Mapped[int | None]
    min_parking: Mapped[int | None]
    furnishing: Mapped[str | None] = mapped_column(String(16))
    condition: Mapped[str | None] = mapped_column(String(20))
    amenities: Mapped[list[str]] = mapped_column(ARRAY(String(40)), server_default=text("'{}'"))
    authority_verified: Mapped[bool] = mapped_column(server_default=false())
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    radius_km: Mapped[float | None]
    frequency: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(8), server_default="active")
    # Of the criteria, so saving the same search twice gives one.
    fingerprint: Mapped[str] = mapped_column(String(64))
