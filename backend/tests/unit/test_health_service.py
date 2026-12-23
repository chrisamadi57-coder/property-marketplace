import asyncio
import logging

import pytest

from app.health.service import check_readiness


async def succeed() -> None:
    return None


async def fail() -> None:
    raise ConnectionError("redis://:hunter2@internal-host refused")


async def hang() -> None:
    await asyncio.sleep(30)


async def test_ready_when_all_probes_succeed() -> None:
    result = await check_readiness(succeed, succeed, timeout_seconds=1)
    assert result.model_dump() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}


@pytest.mark.parametrize(
    ("database", "redis", "expected"),
    [
        (fail, succeed, {"database": "unavailable", "redis": "ok"}),
        (succeed, fail, {"database": "ok", "redis": "unavailable"}),
        (fail, fail, {"database": "unavailable", "redis": "unavailable"}),
    ],
)
async def test_any_failed_probe_makes_service_unavailable(database, redis, expected) -> None:  # type: ignore[no-untyped-def]
    result = await check_readiness(database, redis, timeout_seconds=1)
    assert result.status == "unavailable"
    assert result.checks.model_dump() == expected


async def test_hanging_dependency_is_cut_off_by_the_timeout() -> None:
    async with asyncio.timeout(2):
        result = await check_readiness(hang, succeed, timeout_seconds=0.05)
    assert result.checks.database == "unavailable"


async def test_failure_details_are_not_logged_or_returned(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        result = await check_readiness(succeed, fail, timeout_seconds=1)
    assert "ConnectionError" in caplog.text
    assert "hunter2" not in caplog.text
    assert "hunter2" not in result.model_dump_json()
