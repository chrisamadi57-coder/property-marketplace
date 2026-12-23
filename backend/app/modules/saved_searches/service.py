"""Saved searches and their matches. Nothing here commits: callers own the transaction."""

import hashlib
import json
import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules.authentication.permissions import require_owner
from app.modules.listings.models import Listing
from app.modules.listings.service import public_conditions
from app.modules.matching.models import ListingMatch
from app.modules.media.storage import ObjectStorage
from app.modules.saved_searches.models import SavedSearch
from app.modules.saved_searches.schemas import Frequency, MatchOut
from app.modules.search import service as search
from app.modules.search.schemas import DEFAULT_CURRENCY, DEFAULT_RADIUS_KM, SearchCriteria
from app.modules.users import repository as users
from app.modules.users.models import User

_PLACES = ("state", "lga", "city", "neighbourhood")


def _values(criteria: SearchCriteria) -> dict[str, Any]:
    """Normalised the same way the search compares them."""
    assert criteria.transaction_type  # noqa: S101 - validated by callers
    priced = criteria.min_price is not None or criteria.max_price is not None
    values: dict[str, Any] = {
        "transaction_type": criteria.transaction_type,
        "categories": sorted(set(criteria.category)),
        "min_price": criteria.min_price,
        "max_price": criteria.max_price,
        "currency": criteria.currency or (DEFAULT_CURRENCY if priced else None),
        "min_bedrooms": criteria.min_bedrooms or None,
        "min_bathrooms": criteria.min_bathrooms or None,
        "min_parking": criteria.min_parking or None,
        "furnishing": criteria.furnishing,
        "condition": criteria.condition,
        "amenities": sorted(set(criteria.amenity)),
        "authority_verified": criteria.authority_verified,
        "latitude": None,
        "longitude": None,
        "radius_km": None,
    }
    for level in _PLACES:
        name = getattr(criteria, level)
        values[level] = " ".join(name.split()).lower() if name else None
    if criteria.latitude is not None and criteria.longitude is not None:
        # About 100 m is enough to search around, and less is stored.
        values["latitude"] = round(criteria.latitude, 3)
        values["longitude"] = round(criteria.longitude, 3)
        values["radius_km"] = criteria.radius_km or DEFAULT_RADIUS_KM
    return values


def _fingerprint(values: dict[str, Any]) -> str:
    plain = {
        key: f"{value:.2f}" if isinstance(value, Decimal) else value
        for key, value in values.items()
    }
    return hashlib.sha256(json.dumps(plain, sort_keys=True).encode()).hexdigest()


def criteria_of(saved: SavedSearch) -> dict[str, Any]:
    """The criteria that are set, named as the search parameters are."""
    names = (
        "transaction_type",
        *_PLACES,
        "min_price",
        "max_price",
        "currency",
        "min_bedrooms",
        "min_bathrooms",
        "min_parking",
        "furnishing",
        "condition",
        "latitude",
        "longitude",
        "radius_km",
    )
    found = {name: getattr(saved, name) for name in names if getattr(saved, name) is not None}
    if saved.categories:
        found["category"] = saved.categories
    if saved.amenities:
        found["amenity"] = saved.amenities
    if saved.authority_verified:
        found["authority_verified"] = True
    return found


def title(saved: SavedSearch) -> str:
    kind = {"rent": "Rent", "sale": "Buy", "lease": "Lease"}[saved.transaction_type]
    place = saved.neighbourhood or saved.city or saved.lga or saved.state
    if place:
        where = place.title()
    else:
        where = "near a location" if saved.latitude is not None else "anywhere"
    return f"{kind} · {where}"


def details(saved: SavedSearch) -> str:
    parts = []
    symbol = "₦" if saved.currency in (None, DEFAULT_CURRENCY) else f"{saved.currency} "
    if saved.min_price is not None:
        parts.append(f"from {symbol}{saved.min_price:,.0f}")
    if saved.max_price is not None:
        parts.append(f"up to {symbol}{saved.max_price:,.0f}")
    if saved.min_bedrooms:
        parts.append(f"{saved.min_bedrooms}+ bed")
    if saved.categories:
        parts.append(", ".join(c.replace("_", " ") for c in saved.categories))
    return " · ".join(parts) or "any price"


