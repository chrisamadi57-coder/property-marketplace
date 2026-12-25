from collections.abc import Callable

import pytest
from fastapi import FastAPI

from tests.conftest import running_client


async def test_liveness_does_not_depend_on_services(app_factory: Callable[..., FastAPI]) -> None:
    async with running_client(app_factory()) as client:
        response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(("environment", "status"), [("development", 200), ("production", 404)])
async def test_api_docs_are_hidden_in_production(
    app_factory: Callable[..., FastAPI], environment: str, status: int
) -> None:
    overrides = (
        {"app_env": environment, "app_url": "https://example.com"}
        if environment == "production"
        else {"app_env": environment}
    )
    async with running_client(app_factory(**overrides)) as client:
        assert (await client.get("/docs")).status_code == status
        assert (await client.get("/openapi.json")).status_code == status
