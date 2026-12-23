"""Image lifecycle. Callers have already authorised access to the property."""

import asyncio
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ServiceUnavailable
from app.modules.media.models import PropertyImage
from app.modules.media.processing import ProcessedImage, process_image, reencode
from app.modules.media.schemas import ImageOut
from app.modules.media.storage import ObjectStorage

logger = logging.getLogger(__name__)
# Decoding large pictures is memory hungry, so only a few run at once per process.
_PROCESSING = asyncio.Semaphore(2)


def require_storage(storage: ObjectStorage | None) -> ObjectStorage:
    if storage is None:
        raise ServiceUnavailable("File storage is not configured")
    return storage


async def process_upload(data: bytes, filename: str, max_pixels: int) -> ProcessedImage:
    async with _PROCESSING:
        return await asyncio.to_thread(process_image, data, filename, max_pixels)


async def reencode_upload(data: bytes, filename: str, max_pixels: int, edge: int) -> bytes:
    async with _PROCESSING:
        return await asyncio.to_thread(reencode, data, filename, max_pixels, edge)


async def visible_images(session: AsyncSession, property_id: uuid.UUID) -> Sequence[PropertyImage]:
    statement = (
        select(PropertyImage)
        .where(
            PropertyImage.property_id == property_id,
            PropertyImage.ready.is_(True),
            PropertyImage.deleted_at.is_(None),
        )
        .order_by(PropertyImage.position, PropertyImage.id)
    )
    return (await session.scalars(statement)).all()


def to_out(storage: ObjectStorage | None, image: PropertyImage) -> ImageOut:
    return ImageOut(
        id=image.id,
        position=image.position,
        width=image.width,
        height=image.height,
        url=storage.url(image.storage_key) if storage else None,
        thumbnail_url=storage.url(image.thumbnail_key) if storage else None,
    )


async def reserve(
    session: AsyncSession, property_id: uuid.UUID, processed: ProcessedImage
) -> PropertyImage:
    """Record the intent first, so an interrupted upload can be found and cleaned up."""
    position = await session.scalar(
        select(func.coalesce(func.max(PropertyImage.position), -1) + 1).where(
            PropertyImage.property_id == property_id, PropertyImage.deleted_at.is_(None)
        )
    )
    name = uuid.uuid4().hex  # keys never contain anything supplied by the client
    image = PropertyImage(
        property_id=property_id,
        storage_key=f"properties/{property_id}/{name}.jpg",
        thumbnail_key=f"properties/{property_id}/{name}_thumb.jpg",
        mime="image/jpeg",
        size_bytes=len(processed.display),
        width=processed.width,
        height=processed.height,
        sha256=processed.sha256,
        position=position or 0,
    )
    session.add(image)
    await session.flush()
    return image


async def count_slots_used(session: AsyncSession, property_id: uuid.UUID) -> int:
    statement = select(func.count()).where(
        PropertyImage.property_id == property_id, PropertyImage.deleted_at.is_(None)
    )
    return await session.scalar(statement) or 0


async def purge(session: AsyncSession, storage: ObjectStorage, image: PropertyImage) -> bool:
    """Remove the objects of a deleted image. False means it must be retried later."""
    image_id = image.id
    try:
        await storage.delete(image.storage_key)
        await storage.delete(image.thumbnail_key)
    except ServiceUnavailable:
        logger.warning("could not remove objects for image %s; will retry", image_id)
        return False
    image.purged_at = datetime.now(UTC)
    await session.commit()
    return True


async def purge_pending(session: AsyncSession, storage: ObjectStorage) -> tuple[int, int]:
    """Operator or scheduled clean-up of deleted and abandoned uploads: (done, failed)."""
    abandoned_before = datetime.now(UTC) - timedelta(hours=1)
    statement = select(PropertyImage).where(
        PropertyImage.purged_at.is_(None),
        or_(
            PropertyImage.deleted_at.is_not(None),
            and_(PropertyImage.ready.is_(False), PropertyImage.created_at < abandoned_before),
        ),
    )
    images = (await session.scalars(statement)).all()
    done = 0
    for image in images:
        image.deleted_at = image.deleted_at or datetime.now(UTC)
        await session.commit()
        done += await purge(session, storage, image)
    return done, len(images) - done
