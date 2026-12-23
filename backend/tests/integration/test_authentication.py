from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from app.models import User, UserSession
from tests.conftest import closed_port, make_settings
from tests.integration.conftest import PASSWORD, Api, running_api

pytestmark = pytest.mark.integration

LOGIN, ME = "/api/v1/auth/login", "/api/v1/auth/me"


async def test_login_sets_a_hardened_cookie_and_stores_only_its_hash(api: Api) -> None:
    await api.register("ada@example.com")
    client = api.client()
    response = await client.post(LOGIN, json={"email": " ADA@example.com ", "password": PASSWORD})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-session=")
    for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/", "Max-Age="):
        assert flag in cookie
    assert "Domain=" not in cookie
    assert response.headers["cache-control"] == "no-store"
    token = client.cookies["__Host-session"]
    async with api.db() as db:
        stored = (await db.scalars(select(UserSession))).one()
    assert stored.token_hash != token and len(stored.token_hash) == 64
    assert (await client.get(ME)).json()["user"]["email"] == "ada@example.com"


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("ada@example.com", "wrong password here"),
        ("nobody@example.com", PASSWORD),
        ("' OR '1'='1", "' OR '1'='1"),
        ("ada@example.com'; DROP TABLE users;--", PASSWORD),
    ],
)
async def test_invalid_credentials_get_one_generic_answer(
    api: Api, email: str, password: str
) -> None:
    await api.register("ada@example.com")
    response = await api.client().post(LOGIN, json={"email": email, "password": password})
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}
    assert "set-cookie" not in response.headers
    await api.login("ada@example.com")  # table and account are intact


async def test_whatsapp_only_accounts_cannot_use_password_login(api: Api) -> None:
    async with api.db() as db:
        db.add(User(email="wa@example.com", display_name="WA", role="seeker"))
        await db.commit()
    response = await api.client().post(
        LOGIN, json={"email": "wa@example.com", "password": PASSWORD}
    )
    assert response.status_code == 401


@pytest.mark.parametrize("cookie", [None, "forged-token", ""])
async def test_missing_or_forged_sessions_are_rejected(api: Api, cookie: str | None) -> None:
    client = api.client()
    if cookie is not None:
        client.cookies.set("__Host-session", cookie)
    assert (await client.get(ME)).status_code == 401


@pytest.mark.parametrize(
    "change",
    [
        {"expires_at": datetime.now(UTC) - timedelta(seconds=1)},
        {"last_seen_at": datetime.now(UTC) - timedelta(minutes=61)},
        {"revoked_at": datetime.now(UTC)},
    ],
    ids=["expired", "idle", "revoked"],
)
async def test_dead_sessions_are_rejected(api: Api, change: dict[str, Any]) -> None:
    client = await api.user("ada@example.com")
    assert (await client.get(ME)).status_code == 200
    async with api.db() as db:
        await db.execute(update(UserSession).values(**change))
        await db.commit()
    assert (await client.get(ME)).status_code == 401


async def test_activity_refreshes_the_idle_timer(api: Api) -> None:
    client = await api.user("ada@example.com")
    old = datetime.now(UTC) - timedelta(minutes=30)
    async with api.db() as db:
        await db.execute(update(UserSession).values(last_seen_at=old))
        await db.commit()
    await client.get(ME)
    async with api.db() as db:
        assert (await db.scalars(select(UserSession.last_seen_at))).one() > old


async def test_logout_revokes_the_session_server_side(api: Api) -> None:
    client = await api.user("ada@example.com")
    stolen = client.cookies["__Host-session"]
    assert (await client.post("/api/v1/auth/logout")).status_code == 204
    replay = api.client()
    replay.cookies.set("__Host-session", stolen)
    assert (await replay.get(ME)).status_code == 401


@pytest.mark.parametrize("token", [None, "", "wrong", "é"])
async def test_state_changes_require_the_csrf_token(api: Api, token: str | None) -> None:
    client = await api.user("ada@example.com")
    del client.headers["X-CSRF-Token"]
    headers = {} if token is None else {b"X-CSRF-Token": token.encode()}
    assert (await client.post("/api/v1/auth/logout", headers=headers)).status_code == 403
    assert (await client.get(ME)).status_code == 200  # still signed in


async def test_csrf_token_of_another_session_is_refused(api: Api) -> None:
    first = await api.user("ada@example.com")
    second = await api.login("ada@example.com")
    first.headers["X-CSRF-Token"] = second.headers["X-CSRF-Token"]
    assert (await first.post("/api/v1/auth/logout")).status_code == 403


async def test_login_refuses_non_json_content_types(api: Api) -> None:
    # A cross-site form can send text/plain without a CORS preflight.
    await api.register("ada@example.com")
    response = await api.client().post(
        LOGIN,
        content=f'{{"email":"ada@example.com","password":"{PASSWORD}"}}',
        headers={"Content-Type": "text/plain"},
    )
    assert response.status_code == 422
    assert "set-cookie" not in response.headers


async def test_login_is_rate_limited_per_account_and_address(
    api_settings: dict[str, Any],
) -> None:
    settings = make_settings(**api_settings, login_rate_limit_per_account=3)
    async with running_api(settings) as api:
        await api.register("ada@example.com")
        attacker = api.client("198.51.100.9")
        wrong = {"email": "ada@example.com", "password": "wrong password here"}
        codes = [(await attacker.post(LOGIN, json=wrong)).status_code for _ in range(4)]
        assert codes == [401, 401, 401, 429]
        right = {"email": "ADA@example.com", "password": PASSWORD}
        blocked = await attacker.post(LOGIN, json=right)
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) > 0
        # The real user, elsewhere, is not locked out.
        assert (await api.client("192.0.2.7").post(LOGIN, json=right)).status_code == 200


async def test_one_address_cannot_spray_many_accounts(api_settings: dict[str, Any]) -> None:
    async with running_api(make_settings(**api_settings, login_rate_limit_per_ip=3)) as api:
        client = api.client()
        codes = [
            (
                await client.post(LOGIN, json={"email": f"u{n}@example.com", "password": PASSWORD})
            ).status_code
            for n in range(4)
        ]
    assert codes == [401, 401, 401, 429]


async def test_registration_is_rate_limited(api_settings: dict[str, Any]) -> None:
    settings = make_settings(**api_settings | {"register_rate_limit_per_ip": 2})
    async with running_api(settings) as api:
        client = api.client()
        codes = [
            (
                await client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": f"u{n}@example.com",
                        "password": PASSWORD,
                        "display_name": "User",
                        "role": "seeker",
                    },
                )
            ).status_code
            for n in range(3)
        ]
    assert codes == [201, 201, 429]


async def test_login_fails_closed_when_redis_is_down(api_settings: dict[str, Any]) -> None:
    settings = make_settings(**api_settings | {"redis_url": f"redis://127.0.0.1:{closed_port()}/0"})
    async with running_api(settings) as api:
        response = await api.client().post(
            LOGIN, json={"email": "ada@example.com", "password": PASSWORD}
        )
    assert response.status_code == 503


async def test_a_suspended_user_is_refused_even_if_a_session_survives(api: Api) -> None:
    # Suspension also revokes sessions; this covers the per-request status check on its own.
    client = await api.user("ada@example.com")
    async with api.db() as db:
        await db.execute(update(User).values(status="suspended"))
        await db.commit()
    assert (await client.get(ME)).status_code == 401
