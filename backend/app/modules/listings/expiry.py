"""Marks lapsed listings as expired. They are already hidden from the public before this runs."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.modules.listings import service
from app.modules.listings.models import Listing
from app.modules.listings.state import Status

BATCH = 200


async def expire_due(sessions: async_sessionmaker[AsyncSession], settings: Settings) -> int:
    async with sessions() as session:
        due = (
            await session.scalars(
                select(Listing.id)
                .where(Listing.status == Status.APPROVED, Listing.expires_at <= datetime.now(UTC))
                .limit(BATCH)
            )
        ).all()
    expired = 0
    for listing_id in due:
        async with sessions() as session:
            # Locks in the usual order and re-checks, then applies the expiry.
            listing = await service.lock(session, listing_id)
            expired += listing.status == Status.EXPIRED
            await session.commit()
    return expired
