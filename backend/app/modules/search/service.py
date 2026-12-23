import math
import uuid
from typing import Any

from sqlalchemy import ColumnElement, cast, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from app.core.models import Geography
from app.modules.agents.models import Agent, VerificationStatus
from app.modules.listings.models import Listing
from app.modules.listings.service import public_conditions
from app.modules.locations.models import Location
from app.modules.media.models import PropertyImage
from app.modules.media.storage import ObjectStorage
from app.modules.properties.models import Property
from app.modules.search.schemas import (
    DEFAULT_CURRENCY,
    DEFAULT_RADIUS_KM,
    SearchCriteria,
    SearchPage,
    SearchResult,
)
from app.modules.users.models import User

# Built by the database from the rounded coordinates, so a search cannot locate a property more
# precisely than the public view already shows it.
_PUBLIC_GEO: ColumnElement[Any] = literal_column("properties.geo_public", Geography())


def _point(latitude: float, longitude: float) -> ColumnElement[Any]:
    return cast(func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326), Geography())


def _conditions(criteria: SearchCriteria) -> list[ColumnElement[bool]]:
    where = list(public_conditions())
    if criteria.transaction_type:
        where.append(Listing.transaction_type == criteria.transaction_type)
    if criteria.category:
        where.append(Property.category.in_(criteria.category))
    for column, value in (
        (Location.state, criteria.state),
        (Location.lga, criteria.lga),
        (Location.city, criteria.city),
        (Location.neighbourhood, criteria.neighbourhood),
    ):
        if value:
            where.append(func.lower(column) == " ".join(value.split()).lower())
    if criteria.uses_price or criteria.currency:
        where.append(Listing.currency == (criteria.currency or DEFAULT_CURRENCY))
    if criteria.min_price is not None:
        where.append(Listing.annual_price >= criteria.min_price)
    if criteria.max_price is not None:
        where.append(Listing.annual_price <= criteria.max_price)
    if criteria.min_bedrooms:
        where.append(Property.bedrooms >= criteria.min_bedrooms)
    if criteria.min_bathrooms:
        where.append(Property.bathrooms >= criteria.min_bathrooms)
    if criteria.min_parking:
        where.append(Property.parking_spaces >= criteria.min_parking)
    if criteria.furnishing:
        where.append(Property.furnishing == criteria.furnishing)
    if criteria.condition:
        where.append(Property.condition == criteria.condition)
    if criteria.amenity:
        where.append(Property.amenities.contains(criteria.amenity))
    if criteria.authority_verified:
        where.append(Listing.authority_status == VerificationStatus.VERIFIED)
    if criteria.latitude is not None and criteria.longitude is not None:
        metres = (criteria.radius_km or DEFAULT_RADIUS_KM) * 1000
        point = _point(criteria.latitude, criteria.longitude)
        where.append(func.ST_DWithin(_PUBLIC_GEO, point, metres))
    return where


async def _covers(session: AsyncSession, property_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """The first picture of each property, in one query."""
    rows = await session.execute(
        select(PropertyImage.property_id, PropertyImage.thumbnail_key)
        .where(
            PropertyImage.property_id.in_(property_ids),
            PropertyImage.ready.is_(True),
            PropertyImage.deleted_at.is_(None),
        )
        .distinct(PropertyImage.property_id)
        .order_by(PropertyImage.property_id, PropertyImage.position, PropertyImage.id)
    )
    return {property_id: key for property_id, key in rows}


async def search(
    session: AsyncSession, storage: ObjectStorage | None, criteria: SearchCriteria
) -> SearchPage:
    where = _conditions(criteria)
    distance = None
    if criteria.latitude is not None and criteria.longitude is not None:
        point = _point(criteria.latitude, criteria.longitude)
        distance = func.ST_Distance(_PUBLIC_GEO, point)

    def joined(statement: Any) -> Any:
        return (
            statement.join(Listing.property)
            .join(Property.location)
            .join(Listing.provider)
            .join(User, User.id == Agent.user_id)
            .where(*where)
        )

    total: int = await session.scalar(joined(select(func.count()).select_from(Listing))) or 0

    orderings: dict[str, Any] = {
        "newest": Listing.published_at.desc(),
        "price_asc": Listing.annual_price.asc(),
        "price_desc": Listing.annual_price.desc(),
    }
    if distance is not None:
        orderings["distance"] = distance.asc()
    columns: list[Any] = [Listing]
    if distance is not None:
        columns.append(distance.label("metres"))
    statement = (
        joined(select(*columns))
        .options(
            contains_eager(Listing.property).contains_eager(Property.location),
            contains_eager(Listing.provider),
        )
        .order_by(orderings[criteria.sort], Listing.id.desc())  # the id makes pages stable
        .limit(criteria.page_size)
        .offset((criteria.page - 1) * criteria.page_size)
    )
    rows = (await session.execute(statement)).all()
    covers = await _covers(session, [row[0].property_id for row in rows])

    items = []
    for row in rows:
        listing: Listing = row[0]
        prop = listing.property
        key = covers.get(prop.id)
        items.append(
            SearchResult(
                id=listing.id,
                title=listing.title,
                transaction_type=listing.transaction_type,
                price=listing.price,
                currency=listing.currency,
                payment_frequency=listing.payment_frequency,
                annual_price=listing.annual_price,
                category=prop.category,
                location=prop.location,
                bedrooms=prop.bedrooms,
                bathrooms=prop.bathrooms,
                cover_url=storage.url(key) if storage and key else None,
                published_at=listing.published_at,
                listing_authority_verified=(
                    listing.authority_status == VerificationStatus.VERIFIED
                ),
                distance_km=round(row.metres / 1000, 1) if distance is not None else None,
            )
        )
    return SearchPage(
        items=items,
        total=total,
        page=criteria.page,
        page_size=criteria.page_size,
        pages=math.ceil(total / criteria.page_size),
    )
