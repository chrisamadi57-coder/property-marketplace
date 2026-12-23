"""Runs inside the API process. Celery takes over in Section 8."""

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.matching import service

log = logging.getLogger(__name__)
IDLE_SECONDS = 3.0


class Worker:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    async def drain(self) -> None:
        while await service.process_next_event(self.sessions):
            pass

    async def run(self) -> None:
        while True:
            try:
                await self.drain()
            except Exception as exc:  # the database may be restarting; keep going
                log.error("matching worker: %s", type(exc).__name__)
            await asyncio.sleep(IDLE_SECONDS)
