import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models import Base, Timestamps, UUIDPrimaryKey
from app.modules.agents.models import Agent
from app.modules.listings.state import OPEN, Status
from app.modules.properties.models import Property, in_list

TRANSACTION_TYPES = ("rent", "sale", "lease")
FREQUENCIES = ("one_off", "monthly", "quarterly", "biannual", "annual")


class Listing(UUIDPrimaryKey, Timestamps, Base):
    """One offer of a property. A property can have many over time."""

    __tablename__ = "listings"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(in_list("status", tuple(s.value for s in Status)), name="status_valid"),
        CheckConstraint(in_list("transaction_type", TRANSACTION_TYPES), name="transaction_valid"),
        CheckConstraint(in_list("payment_frequency", FREQUENCIES), name="frequency_valid"),
        CheckConstraint(
            "authority_status IN ('unverified', 'pending', 'verified', 'rejected', 'suspended')",
            name="authority_valid",
        ),
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            "(transaction_type <> 'sale' OR payment_frequency = 'one_off') AND "
            "(transaction_type <> 'rent' OR payment_frequency <> 'one_off')",
            name="frequency_matches_transaction",
        ),
        Index("ix_listings_status_updated", "status", "updated_at"),
        Index(
            "uq_listings_one_open_per_property",
            "property_id",
            "transaction_type",
            unique=True,
            postgresql_where=text(in_list("status", tuple(s.value for s in OPEN))),
        ),
    )

    property_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="RESTRICT"), index=True
    )
    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agents.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    transaction_type: Mapped[str] = mapped_column(String(8))
    price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3))
    payment_frequency: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(20), server_default=Status.DRAFT)
    # Whether the provider's authority to list was checked (Section 4).
    authority_status: Mapped[str] = mapped_column(String(16), server_default="unverified")
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(String(500))
    # Increases on every content change, so an approval can name what it reviewed.
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))

    property: Mapped[Property] = relationship(lazy="joined", innerjoin=True)
    provider: Mapped[Agent] = relationship(lazy="joined", innerjoin=True)
