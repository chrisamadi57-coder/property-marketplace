from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.locations.models import Location
from app.modules.locations.schemas import LocationData


async def get_or_create(session: AsyncSession, data: LocationData) -> Location:
    """Race-safe; part of the caller's transaction."""
    parts = (data.state, data.lga, data.city, data.neighbourhood or "")
    key = "|".join(parts).casefold()
    await session.execute(
        insert(Location)
        .values(**data.model_dump(), key=key)
        .on_conflict_do_nothing(index_elements=["key"])
    )
    return (await session.scalars(select(Location).where(Location.key == key))).one()
