"""Scheduled work, run by Celery: `celery -A app.worker worker` and `celery -A app.worker beat`.

The database records what is left to do, so a missed, repeated or failed run is harmless: the next
tick picks up the same work.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from celery import Celery
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import create_engine
from app.core.sentry import init_sentry
from app.modules.listings import expiry
from app.modules.notifications import alerts

log = logging.getLogger(__name__)
EXPIRY_SECONDS = 600

Job = Callable[[async_sessionmaker[AsyncSession], Settings], Awaitable[int]]


async def run_job(job: Job, settings: Settings) -> int:
    engine = create_engine(settings)
    try:
        return await job(async_sessionmaker(engine, expire_on_commit=False), settings)
    finally:
        await engine.dispose()


def create_celery(settings: Settings) -> Celery:
    init_sentry(settings)
    app = Celery("property-marketplace", broker=settings.redis_url.get_secret_value())
    app.conf.update(
        task_ignore_result=True,
        task_default_queue=f"{settings.redis_key_prefix}-jobs",
        broker_connection_retry_on_startup=True,
        beat_schedule={
            # A tick that waited a whole interval is dropped; the next one does the work.
            "send-alerts": {
                "task": "alerts",
                "schedule": settings.alert_interval_seconds,
                "options": {"expires": settings.alert_interval_seconds},
            },
            "expire-listings": {
                "task": "expire-listings",
                "schedule": EXPIRY_SECONDS,
                "options": {"expires": EXPIRY_SECONDS},
            },
        },
    )

    def run(name: str, job: Job) -> None:
        done = asyncio.run(run_job(job, settings))
        if done:
            log.info("%s: %s", name, done)

    @app.task(name="alerts")
    def send_alerts() -> None:
        run("alerts queued", alerts.queue_due)

    @app.task(name="expire-listings")
    def expire_listings() -> None:
        run("listings expired", expiry.expire_due)

    return app


def __getattr__(name: str) -> Celery:
    # Built on first use (by `celery -A app.worker`), so importing needs no environment.
    if name in ("app", "celery"):
        instance = create_celery(get_settings())
        globals()["app"] = globals()["celery"] = instance
        return instance
    raise AttributeError(name)
