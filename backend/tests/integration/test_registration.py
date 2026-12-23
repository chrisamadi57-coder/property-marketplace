import asyncio

import pytest
from sqlalchemy import func, select

from app.models import Agent, User
from tests.integration.conftest import PASSWORD, Api

pytestmark = pytest.mark.integration

URL = "/api/v1/auth/register"


def body(**changes: object) -> dict[str, object]:
    base: dict[str, object] = {
        "email": "ada@example.com",
        "password": PASSWORD,
        "display_name": "Ada Obi",
        "role": "seeker",
    }
    return base | changes


async def test_registration_stores_an_argon2id_hash_and_hides_it(api: Api) -> None:
    response = await api.client().post(URL, json=body(email="Ada@Example.com"))
    assert response.status_code == 201
    assert response.json()["email"] == "ada@example.com"
    assert response.json()["role"] == "seeker"
    assert not {"password", "password_hash"} & response.json().keys()
    assert "set-cookie" not in response.headers
    async with api.db() as db:
        user = (await db.scalars(select(User))).one()
        assert user.password_hash and user.password_hash.startswith("$argon2id$")
        assert PASSWORD not in user.password_hash
        assert user.id.version == 7
        assert await db.scalar(select(func.count()).select_from(Agent)) == 0


@pytest.mark.parametrize("role", ["owner", "agent"])
async def test_providers_get_an_unverified_profile(api: Api, role: str) -> None:
    await api.register("p@example.com", role, business_name="Lekki Homes")
    async with api.db() as db:
        agent = (await db.scalars(select(Agent))).one()
    assert (agent.identity_status, agent.business_status) == ("unverified", "unverified")
    assert agent.business_name == "Lekki Homes"


async def test_duplicate_email_is_rejected_regardless_of_case(api: Api) -> None:
    await api.register("ada@example.com", "agent")
    response = await api.client().post(URL, json=body(email="ADA@EXAMPLE.COM", role="owner"))
    assert response.status_code == 409
    async with api.db() as db:
        assert await db.scalar(select(func.count()).select_from(User)) == 1
        assert await db.scalar(select(func.count()).select_from(Agent)) == 1


async def test_concurrent_duplicate_registrations_create_one_account(api: Api) -> None:
    client = api.client()
    responses = await asyncio.gather(*(client.post(URL, json=body()) for _ in range(5)))
    assert sorted(r.status_code for r in responses) == [201, 409, 409, 409, 409]
    async with api.db() as db:
        assert await db.scalar(select(func.count()).select_from(User)) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"role": "admin"},
        {"role": "superuser"},
        {"status": "active"},
        {"phone_e164": "+2348030000000"},
        {"whatsapp_user_id": "NG.123"},
        {"identity_status": "verified"},
        {"email": "not-an-email"},
        {"password": "short"},
        {"password": "x" * 129},
        {"display_name": "   "},
        {"business_name": "Seekers have none"},
    ],
)
async def test_invalid_or_escalating_input_is_rejected(
    api: Api, changes: dict[str, object]
) -> None:
    response = await api.client().post(URL, json=body(**changes))
    assert response.status_code == 422
    async with api.db() as db:
        assert await db.scalar(select(func.count()).select_from(User)) == 0


async def test_validation_errors_do_not_echo_the_password(api: Api) -> None:
    response = await api.client().post(URL, json=body(password="hunter2"))
    assert response.status_code == 422
    assert "hunter2" not in response.text
    response = await api.client().post(URL, json={"password": "hunter2-but-long-enough"})
    assert "hunter2" not in response.text