def summary(saved: SavedSearch) -> str:
    return f"{title(saved)} · {details(saved)}"


async def save(
    session: AsyncSession, user: User, criteria: SearchCriteria, frequency: Frequency, limit: int
) -> SavedSearch:
    """Create, or revive the identical search. The limit holds under concurrent requests."""
    values = _values(criteria)
    fingerprint = _fingerprint(values)
    await users.get(session, user.id, lock=True)
    saved = await session.scalar(
        select(SavedSearch).where(
            SavedSearch.user_id == user.id, SavedSearch.fingerprint == fingerprint
        )
    )
    if saved is None:
        count = await session.scalar(
            select(func.count()).select_from(SavedSearch).where(SavedSearch.user_id == user.id)
        )
        if (count or 0) >= limit:
            raise Conflict(f"You can keep at most {limit} saved searches")
        saved = SavedSearch(user_id=user.id, fingerprint=fingerprint, **values)
        session.add(saved)
    saved.frequency, saved.status = frequency, "active"
    await session.flush()
    return saved


async def list_own(session: AsyncSession, user: User) -> Sequence[SavedSearch]:
    statement = (
        select(SavedSearch)
        .where(SavedSearch.user_id == user.id)
        .order_by(SavedSearch.created_at.desc(), SavedSearch.id.desc())
    )
    return (await session.scalars(statement)).all()


async def get_own(session: AsyncSession, user: User, saved_id: uuid.UUID) -> SavedSearch:
    saved = await session.get(SavedSearch, saved_id)
    if saved is None:
        raise NotFound
    require_owner(user, saved.user_id)
    return saved


async def pause_all(session: AsyncSession, user: User) -> None:
    await session.execute(
        update(SavedSearch).where(SavedSearch.user_id == user.id).values(status="paused")
    )


async def new_counts(session: AsyncSession, saved_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Unseen matches that are still public."""
    statement = search.joined(
        select(ListingMatch.saved_search_id, func.count())
        .select_from(ListingMatch)
        .join(Listing, Listing.id == ListingMatch.listing_id),
        [
            *public_conditions(),
            ListingMatch.saved_search_id.in_(saved_ids),
            ListingMatch.seen_at.is_(None),
        ],
    ).group_by(ListingMatch.saved_search_id)
    return {saved_id: count for saved_id, count in await session.execute(statement)}


async def matches(
    session: AsyncSession,
    storage: ObjectStorage | None,
    saved: SavedSearch,
    *,
    limit: int,
    offset: int,
    unseen_only: bool = False,
) -> list[MatchOut]:
    """Newest first. A listing that is no longer public is left out."""
    where = [*public_conditions(), ListingMatch.saved_search_id == saved.id]
    if unseen_only:
        where.append(ListingMatch.seen_at.is_(None))
    statement = (
        search.joined(
            select(Listing, ListingMatch).join(ListingMatch, ListingMatch.listing_id == Listing.id),
            where,
        )
        .options(*search.EAGER)
        .order_by(ListingMatch.matched_at.desc(), ListingMatch.id.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(statement)).all()
    covers = await search.covers(session, [listing.property_id for listing, _ in rows])
    return [
        MatchOut(
            matched_at=match.matched_at,
            new=match.seen_at is None,
            listing=search.to_result(listing, covers.get(listing.property_id), storage, None),
        )
        for listing, match in rows
    ]


async def mark_seen(
    session: AsyncSession, saved: SavedSearch, listing_ids: list[uuid.UUID] | None = None
) -> None:
    where = [ListingMatch.saved_search_id == saved.id, ListingMatch.seen_at.is_(None)]
    if listing_ids is not None:
        where.append(ListingMatch.listing_id.in_(listing_ids))
    await session.execute(update(ListingMatch).where(*where).values(seen_at=func.now()))
