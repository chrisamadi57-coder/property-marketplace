"""Against real PostgreSQL and Redis. Read-only apart from one expiring Redis key."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.database import create_engine, get_db_session
from app.core.redis import create_redis
from app.main import create_app
from tests.conftest import closed_port, make_settings, running_client

pytestmark = pytest.mark.integration


async def test_readiness_succeeds_with_real_services(real_settings: Settings) -> None:
    async with running_client(create_app(real_settings)) as client:
        response = await client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}
    assert response.headers["cache-control"] == "no-store"


async def test_postgres_is_version_18_in_utc_with_postgis_available(
    real_settings: Settings,
) -> None:
    engine = create_engine(real_settings)
    try:
        async with engine.connect() as connection:
            version = await connection.scalar(text("SHOW server_version_num"))
            timezone = await connection.scalar(text("SHOW timezone"))
            postgis = await connection.scalar(
                text("SELECT default_version FROM pg_available_extensions WHERE name='postgis'")
            )
    finally:
        await engine.dispose()
    assert int(version) >= 180000
    assert timezone == "UTC"
    assert postgis is not None and postgis.startswith("3.")


async def test_redis_round_trip_with_expiry(real_settings: Settings) -> None:
    redis = create_redis(real_settings)
    key = f"test:section1:{uuid.uuid4()}"
    try:
        await redis.set(key, "value", ex=30)
        assert await redis.get(key) == "value"
        assert 0 < await redis.ttl(key) <= 30
    finally:
        await redis.delete(key)
        await redis.aclose()


async def test_session_dependency_yields_a_working_session(real_settings: Settings) -> None:
    engine = create_engine(real_settings)
    state = SimpleNamespace(session_factory=async_sessionmaker(engine))
    request = Request({"type": "http", "app": SimpleNamespace(state=state)})
    try:
        async for session in get_db_session(request):
            assert await session.scalar(text("SELECT 41 + 1")) == 42
    finally:
        await engine.dispose()


@pytest.mark.parametrize("broken", ["database", "redis"])
async def test_readiness_returns_503_for_an_unreachable_dependency(
    real_urls: tuple[str, str], broken: str
) -> None:
    urls = {"database_url": real_urls[0], "redis_url": real_urls[1]}
    port = closed_port()
    urls[f"{broken}_url"] = (
        f"postgresql+psycopg://u:hunter2@127.0.0.1:{port}/x_test"
        if broken == "database"
        else f"redis://:hunter2@127.0.0.1:{port}/0"
    )
    async with running_client(create_app(make_settings(**urls))) as client:
        response = await client.get("/health/ready")
        assert (await client.get("/health/live")).status_code == 200
    assert response.status_code == 503
    assert response.json()["checks"][broken] == "unavailable"
    assert list(response.json()["checks"].values()).count("ok") == 1
    assert "hunter2" not in response.text


@pytest.mark.parametrize("broken", ["database", "redis"])
async def test_readiness_returns_503_for_wrong_credentials(
    real_urls: tuple[str, str], broken: str
) -> None:
    from sqlalchemy.engine import make_url

    database, redis = real_urls
    if broken == "database":
        database = make_url(database).set(password="wrong").render_as_string(hide_password=False)
    else:
        redis = make_url(redis).set(password="wrong").render_as_string(hide_password=False)
    settings = make_settings(database_url=database, redis_url=redis)
    async with running_client(create_app(settings)) as client:
        response = await client.get("/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"][broken] == "unavailable"
