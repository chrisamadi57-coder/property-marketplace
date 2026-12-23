"""Which saved searches does a newly public listing satisfy?

The conditions below mirror `search._conditions` the other way round: one listing against many
searches. A test holds the two to the same answers.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, any_, cast, exists, func, literal, not_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.models import Geography
from app.modules.agents.models import Agent, VerificationStatus
from app.modules.listings.models import Listing
from app.modules.listings.service import public_conditions
from app.modules.locations.models import Location
from app.modules.matching.models import ListingMatch, OutboxEvent
from app.modules.matching.outbox import LISTING_PUBLISHED
from app.modules.properties.models import Property
from app.modules.saved_searches.models import SavedSearch as Saved
from app.modules.search import service as search
from app.modules.users.models import User, UserStatus

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5


def _optional(wanted: Any, condition: ColumnElement[bool]) -> ColumnElement[bool]:
    return or_(wanted.is_(None), condition)


def _satisfies() -> list[ColumnElement[bool]]:
    centre = cast(
        func.ST_SetSRID(func.ST_MakePoint(Saved.longitude, Saved.latitude), 4326), Geography()
    )
    where: list[ColumnElement[bool]] = [
        Saved.transaction_type == Listing.transaction_type,
        or_(func.cardinality(Saved.categories) == 0, Property.category == any_(Saved.categories)),
        _optional(Saved.currency, Listing.currency == Saved.currency),
        _optional(Saved.min_price, Listing.annual_price >= Saved.min_price),
        _optional(Saved.max_price, Listing.annual_price <= Saved.max_price),
        _optional(Saved.min_bedrooms, Property.bedrooms >= Saved.min_bedrooms),
        _optional(Saved.min_bathrooms, Property.bathrooms >= Saved.min_bathrooms),
        _optional(Saved.min_parking, Property.parking_spaces >= Saved.min_parking),
        _optional(Saved.furnishing, Property.furnishing == Saved.furnishing),
        _optional(Saved.condition, Property.condition == Saved.condition),
        Property.amenities.op("@>")(Saved.amenities),
        or_(
            not_(Saved.authority_verified), Listing.authority_status == VerificationStatus.VERIFIED
        ),
        _optional(
            Saved.latitude,
            func.ST_DWithin(search.PUBLIC_GEO, centre, Saved.radius_km * 1000),
        ),
    ]
    for saved, actual in (
        (Saved.state, Location.state),
        (Saved.lga, Location.lga),
        (Saved.city, Location.city),
        (Saved.neighbourhood, Location.neighbourhood),
    ):
        where.append(_optional(saved, func.lower(actual) == saved))
    return where


async def match_listing(session: AsyncSession, listing_id: uuid.UUID) -> int:
    """Record new matches. Safe to repeat. Does not commit."""
    searcher = aliased(User)
    found = search.joined(
        select(Saved.id, literal(listing_id)).select_from(Listing),
        [
            *public_conditions(),
            Listing.id == listing_id,
            Saved.status == "active",
            Saved.user_id != Agent.user_id,  # not your own listing
            exists().where(searcher.id == Saved.user_id, searcher.status == UserStatus.ACTIVE),
            *_satisfies(),
        ],
    )
    result = await session.execute(
        insert(ListingMatch)
        .from_select(["saved_search_id", "listing_id"], found, include_defaults=False)
        .on_conflict_do_nothing(index_elements=["saved_search_id", "listing_id"])
        .returning(ListingMatch.id)
    )
    return len(result.all())


async def process_next_event(sessions: async_sessionmaker[AsyncSession]) -> bool:
    """Handle one outbox event. The matches and "processed" commit together."""
    async with sessions() as session:
        event = await session.scalar(
            select(OutboxEvent)
            .where(
                OutboxEvent.status == "pending", OutboxEvent.next_attempt_at <= datetime.now(UTC)
            )
            .order_by(OutboxEvent.seq)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if event is None:
            return False
        event_id, attempts = event.id, event.attempts + 1
        try:
            if event.type == LISTING_PUBLISHED:
                await match_listing(session, event.entity_id)
            event.status, event.attempts = "processed", attempts
            event.processed_at = datetime.now(UTC)
            await session.commit()
            return True
        except Exception as exc:
            log.error("outbox event %s failed: %s", event_id, type(exc).__name__)
            await session.rollback()
    async with sessions() as session:
        await session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == event_id, OutboxEvent.status == "pending")
            .values(
                attempts=attempts,
                status="failed" if attempts >= MAX_ATTEMPTS else "pending",
                next_attempt_at=datetime.now(UTC) + timedelta(seconds=10 * 4**attempts),
            )
        )
        await session.commit()
    return True
