from enum import StrEnum

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import Base, Timestamps, UUIDPrimaryKey


class Role(StrEnum):
    SEEKER = "seeker"
    OWNER = "owner"
    AGENT = "agent"
    ADMIN = "admin"


class UserStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


PROVIDER_ROLES = (Role.OWNER, Role.AGENT)


class User(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "users"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(
            "whatsapp_user_id IS NOT NULL OR phone_e164 IS NOT NULL OR email IS NOT NULL",
            name="has_identifier",
        ),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("password_hash IS NULL OR email IS NOT NULL", name="password_needs_email"),
        CheckConstraint(r"phone_e164 ~ '^\+[1-9][0-9]{6,14}$'", name="phone_e164_format"),
        CheckConstraint("role IN ('seeker', 'owner', 'agent', 'admin')", name="role_valid"),
        CheckConstraint("status IN ('active', 'suspended')", name="status_valid"),
    )

    whatsapp_user_id: Mapped[str | None] = mapped_column(String(131), unique=True)
    phone_e164: Mapped[str | None] = mapped_column(String(16), unique=True)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), server_default=UserStatus.ACTIVE)
