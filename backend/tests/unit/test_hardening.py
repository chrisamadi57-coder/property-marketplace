import logging
from collections.abc import Callable
from typing import Any

import pytest
import sentry_sdk
from fastapi import FastAPI
from pydantic import ValidationError

from app.core.http import RequestIdFilter, allowed_hosts, request_id_ctx
from app.core.sentry import init_sentry, scrub_event
from tests.conftest import make_settings, running_client


async def test_security_headers_and_request_id(app_factory: Callable[..., FastAPI]) -> None:
    async with running_client(app_factory()) as client:
        response = await client.get("/health/live", headers={"X-Request-ID": "abc-123"})
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["X-Request-ID"] == "abc-123"
    assert "cache-control" not in response.headers


async def test_invalid_request_id_is_replaced(app_factory: Callable[..., FastAPI]) -> None:
    async with running_client(app_factory()) as client:
        response = await client.get("/health/live", headers={"X-Request-ID": "has spaces!"})
    assert response.headers["X-Request-ID"] != "has spaces!"
    assert len(response.headers["X-Request-ID"]) == 32


async def test_authenticated_paths_are_never_cached(app_factory: Callable[..., FastAPI]) -> None:
    async with running_client(app_factory()) as client:
        response = await client.get("/api/v1/agents/me")
    assert response.status_code == 401
    assert response.headers["Cache-Control"] == "no-store"


async def test_hsts_only_in_production_over_secure_transport(
    app_factory: Callable[..., FastAPI],
) -> None:
    async with running_client(app_factory()) as client:
        plain = await client.get("/health/live")
    assert "strict-transport-security" not in plain.headers

    prod = app_factory(app_env="production", app_url="https://example.com")
    async with running_client(prod) as client:
        forwarded = await client.get("/health/live", headers={"X-Forwarded-Proto": "https"})
    assert forwarded.headers["Strict-Transport-Security"].startswith("max-age=31536000")


async def test_trusted_hosts(app_factory: Callable[..., FastAPI]) -> None:
    async with running_client(app_factory(trusted_hosts="example.com")) as client:
        allowed = await client.get("http://example.com/health/live")
        internal = await client.get("/health/live")  # host "test" is always allowed
        refused = await client.get("http://evil.example/health/live")
    assert allowed.status_code == 200
    assert internal.status_code == 200
    assert refused.status_code == 400


def test_allowed_hosts_parsing() -> None:
    hosts = allowed_hosts("https://Example.com/, api.example.com:443")
    assert "example.com" in hosts
    assert "api.example.com:443" in hosts
    assert "localhost" in hosts
    assert "api" in hosts


def test_request_id_filter() -> None:
    token = request_id_ctx.set("req-42")
    try:
        record = logging.LogRecord("t", logging.INFO, __file__, 1, "hello", (), None)
        assert RequestIdFilter().filter(record) is True
        assert record.request_id == "req-42"  # type: ignore[attr-defined]
    finally:
        request_id_ctx.reset(token)


@pytest.mark.parametrize(
    "overrides",
    [
        {"app_url": "http://example.com"},
        {"storage_endpoint": "http://storage.example.com"},
        {"log_level": "DEBUG"},
    ],
)
def test_production_requires_https_and_quiet_logs(overrides: dict[str, Any]) -> None:
    values: dict[str, Any] = {"app_env": "production", "app_url": "https://example.com"}
    values.update(overrides)
    with pytest.raises(ValidationError):
        make_settings(**values)


def test_production_settings_pass() -> None:
    settings = make_settings(
        app_env="production",
        app_url="https://example.com",
        storage_endpoint="https://storage.example.com",
    )
    assert settings.app_env == "production"


def test_sentry_is_off_without_a_dsn() -> None:
    assert init_sentry(make_settings()) is False


def test_sentry_init_is_restrictive(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: captured.update(kwargs))
    settings = make_settings(sentry_dsn="https://public@example.com/1", sentry_release="v9-test")
    assert init_sentry(settings) is True
    assert captured["dsn"] == "https://public@example.com/1"
    assert captured["environment"] == "test"
    assert captured["release"] == "v9-test"
    assert captured["before_send"] is scrub_event
    assert captured["data_collection"]["user_info"] is False
    assert captured["data_collection"]["http_bodies"] == []
    assert len(captured["integrations"]) == 2


def test_scrub_event_removes_secrets_and_personal_data() -> None:
    event: dict[str, Any] = {
        "request": {
            "headers": {"Authorization": "Bearer abc", "X-Request-ID": "r1"},
            "data": {"email": "a@b.c", "password": "hunter2", "nested": {"api_key": "k1"}},
            "query_string": "hub.verify_token=tok123&city=Ikeja",
            "cookies": {"session": "cookie-value"},
        },
        "user": {"id": "u1", "email": "a@b.c", "username": "a"},
        "extra": {"refresh_token": "r-1", "count": 3},
    }
    scrubbed = scrub_event(event, {})
    rendered = str(scrubbed)
    for secret in ("hunter2", "Bearer abc", "tok123", "cookie-value", "a@b.c", "k1", "r-1"):
        assert secret not in rendered
    assert scrubbed["request"]["query_string"].startswith("hub.verify_token=")
    assert "city=Ikeja" in scrubbed["request"]["query_string"]
    assert scrubbed["user"] == {"id": "u1"}
    assert scrubbed["extra"]["count"] == 3
