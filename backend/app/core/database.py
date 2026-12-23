"""Async SQLAlchemy engine and request-scoped session dependency."""

from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_timeout=settings.health_check_timeout_seconds,
        connect_args={
            # libpq takes whole seconds and treats values below 2 as 2.
            "connect_timeout": max(2, round(settings.health_check_timeout_seconds)),
            "options": "-c timezone=UTC",
        },
    )


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield one session per request. Callers own commit; errors roll back on close."""
    factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with factory() as session:
        yield session
