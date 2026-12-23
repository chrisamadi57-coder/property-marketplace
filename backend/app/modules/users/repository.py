import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User


async def get(session: AsyncSession, user_id: uuid.UUID, *, lock: bool = False) -> User | None:
    return await session.get(User, user_id, with_for_update=lock)


async def get_by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(User.email == email.lower()))


async def get_by_whatsapp_id(session: AsyncSession, whatsapp_user_id: str) -> User | None:
    return await session.scalar(select(User).where(User.whatsapp_user_id == whatsapp_user_id))


async def get_by_phone(session: AsyncSession, phone: str) -> User | None:
    return await session.scalar(select(User).where(User.phone_e164 == phone))


async def list_page(session: AsyncSession, limit: int, offset: int) -> Sequence[User]:
    statement = select(User).order_by(User.created_at.desc(), User.id).limit(limit).offset(offset)
    return (await session.scalars(statement)).all()
