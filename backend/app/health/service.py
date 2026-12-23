"""Dependency probes. Failure details are logged by type only, never returned."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.health.schemas import DependencyStatus, ReadinessResponse, Status

logger = logging.getLogger(__name__)

Probe = Callable[[], Awaitable[None]]


async def probe_database(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def probe_redis(redis: Redis) -> None:
    await redis.ping()


async def run_probe(name: str, probe: Probe, timeout_seconds: float) -> Status:
    try:
        async with asyncio.timeout(timeout_seconds):
            await probe()
    except Exception as exc:  # any failure means "not ready"
        # Exception messages can embed connection details, so log the class only.
        logger.warning("readiness check failed: %s (%s)", name, type(exc).__name__)
        return "unavailable"
    return "ok"


async def check_readiness(
    database: Probe, redis: Probe, timeout_seconds: float
) -> ReadinessResponse:
    database_status, redis_status = await asyncio.gather(
        run_probe("database", database, timeout_seconds),
        run_probe("redis", redis, timeout_seconds),
    )
    healthy = database_status == redis_status == "ok"
    return ReadinessResponse(
        status="ok" if healthy else "unavailable",
        checks=DependencyStatus(database=database_status, redis=redis_status),
    )
