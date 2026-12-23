import uuid

import pytest
from sqlalchemy import select

from app.models import Agent, AuditLog, User
from tests.integration.conftest import PASSWORD, Api

pytestmark = pytest.mark.integration

USERS = "/api/v1/admin/users"
REASON = {"reason": "Reported for fraud"}
PUBLIC = {
    ("post", "/api/v1/auth/register"),
    ("post", "/api/v1/auth/login"),
    ("get", "/api/v1/public/listings/{listing_id}"),
    ("get", "/api/v1/public/listings"),
}


async def test_every_non_public_route_requires_authentication(api: Api) -> None:
    client = api.client()
    checked = 0
    for path, operations in api.app.openapi()["paths"].items():
        for method in operations:
            if not path.startswith("/api/") or (method, path) in PUBLIC:
                continue
            url = path.replace("{kind}", "identity").replace("{decision}", "verify")
            url = url.replace("{", "").replace("}", "")
            for name in (
                "agent_id",
                "user_id",
                "session_id",
                "property_id",
                "listing_id",
                "image_id",
                "document_id",
                "report_id",
                "subject_id",
            ):
                url = url.replace(name, str(uuid.uuid4()))
            response = await client.request(method, url, json={})
            assert response.status_code == 401, f"{method} {path} -> {response.status_code}"
            checked += 1
    assert checked >= 10


@pytest.mark.parametrize("role", ["seeker", "owner", "agent"])
async def test_only_administrators_reach_admin_routes(api: Api, role: str) -> None:
    victim = await api.register("victim@example.com")
    client = await api.user("u@example.com", role)
    assert (await client.get(USERS)).status_code == 403
    for action in ("suspend", "reactivate"):
        response = await client.post(f"{USERS}/{victim['id']}/{action}", json=REASON)
        assert response.status_code == 403
    async with api.db() as db:
        assert (await db.get(User, uuid.UUID(victim["id"]))).status == "active"  # type: ignore[union-attr]
        assert (await db.scalars(select(AuditLog))).all() == []


async def test_admin_lists_users_without_secrets(api: Api) -> None:
    await api.register("a@example.com")
    admin = await api.admin()
    response = await admin.get(USERS, params={"limit": 1})
    assert response.status_code == 200 and len(response.json()) == 1
    assert "password" not in response.text and "argon2" not in response.text
    assert (await admin.get(USERS, params={"limit": 101})).status_code == 422


async def test_suspension_ends_sessions_blocks_login_and_is_audited(api: Api) -> None:
    target = await api.register("bad@example.com", "agent")
    victim = await api.login("bad@example.com")
    admin = await api.admin()
    admin_id = (await admin.get("/api/v1/auth/me")).json()["user"]["id"]

    response = await admin.post(f"{USERS}/{target['id']}/suspend", json=REASON)
    assert response.status_code == 200 and response.json()["status"] == "suspended"
    assert (await victim.get("/api/v1/auth/me")).status_code == 401
    credentials = {"email": "bad@example.com", "password": PASSWORD}
    assert (await api.client().post("/api/v1/auth/login", json=credentials)).status_code == 403
    wrong = credentials | {"password": "wrong password here"}
    assert (await api.client().post("/api/v1/auth/login", json=wrong)).status_code == 401

    await admin.post(f"{USERS}/{target['id']}/reactivate", json={"reason": "Appeal upheld"})
    assert (await victim.get("/api/v1/auth/me")).status_code == 401  # old session stays dead
    await api.login("bad@example.com")

    async with api.db() as db:
        entries = (
            await db.scalars(
                select(AuditLog).where(AuditLog.actor_id.is_not(None)).order_by(AuditLog.id)
            )
        ).all()
    assert [(e.action, str(e.actor_id), str(e.entity_id)) for e in entries] == [
        ("user.suspend", admin_id, target["id"]),
        ("user.reactivate", admin_id, target["id"]),
    ]
    assert entries[0].before == {"status": "active"}
    assert entries[0].after == {"status": "suspended"}
    assert entries[0].reason == "Reported for fraud"


async def test_admin_cannot_suspend_administrators_or_unknown_users(api: Api) -> None:
    admin = await api.admin()
    other = await api.admin("second@example.com")
    other_id = (await other.get("/api/v1/auth/me")).json()["user"]["id"]
    assert (await admin.post(f"{USERS}/{other_id}/suspend", json=REASON)).status_code == 403
    assert (await admin.post(f"{USERS}/{uuid.uuid4()}/suspend", json=REASON)).status_code == 404
    assert (await admin.post(f"{USERS}/{other_id}/suspend", json={})).status_code == 422


async def test_an_agent_cannot_read_or_change_another_agents_profile(api: Api) -> None:
    alice = await api.user("alice@example.com", "agent")
    mallory = await api.user("mallory@example.com", "agent")
    alice_id = (await alice.get("/api/v1/agents/me")).json()["id"]
    url = f"/api/v1/agents/{alice_id}"

    assert (await mallory.get(url)).status_code == 404
    response = await mallory.patch(url, json={"business_name": "Hijacked"})
    assert response.status_code == 404
    admin = await api.admin()
    assert (await admin.get(url)).status_code == 200
    assert (await admin.patch(url, json={"business_name": "Admin edit"})).status_code == 403

    assert (await alice.patch(url, json={"business_name": "Alice Homes"})).status_code == 200
    async with api.db() as db:
        agent = await db.get(Agent, uuid.UUID(alice_id))
        assert agent is not None and agent.business_name == "Alice Homes"


async def test_seekers_cannot_access_provider_profiles(api: Api) -> None:
    agent = await api.user("agent@example.com", "agent")
    agent_id = (await agent.get("/api/v1/agents/me")).json()["id"]
    seeker = await api.user("seeker@example.com")
    assert (await seeker.get("/api/v1/agents/me")).status_code == 403
    assert (await seeker.get(f"/api/v1/agents/{agent_id}")).status_code == 403


async def test_agents_cannot_verify_themselves(api: Api) -> None:
    agent = await api.user("agent@example.com", "agent")
    agent_id = (await agent.get("/api/v1/agents/me")).json()["id"]
    response = await agent.patch(
        f"/api/v1/agents/{agent_id}",
        json={"business_name": "Ok", "identity_status": "verified"},
    )
    assert response.status_code == 422
    assert (await agent.get("/api/v1/agents/me")).json()["identity_status"] == "unverified"


async def test_users_can_only_see_and_revoke_their_own_sessions(api: Api) -> None:
    alice = await api.user("alice@example.com")
    alice_phone = await api.login("alice@example.com")
    mallory = await api.user("mallory@example.com")

    listed = (await alice.get("/api/v1/auth/sessions")).json()
    assert len(listed) == 2 and sum(item["current"] for item in listed) == 1
    assert len((await mallory.get("/api/v1/auth/sessions")).json()) == 1
    other = next(item["id"] for item in listed if not item["current"])

    assert (await mallory.delete(f"/api/v1/auth/sessions/{other}")).status_code == 404
    assert (await alice_phone.get("/api/v1/auth/me")).status_code == 200
    assert (await alice.delete(f"/api/v1/auth/sessions/{other}")).status_code == 204
    assert (await alice_phone.get("/api/v1/auth/me")).status_code == 401
