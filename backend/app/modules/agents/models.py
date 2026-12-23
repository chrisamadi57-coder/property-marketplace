import uuid
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, Timestamps, UUIDPrimaryKey


class VerificationStatus(StrEnum):
    UNVERIFIED = "unverified"
    PENDING = "pending"
    VERIFIED = "verified"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


_STATUSES = ", ".join(f"'{s.value}'" for s in VerificationStatus)


class Agent(UUIDPrimaryKey, Timestamps, Base):
    """Provider profile for owners and agents. `users.role` says which one it is."""

    __tablename__ = "agents"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(f"identity_status IN ({_STATUSES})", name="identity_status_valid"),
        CheckConstraint(f"business_status IN ({_STATUSES})", name="business_status_valid"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), unique=True
    )
    business_name: Mapped[str | None] = mapped_column(String(150))
    identity_status: Mapped[str] = mapped_column(
        String(16), server_default=VerificationStatus.UNVERIFIED, index=True
    )
    business_status: Mapped[str] = mapped_column(
        String(16), server_default=VerificationStatus.UNVERIFIED
    )
