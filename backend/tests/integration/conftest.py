"""Every test gets its own database, cloned from a template built by the real migrations."""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import boto3
import httpx
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from botocore.config import Config as BotoConfig
from fastapi import FastAPI
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.main import create_app
from tests.conftest import make_settings

BACKEND = Path(__file__).parents[2]
PASSWORD = "correct horse battery staple"


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["database_url"] = database_url
    config.attributes["configure_logger"] = False
    return config


class DatabaseFactory:
    def __init__(self, base_url: str) -> None:
        self.base = make_url(base_url)
        self.created: list[str] = []

    def _admin(self, statement: str) -> None:
        dsn = self.base.set(drivername="postgresql").render_as_string(hide_password=False)
        with psycopg.connect(dsn, autocommit=True) as connection:
            connection.execute(statement.encode())

    def create(self, template: str = "template0") -> str:
        name = f"pm_{uuid.uuid4().hex[:16]}_test"
        self._admin(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')
        self.created.append(name)
        return self.base.set(database=name).render_as_string(hide_password=False)

    def drop_all(self) -> None:
        for name in reversed(self.created):
            self._admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        self.created.clear()


@pytest.fixture(scope="session")
def template_database() -> Iterator[str]:
    import os

    base = os.environ.get("TEST_DATABASE_URL", "")
    if not make_url(base or "postgresql://x/x").database.endswith("_test"):  # type: ignore[union-attr]
        pytest.fail("TEST_DATABASE_URL must be set to a database ending in _test.")
    factory = DatabaseFactory(base)
    url = factory.create()
    command.upgrade(alembic_config(url), "head")
    yield make_url(url).database or ""
    factory.drop_all()


@pytest.fixture
def databases(real_urls: tuple[str, str]) -> Iterator[DatabaseFactory]:
    factory = DatabaseFactory(real_urls[0])
    yield factory
    factory.drop_all()


@pytest.fixture
def database_url(databases: DatabaseFactory, template_database: str) -> str:
    return databases.create(template_database)


class Api:
    """A running application plus helpers to act as different users."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app
        self._clients: list[httpx.AsyncClient] = []

    def client(self, ip: str = "203.0.113.1") -> httpx.AsyncClient:
        # https so the Secure session cookie is sent back.
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app, client=(ip, 5000)),
            base_url="https://test",
        )
        self._clients.append(client)
        return client

    @asynccontextmanager
    async def db(self) -> AsyncIterator[AsyncSession]:
        async with self.app.state.session_factory() as session:
            yield session

    async def register(self, email: str, role: str = "seeker", **extra: Any) -> dict[str, Any]:
        body = {"email": email, "password": PASSWORD, "display_name": "Test User", "role": role}
        response = await self.client().post("/api/v1/auth/register", json=body | extra)
        assert response.status_code == 201, response.text
        result: dict[str, Any] = response.json()
        return result

    async def login(self, email: str, password: str = PASSWORD) -> httpx.AsyncClient:
        """Return a client carrying the session cookie and CSRF header."""
        client = self.client()
        response = await client.post(
            "/api/v1/auth/login", json={"email": email, "password": password}
        )
        assert response.status_code == 200, response.text
        client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
        return client

    async def user(self, email: str, role: str = "seeker") -> httpx.AsyncClient:
        await self.register(email, role)
        return await self.login(email)

    async def admin(self, email: str = "admin@example.com") -> httpx.AsyncClient:
        from app.cli import create_admin

        async with self.db() as session:
            await create_admin(session, email, "Admin", PASSWORD)
        return await self.login(email)

    async def close(self) -> None:
        for client in self._clients:
            await client.aclose()


@asynccontextmanager
async def running_api(settings: Settings) -> AsyncIterator[Api]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        api = Api(app)
        try:
            yield api
        finally:
            await api.close()
            prefix = settings.redis_key_prefix
            try:
                async for key in app.state.redis.scan_iter(f"{prefix}:*"):
                    await app.state.redis.delete(key)
            except Exception:  # noqa: S110 - some tests point at an unreachable Redis
                pass


@pytest.fixture
def api_settings(database_url: str, real_urls: tuple[str, str]) -> dict[str, Any]:
    return {
        "database_url": database_url,
        "redis_url": real_urls[1],
        "redis_key_prefix": f"test-{uuid.uuid4().hex}",
        "register_rate_limit_per_ip": 1000,
        # Tests run matching themselves, so results do not depend on timing.
        "matching_worker_enabled": False,
    }


@pytest.fixture
async def api(api_settings: dict[str, Any]) -> AsyncIterator[Api]:
    async with running_api(make_settings(**api_settings)) as running:
        yield running


@pytest.fixture
def storage_settings() -> Iterator[dict[str, Any]]:
    """A private bucket per test on the real test object store. Missing service fails."""
    import os

    names = ("TEST_STORAGE_ENDPOINT", "TEST_STORAGE_ACCESS_KEY", "TEST_STORAGE_SECRET_KEY")
    if not all(os.environ.get(n) for n in names):
        pytest.fail(f"Set {', '.join(names)} (see README, Testing).")
    settings = {
        "storage_endpoint": os.environ[names[0]],
        "storage_access_key": os.environ[names[1]],
        "storage_secret_key": os.environ[names[2]],
        "storage_bucket": f"test-{uuid.uuid4().hex}",
    }
    client = s3_client(settings)
    buckets = (settings["storage_bucket"], documents_bucket(settings))
    for bucket in buckets:
        client.create_bucket(Bucket=bucket)
    yield settings
    for bucket in buckets:
        for key in bucket_keys(settings, bucket):
            client.delete_object(Bucket=bucket, Key=key)
        client.delete_bucket(Bucket=bucket)


def documents_bucket(settings: dict[str, Any]) -> str:
    return f"{settings['storage_bucket']}-documents"


def s3_client(settings: dict[str, Any]) -> Any:
    return boto3.client(
        "s3",
        endpoint_url=settings["storage_endpoint"],
        aws_access_key_id=settings["storage_access_key"],
        aws_secret_access_key=settings["storage_secret_key"],
        region_name="auto",
        config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def bucket_keys(settings: dict[str, Any], bucket: str | None = None) -> list[str]:
    name = bucket or settings["storage_bucket"]
    listed = s3_client(settings).list_objects_v2(Bucket=name)
    return sorted(item["Key"] for item in listed.get("Contents", []))


@pytest.fixture
async def media_api(
    api_settings: dict[str, Any], storage_settings: dict[str, Any]
) -> AsyncIterator[Api]:
    async with running_api(make_settings(**api_settings, **storage_settings)) as running:
        yield running
