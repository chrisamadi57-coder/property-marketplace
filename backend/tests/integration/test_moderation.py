import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from app.core.errors import Conflict
from app.modules.listings.models import Listing
from app.modules.moderation import service as moderation
from app.modules.users.models import User
from tests.conftest import make_settings
from tests.integration.conftest import Api, running_api
from tests.integration.listing_helpers import (
    approve,
    new_listing,
    new_property,
    provider,
)

ADMIN = "/api/v1/admin"
REASON = {"reason": "Policy reason"}


async def submitted(api: Api, owner: httpx.AsyncClient, **changes: Any) -> str:
    listing = await new_listing(owner, await new_property(owner), **changes)
    assert (await owner.post(f"/api/v1/listings/{listing}/submit")).status_code == 200
    return listing


async def read(client: httpx.AsyncClient, listing: str) -> dict[str, Any]:
    body: dict[str, Any] = (await client.get(f"/api/v1/listings/{listing}")).json()
    return body


async def public_status(api: Api, listing: str) -> int:
    return (await api.client().get(f"/api/v1/public/listings/{listing}")).status_code


async def act(admin: httpx.AsyncClient, listing: str, action: str, **body: Any) -> httpx.Response:
    return await admin.post(f"{ADMIN}/listings/{listing}/{action}", json=body)


async def test_approval_publishes_for_a_limited_time(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    listing = await submitted(api, owner)
    [queued] = (await admin.get(f"{ADMIN}/listings")).json()
    assert (queued["id"], await public_status(api, listing)) == (listing, 404)
    response = await act(admin, listing, "approve", version=queued["version"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_public"] and await public_status(api, listing) == 200
    lifetime = datetime.fromisoformat(body["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=89) < lifetime <= timedelta(days=90)
    assert (await admin.get(f"{ADMIN}/listings")).json() == []


async def test_stale_review_cannot_approve_changed_content(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    listing = await submitted(api, owner)
    seen = (await read(admin, listing))["version"]
    await owner.patch(f"/api/v1/listings/{listing}", json={"price": "1"})
    assert (await act(admin, listing, "approve", version=seen)).status_code == 409
    assert (await act(admin, listing, "reject", version=seen, **REASON)).status_code == 409
    assert await public_status(api, listing) == 404
    assert (await act(admin, listing, "approve", version=seen + 1)).status_code == 200


async def test_rejection_is_explained_and_can_be_fixed(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    listing = await submitted(api, owner)
    assert (await act(admin, listing, "reject", version=1)).status_code == 422
    assert (await act(admin, listing, "reject", version=1, **REASON)).status_code == 200
    body = await read(owner, listing)
    assert (body["status"], body["rejection_reason"]) == ("rejected", "Policy reason")
    url = f"/api/v1/listings/{listing}"
    assert (await owner.post(f"{url}/submit")).status_code == 409  # unchanged
    await owner.patch(url, json={"price": "2"})
    assert (await owner.post(f"{url}/submit")).status_code == 200


async def test_approval_rechecks_the_provider(api: Api) -> None:
    from tests.integration.listing_helpers import verify_identity

    owner, admin = await provider(api), await api.admin()
    listing = await submitted(api, owner)
    await verify_identity(api, "owner@example.com", "suspended")
    assert (await act(admin, listing, "approve", version=1)).status_code == 409
    await verify_identity(api, "owner@example.com")
    me = (await owner.get("/api/v1/auth/me")).json()["user"]["id"]
    await admin.post(f"{ADMIN}/users/{me}/suspend", json=REASON)
    assert (await act(admin, listing, "approve", version=1)).status_code == 409
    assert (await read(admin, listing))["status"] == "pending_review"


async def test_suspension_cannot_be_sidestepped(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    property_id = await new_property(owner)
    first = await new_listing(owner, property_id)
    await approve(api, first)
    assert (await act(admin, first, "suspend", **REASON)).status_code == 200
    assert await public_status(api, first) == 404
    body = await read(owner, first)
    assert (body["status"], body["rejection_reason"]) == ("suspended", "Policy reason")
    for changes in ({}, {"transaction_type": "sale", "payment_frequency": "one_off"}):
        other = await new_listing(owner, property_id, **changes)
        assert (await owner.post(f"/api/v1/listings/{other}/submit")).status_code == 409
    assert (await act(admin, first, "reinstate", **REASON)).json()["status"] == "draft"
    assert (await owner.post(f"/api/v1/listings/{other}/submit")).status_code == 200


async def test_cannot_approve_beside_a_suspended_listing(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    property_id = await new_property(owner)
    waiting = await new_listing(owner, property_id)
    await owner.post(f"/api/v1/listings/{waiting}/submit")
    sale = {"transaction_type": "sale", "payment_frequency": "one_off"}
    other = await new_listing(owner, property_id, **sale)
    await act(admin, other, "suspend", **REASON)
    assert (await act(admin, waiting, "approve", version=1)).status_code == 409
    assert await public_status(api, waiting) == 404


async def test_a_draft_can_be_suspended_while_a_sibling_is_live(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    property_id = await new_property(owner)
    live = await new_listing(owner, property_id)
    await approve(api, live)
    draft = await new_listing(owner, property_id)
    assert (await act(admin, draft, "suspend", **REASON)).status_code == 200


async def test_closed_listings_are_left_alone(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    listing = await new_listing(owner, await new_property(owner))
    await approve(api, listing)
    await owner.post(f"/api/v1/listings/{listing}/close")
    for action in ("suspend", "reinstate"):
        assert (await act(admin, listing, action, **REASON)).status_code == 409
    assert (await act(admin, str(uuid.uuid4()), "suspend", **REASON)).status_code == 404


async def test_concurrent_decisions_apply_once(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    listing = await submitted(api, owner)
    responses = await asyncio.gather(
        *(act(admin, listing, "approve", version=1) for _ in range(3)),
        *(act(admin, listing, "reject", version=1, **REASON) for _ in range(3)),
    )
    assert sorted(r.status_code for r in responses) == [200] + [409] * 5
    logs = await admin.get(f"{ADMIN}/audit-logs", params={"entity_id": listing})
    assert len(logs.json()) == 1


async def test_every_decision_is_audited(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    listing = await submitted(api, owner)
    await act(admin, listing, "approve", version=1)
    await act(admin, listing, "suspend", **REASON)
    await act(admin, listing, "reinstate", **REASON)
    params = {"entity_type": "listing", "entity_id": listing}
    logs = (await admin.get(f"{ADMIN}/audit-logs", params=params)).json()
    assert [entry["action"] for entry in logs] == [
        "listing.reinstate",
        "listing.suspend",
        "listing.approve",
    ]
    me = (await admin.get("/api/v1/auth/me")).json()["user"]["id"]
    assert {entry["actor_id"] for entry in logs} == {me}
    assert logs[1]["before"] == {"status": "approved"} and logs[1]["reason"] == "Policy reason"


async def test_providers_and_seekers_cannot_moderate(api: Api) -> None:
    owner = await provider(api)
    listing = await submitted(api, owner)
    seeker = await api.user("seeker@example.com")
    agent = (await owner.get("/api/v1/agents/me")).json()["id"]
    for client in (owner, seeker):
        assert (await act(client, listing, "approve", version=1)).status_code == 403
        for path in ("listings", "reports", "audit-logs", "verifications?kind=identity"):
            assert (await client.get(f"{ADMIN}/{path}")).status_code == 403
        url = f"{ADMIN}/verifications/identity/{agent}/suspend"
        assert (await client.post(url, json=REASON)).status_code == 403
        assert (await client.get(f"{ADMIN}/agents/{agent}/documents")).status_code == 403


async def test_reports(api: Api) -> None:
    owner, admin = await provider(api), await api.admin()
    listing = await submitted(api, owner)
    seeker = await api.user("seeker@example.com")
    url = f"/api/v1/public/listings/{listing}/reports"
    report = {"reason": "fraud", "details": "Asked for money before a viewing"}
    assert (await seeker.post(url, json=report)).status_code == 404  # not public
    await act(admin, listing, "approve", version=1)
    assert (await api.client().post(url, json=report)).status_code == 401
    assert (await owner.post(url, json=report)).status_code == 409  # own listing
    assert (await seeker.post(url, json={"reason": "boring"})).status_code == 422
    created = await seeker.post(url, json=report)
    assert created.status_code == 201
    assert (await seeker.post(url, json=report)).status_code == 409
    [item] = (await admin.get(f"{ADMIN}/reports")).json()
    assert item["details"] == report["details"]
    close = f"{ADMIN}/reports/{item['id']}"
    assert (await admin.post(f"{close}/dismiss", json=REASON)).json()["status"] == "dismissed"
    assert (await admin.post(f"{close}/resolve", json=REASON)).status_code == 409
    assert await public_status(api, listing) == 200  # closing a report does not act by itself
    assert (await seeker.post(url, json=report)).status_code == 201  # a new incident


async def test_reports_are_rate_limited(api_settings: dict[str, Any]) -> None:
    async with running_api(make_settings(**api_settings, report_rate_limit_per_user=1)) as api:
        owner = await provider(api)
        listing = await new_listing(owner, await new_property(owner))
        await approve(api, listing)
        seeker = await api.user("seeker@example.com")
        url = f"/api/v1/public/listings/{listing}/reports"
        assert (await seeker.post(url, json={"reason": "other"})).status_code == 201
        assert (await seeker.post(url, json={"reason": "other"})).status_code == 429


async def test_an_approval_cannot_overwrite_a_concurrent_suspension(api: Api) -> None:
    owner, _ = await provider(api), await api.admin()
    listing = uuid.UUID(await submitted(api, owner))

    async with api.db() as suspending, api.db() as approving:
        admin = (await approving.scalars(select(User).where(User.role == "admin"))).one()
        # A suspension that has written but not yet committed.
        await suspending.execute(
            update(Listing).where(Listing.id == listing).values(status="suspended")
        )
        attempt = asyncio.create_task(moderation.approve(approving, admin, listing, 1, None, 90))
        await asyncio.sleep(0.5)
        assert not attempt.done()  # waiting for the suspension
        await suspending.commit()
        with pytest.raises(Conflict):
            await attempt
    assert (await read(owner, str(listing)))["status"] == "suspended"
