"""Call inside the transaction that makes the change, so neither happens without the other."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.matching.models import OutboxEvent

LISTING_PUBLISHED = "listing.published"


def listing_published(session: AsyncSession, listing_id: uuid.UUID) -> None:
    session.add(OutboxEvent(type=LISTING_PUBLISHED, entity_id=listing_id))
