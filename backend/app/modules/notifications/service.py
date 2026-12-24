"""Permission to message someone first. Part of the caller's transaction."""

from typing import Any

from sqlalchemy import ColumnElement, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.models import NotificationConsent
from app.modules.users.models import User

WHATSAPP = "whatsapp"


def current(user_id: Any) -> list[ColumnElement[bool]]:
    """Conditions for an unrevoked WhatsApp consent of ``user_id`` (a value or a column)."""
    return [
        NotificationConsent.user_id == user_id,
        NotificationConsent.channel == WHATSAPP,
        NotificationConsent.revoked_at.is_(None),
    ]


async def has_consent(session: AsyncSession, user: User) -> bool:
    found = await session.scalar(select(NotificationConsent.id).where(*current(user.id)))
    return found is not None


async def grant(session: AsyncSession, user: User, *, source: str) -> None:
    await session.execute(
        insert(NotificationConsent)
        .values(user_id=user.id, channel=WHATSAPP, source=source)
        .on_conflict_do_nothing(
            index_elements=["user_id", "channel"], index_where=text("revoked_at IS NULL")
        )
    )


async def revoke(session: AsyncSession, user: User) -> None:
    await session.execute(
        update(NotificationConsent)
        .where(NotificationConsent.user_id == user.id, NotificationConsent.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )
