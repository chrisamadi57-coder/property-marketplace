import os
import socket
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi import FastAPI

from app.core.config import Settings
from app.main import create_app

FAKE_DATABASE_URL = "postgresql+psycopg://user:s3cret-db@127.0.0.1:1/unit_test"
FAKE_REDIS_URL = "redis://:s3cret-redis@127.0.0.1:1/0"


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "test",
        "database_url": FAKE_DATABASE_URL,
        "redis_url": FAKE_REDIS_URL,
    }
    values.update(overrides)
    return Settings(**values)


@asynccontextmanager
async def running_client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


@pytest.fixture
def real_urls() -> tuple[str, str]:
    """URLs of the isolated test services. Missing services fail, never skip."""
    database = os.environ.get("TEST_DATABASE_URL")
    redis = os.environ.get("TEST_REDIS_URL")
    if not database or not redis:
        pytest.fail("Set TEST_DATABASE_URL and TEST_REDIS_URL (see README, Testing).")
    if not urlsplit(database).path.endswith("_test"):
        pytest.fail("Refusing to run: the test database name must end in _test.")
    return database, redis


@pytest.fixture
def real_settings(real_urls: tuple[str, str]) -> Settings:
    return make_settings(database_url=real_urls[0], redis_url=real_urls[1])


@pytest.fixture
def app_factory() -> Callable[..., FastAPI]:
    return lambda **overrides: create_app(make_settings(**overrides))
