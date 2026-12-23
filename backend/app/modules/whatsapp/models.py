from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Identity, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, CreatedAt, UUIDPrimaryKey


class WebhookEvent(UUIDPrimaryKey, CreatedAt, Base):
    """An incoming message, saved before it is acknowledged. The unique key stops repeats."""

    __tablename__ = "webhook_events"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'processed', 'failed')", name="status_valid"),
        Index("uq_webhook_events_key", "provider", "event_key", unique=True),
        Index(
            "ix_webhook_events_pending",
            "sender",
            "seq",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    provider: Mapped[str] = mapped_column(String(16))
    event_key: Mapped[str] = mapped_column(String(255))
    sender: Mapped[str] = mapped_column(String(131))
    # Emptied once processed: it holds names, numbers and message text.
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
