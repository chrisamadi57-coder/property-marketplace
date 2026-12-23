import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, CreatedAt, UUIDPrimaryKey

REPORT_REASONS = (
    "fraud",
    "already_taken",
    "wrong_information",
    "offensive",
    "duplicate",
    "other",
)


class Report(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "reports"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(
            "reason IN ('fraud', 'already_taken', 'wrong_information', 'offensive', "
            "'duplicate', 'other')",
            name="reason_valid",
        ),
        CheckConstraint("status IN ('open', 'resolved', 'dismissed')", name="status_valid"),
        Index(
            "uq_reports_one_open_per_reporter",
            "listing_id",
            "reporter_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index("ix_reports_status_created", "status", "created_at"),
    )

    listing_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"))
    reporter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reason: Mapped[str] = mapped_column(String(20))
    details: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(10), server_default="open")
    resolution_note: Mapped[str | None] = mapped_column(String(500))
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
