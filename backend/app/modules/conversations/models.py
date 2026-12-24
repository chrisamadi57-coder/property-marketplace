import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, CreatedAt, Timestamps, UUIDPrimaryKey

OUTBOUND_STATUSES = ("queued", "sending", "sent", "delivered", "read", "failed", "unknown")
MESSAGE_STATUSES = ("received", *OUTBOUND_STATUSES)


class Conversation(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "conversations"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    state: Mapped[str] = mapped_column(String(32), server_default="menu")
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # Replies are free-form only within 24 hours of this.
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConversationMessage(UUIDPrimaryKey, CreatedAt, Base):
    """What was said. Outbound rows are also the send queue."""

    __tablename__ = "conversation_messages"
    __table_args__ = (
        CheckConstraint("direction IN ('inbound', 'outbound')", name="direction_valid"),
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in MESSAGE_STATUSES) + ")",
            name="status_valid",
        ),
        Index("ix_conversation_messages_conversation_seq", "conversation_id", "seq"),
        Index(
            "ix_conversation_messages_unsent",
            "seq",
            postgresql_where=text("status IN ('queued', 'sending')"),
        ),
    )

    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    direction: Mapped[str] = mapped_column(String(8))
    wa_message_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    type: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16))
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    error_code: Mapped[str | None] = mapped_column(String(32))
    # Set on alerts only: how many matches it announces. These need consent when sent.
    alert_count: Mapped[int | None]
