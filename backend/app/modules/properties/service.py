import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.core.validation import validate_merged
from app.modules.authentication.permissions import require_owner
from app.modules.locations import service as locations
from app.modules.locations.schemas import LocationData
from app.modules.media import service as media
from app.modules.media.models import PropertyImage
from app.modules.media.processing import ProcessedImage
from app.modules.media.schemas import ImageOut
from app.modules.media.storage import ObjectStorage
from app.modules.properties.models import Property
from app.modules.properties.schemas import PropertyData, PropertyOut, PropertyPatch
from app.modules.users.models import User

_FIELDS = tuple(name for name in PropertyData.model_fields if name != "location")


async def get_owned(
    session: AsyncSession,
    user: User,
    property_id: uuid.UUID,
    *,
    lock: bool = False,
    admin_read: bool = False,
) -> Property:
    prop = await session.get(
        Property,
        property_id,
        with_for_update={"of": Property} if lock else None,
        populate_existing=lock,
    )
    if prop is None:
        raise NotFound
    require_owner(user, prop.created_by, admin_allowed=admin_read)
    if prop.deleted_at is not None:
        raise NotFound
    return prop


def _current(prop: Property) -> dict[str, object]:
    data: dict[str, object] = {name: getattr(prop, name) for name in _FIELDS}
    data["location"] = LocationData.model_validate(prop.location).model_dump()
    return data


async def to_out(
    session: AsyncSession, storage: ObjectStorage | None, prop: Property
) -> PropertyOut:
    images = await media.visible_images(session, prop.id)
    return PropertyOut.model_validate(
        _current(prop)
        | {
            "id": prop.id,
            "images": [media.to_out(storage, i) for i in images],
            "created_at": prop.created_at,
            "updated_at": prop.updated_at,
        }
    )


async def create(session: AsyncSession, user: User, data: PropertyData) -> Property:
    location = await locations.get_or_create(session, data.location)
    prop = Property(**data.model_dump(exclude={"location"}), created_by=user.id, location=location)
    session.add(prop)
    await session.commit()
    return prop


async def list_own(
    session: AsyncSession, user: User, limit: int, offset: int
) -> Sequence[Property]:
    statement = (
        select(Property)
        .where(Property.created_by == user.id, Property.deleted_at.is_(None))
        .order_by(Property.created_at.desc(), Property.id)
        .limit(limit)
        .offset(offset)
    )
    return (await session.scalars(statement)).all()


# Changing any of these can turn the record into a different property.
_IDENTIFYING = ("category", "location", "street_address", "latitude", "longitude")


async def _listings_to_review(
    session: AsyncSession, prop: Property, *, reset_authority: bool = False
) -> None:
    """A change to the property or its pictures sends reviewed listings back to review."""
    # Imported here: listings depends on properties, and only this function needs the reverse.
    from app.modules.listings import service as listing_rules
    from app.modules.listings.models import Listing
    from app.modules.listings.state import CLOSED, Status

    rows = await session.scalars(
        select(Listing)
        .where(Listing.property_id == prop.id)
        .with_for_update(of=Listing)
        .execution_options(populate_existing=True)
    )
    listings = rows.unique().all()
    if any(item.status == Status.SUSPENDED for item in listings):
        raise Conflict("The property cannot be changed while a listing is suspended")
    for item in listings:
        if item.status not in CLOSED:
            listing_rules.mark_content_changed(item)
            if reset_authority:
                listing_rules.reset_authority(item)


async def update(
    session: AsyncSession, user: User, property_id: uuid.UUID, patch: PropertyPatch
) -> Property:
    prop = await get_owned(session, user, property_id, lock=True)
    current = _current(prop)
    merged = validate_merged(PropertyData, current, patch.model_dump(exclude_unset=True))
    before = PropertyData.model_validate(current).model_dump()
    after = merged.model_dump()
    if after != before:
        moved = any(before[name] != after[name] for name in _IDENTIFYING)
        await _listings_to_review(session, prop, reset_authority=moved)
        for name in _FIELDS:
            setattr(prop, name, getattr(merged, name))
        prop.location = await locations.get_or_create(session, merged.location)
    await session.commit()
    return prop


async def delete(
    session: AsyncSession, storage: ObjectStorage | None, user: User, property_id: uuid.UUID
) -> None:
    from app.modules.listings.models import Listing

    prop = await get_owned(session, user, property_id, lock=True)
    if await session.scalar(select(Listing.id).where(Listing.property_id == prop.id).limit(1)):
        raise Conflict("A property with listings cannot be removed")
    now = datetime.now(UTC)
    prop.deleted_at = now
    images = (
        await session.scalars(
            select(PropertyImage).where(
                PropertyImage.property_id == prop.id, PropertyImage.deleted_at.is_(None)
            )
        )
    ).all()
    for image in images:
        image.deleted_at = now
    await session.commit()
    if storage:
        for image in images:
            await media.purge(session, storage, image)


async def add_image(
    session: AsyncSession,
    storage: ObjectStorage,
    user: User,
    property_id: uuid.UUID,
    processed: ProcessedImage,
    limit: int,
) -> ImageOut:
    prop = await get_owned(session, user, property_id, lock=True)  # serialises the limit check
    if await media.count_slots_used(session, prop.id) >= limit:
        raise Conflict(f"A property can have at most {limit} photographs")
    image = await media.reserve(session, prop.id, processed)
    image_id = image.id
    await session.commit()
    try:
        await storage.put(image.storage_key, processed.display, image.mime)
        await storage.put(image.thumbnail_key, processed.thumbnail, image.mime)
        prop = await get_owned(session, user, property_id, lock=True)
        await _listings_to_review(session, prop)
        image.ready = True
        await session.commit()
    except Exception:
        await session.rollback()
        failed = await session.get_one(PropertyImage, image_id, populate_existing=True)
        failed.deleted_at = datetime.now(UTC)
        await session.commit()
        await media.purge(session, storage, failed)
        raise
    return media.to_out(storage, image)


async def delete_image(
    session: AsyncSession,
    storage: ObjectStorage | None,
    user: User,
    property_id: uuid.UUID,
    image_id: uuid.UUID,
) -> None:
    prop = await get_owned(session, user, property_id, lock=True)
    image = await session.get(PropertyImage, image_id)
    # The image must belong to the property that was authorised.
    if image is None or image.property_id != prop.id or image.deleted_at or not image.ready:
        raise NotFound
    await _listings_to_review(session, prop)
    image.deleted_at = datetime.now(UTC)
    await session.commit()
    if storage:
        await media.purge(session, storage, image)


async def reorder_images(
    session: AsyncSession, user: User, property_id: uuid.UUID, order: list[uuid.UUID]
) -> None:
    prop = await get_owned(session, user, property_id, lock=True)
    images = {i.id: i for i in await media.visible_images(session, prop.id)}
    if len(order) != len(images) or set(order) != set(images):
        raise Conflict("The order must list every photograph of this property exactly once")
    await _listings_to_review(session, prop)  # the cover picture is part of what was reviewed
    for position, image_id in enumerate(order):
        images[image_id].position = position
    await session.commit()
