"""Runs inside the API process. Scheduled work is in app.worker."""

import asyncio
import contextlib
import logging

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.modules.media.storage import ObjectStorage
from app.modules.whatsapp import service
from app.modules.whatsapp.client import WhatsAppClient

log = logging.getLogger(__name__)
IDLE_SECONDS = 2.0


class Worker:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        redis: Redis,
        storage: ObjectStorage | None,
        settings: Settings,
        client: WhatsAppClient,
    ) -> None:
        self.sessions = sessions
        self.redis = redis
        self.storage = storage
        self.settings = settings
        self.client = client
        self.wake = asyncio.Event()

    async def drain(self) -> None:
        """Do everything that is due now."""
        while True:
            answered = await service.process_next_event(
                self.sessions, self.redis, self.storage, self.settings
            )
            sent = await service.send_next_reply(self.sessions, self.client, self.settings)
            if not answered and not sent:
                return

    async def run(self) -> None:
        while True:
            self.wake.clear()
            try:
                await self.drain()
            except Exception as exc:  # the database may be restarting; keep going
                log.error("whatsapp worker: %s", type(exc).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.wake.wait(), IDLE_SECONDS)
