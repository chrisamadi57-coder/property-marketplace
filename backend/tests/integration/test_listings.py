import asyncio
from datetime import timedelta

from tests.integration.conftest import Api
from tests.integration.listing_helpers import (
    LISTING,
    approve,
    new_listing,
    new_property,
    provider,
    verify_identity,
)


async def _status(client, listing_id: str) -> str:  # type: ignore[no-untyped-def]
    return str((await client.get(f"/api/v1/listings/{listing_id}")).json()["status"])


async def test_lifecycle_from_draft_to_rented(api: Api) -> None:
    owner = await provider(api)
    listing = await new_listing(owner, await new_property(owner))
    url, public = f"/api/v1/listings/{listing}", f"/api/v1/public/listings/{listing}"

    assert await _status(owner, listing) == "draft"
    assert (await api.client().get(public)).status_code == 404
    assert (await owner.post(f"{url}/submit")).json()["status"] == "pending_review"
    assert (await api.client().get(public)).status_code == 404
    await approve(api, listing)
    assert (await api.client().get(public)).status_code == 200

    assert (await owner.post(f"{url}/pause")).json()["paused"] is True
    assert (await api.client().get(public)).status_code == 404
    assert (await owner.post(f"{url}/pause")).status_code == 409
    assert (await owner.post(f"{url}/resume")).json()["is_public"] is True

    assert (await owner.post(f"{url}/close")).json()["status"] == "rented"
    assert (await api.client().get(public)).status_code == 404
    assert (await owner.patch(url, json={"price": "1"})).status_code == 409
    assert (await owner.post(f"{url}/submit")).status_code == 409
    assert (await owner.delete(url)).status_code == 409


async def test_public_view_hides_private_details(api: Api) -> None:
    owner = await provider(api)
    listing = await new_listing(owner, await new_property(owner))
    await approve(api, listing)
    response = await api.client().get(f"/api/v1/public/listings/{listing}")
    body = response.json()
    assert (body["latitude"], body["longitude"]) == (6.448, 3.472)
    assert body["provider"] == {
        "name": "Test User",
        "type": "owner",
        "identity_verified": True,
        "business_verified": False,
    }
    assert body["property_inspected"] is False
    for secret in ("Secret Close", "street_address", "owner@example.com", "rejection_reason"):
        assert secret not in response.text


async def test_unverified_provider_cannot_publish(api: Api) -> None:
    owner = await api.user("owner@example.com", "owner")
    listing = await new_listing(owner, await new_property(owner))
    for status in ("unverified", "pending", "rejected", "suspended"):
        await verify_identity(api, "owner@example.com", status)
        assert (await owner.post(f"/api/v1/listings/{listing}/submit")).status_code == 403
    await approve(api, listing)  # even approved data stays hidden
    assert (await api.client().get(f"/api/v1/public/listings/{listing}")).status_code == 404


async def test_suspended_account_disappears_from_public(api: Api) -> None:
    owner = await provider(api)
    listing = await new_listing(owner, await new_property(owner))
    await approve(api, listing)
    admin = await api.admin()
    me = (await owner.get("/api/v1/auth/me")).json()["user"]
    response = await admin.post(
        f"/api/v1/admin/users/{me['id']}/suspend", json={"reason": "reported for fraud"}
    )
    assert response.status_code == 200, response.text
    assert (await api.client().get(f"/api/v1/public/listings/{listing}")).status_code == 404


async def test_expiry(api: Api) -> None:
    owner = await provider(api)
    property_id = await new_property(owner)
    old = await new_listing(owner, property_id)
    await approve(api, old, timedelta(seconds=-1))
    assert await _status(owner, old) == "expired"
    assert (await owner.get("/api/v1/listings?status=approved")).json() == []
    lapsed = (await owner.get("/api/v1/listings?status=expired")).json()
    assert [item["id"] for item in lapsed] == [old]
    assert (await api.client().get(f"/api/v1/public/listings/{old}")).status_code == 404
    assert (await owner.post(f"/api/v1/listings/{old}/pause")).status_code == 409
    # A lapsed listing does not block a new one.
    new = await new_listing(owner, property_id)
    assert (await owner.post(f"/api/v1/listings/{new}/submit")).status_code == 200
    assert (await owner.post(f"/api/v1/listings/{old}/submit")).status_code == 409


async def test_changes_send_an_approved_listing_back_to_review(api: Api) -> None:
    owner = await provider(api)
    property_id = await new_property(owner)
    listing = await new_listing(owner, property_id)
    url = f"/api/v1/listings/{listing}"

    for target, change in (
        (url, {"price": "4000000"}),
        (f"/api/v1/properties/{property_id}", {"bedrooms": 4}),
    ):
        await approve(api, listing)
        before = (await owner.get(url)).json()["version"]
        assert (await owner.patch(target, json=change)).status_code == 200
        after = (await owner.get(url)).json()
        assert (after["status"], after["version"]) == ("pending_review", before + 1)
        assert (await api.client().get(f"/api/v1/public/listings/{listing}")).status_code == 404

    await approve(api, listing)
    await owner.patch(url, json={"price": "4000000.00"})  # same value: nothing to review
    assert await _status(owner, listing) == "approved"


async def test_suspended_listing_freezes_listing_and_property(api: Api) -> None:
    from sqlalchemy import update

    from app.modules.listings.models import Listing

    owner = await provider(api)
    property_id = await new_property(owner)
    listing = await new_listing(owner, property_id)
    async with api.db() as db:
        await db.execute(update(Listing).values(status="suspended"))
        await db.commit()
    url = f"/api/v1/listings/{listing}"
    assert (await owner.patch(url, json={"price": "1"})).status_code == 409
    assert (await owner.post(f"{url}/withdraw")).status_code == 409
    assert (await owner.delete(url)).status_code == 409
    response = await owner.patch(f"/api/v1/properties/{property_id}", json={"bedrooms": 4})
    assert response.status_code == 409
    assert (await owner.get(f"/api/v1/properties/{property_id}")).json()["bedrooms"] == 2


async def test_input_rules(api: Api) -> None:
    owner = await provider(api)
    property_id = await new_property(owner)
    for changes in (
        {"price": "0"},
        {"price": "1.001"},
        {"currency": "naira"},
        {"payment_frequency": "one_off"},
        {"transaction_type": "sale"},
        {"status": "approved"},
        {"authority_status": "verified"},
        {"title": "x"},
    ):
        body = LISTING | {"property_id": property_id} | changes
        assert (await owner.post("/api/v1/listings", json=body)).status_code == 422, changes
    listing = await new_listing(owner, property_id)
    url = f"/api/v1/listings/{listing}"
    assert (await owner.patch(url, json={"status": "approved"})).status_code == 422
    assert (await owner.patch(url, json={"transaction_type": "sale"})).status_code == 422
    assert (await owner.patch(url, json={"price": None})).status_code == 422


async def test_ownership(api: Api) -> None:
    owner = await provider(api)
    other = await provider(api, "other@example.com")
    property_id = await new_property(owner)
    listing = await new_listing(owner, property_id)
    url = f"/api/v1/listings/{listing}"

    response = await other.post("/api/v1/listings", json=LISTING | {"property_id": property_id})
    assert response.status_code == 404
    assert (await other.get(url)).status_code == 404
    assert (await other.patch(url, json={"price": "1"})).status_code == 404
    assert (await other.delete(url)).status_code == 404
    for action in ("submit", "withdraw", "pause", "resume", "close"):
        assert (await other.post(f"{url}/{action}")).status_code == 404, action
    assert (await other.get("/api/v1/listings")).json() == []
    admin = await api.admin()
    assert (await admin.get(url)).status_code == 200
    assert (await admin.post(f"{url}/submit")).status_code == 403


async def test_history_filtering_and_delete(api: Api) -> None:
    owner = await provider(api)
    property_id = await new_property(owner)
    first = await new_listing(owner, property_id)
    await approve(api, first)
    await owner.post(f"/api/v1/listings/{first}/close")
    second = await new_listing(owner, property_id)
    assert len((await owner.get("/api/v1/listings")).json()) == 2
    drafts = (await owner.get("/api/v1/listings?status=draft")).json()
    assert [item["id"] for item in drafts] == [second]
    assert (await owner.delete(f"/api/v1/listings/{second}")).status_code == 204
    await approve(api, first)
    await owner.post(f"/api/v1/listings/{first}/withdraw")
    assert (await owner.delete(f"/api/v1/listings/{first}")).status_code == 409  # was published


async def test_concurrent_submissions_leave_one_open_listing(api: Api) -> None:
    owner = await provider(api)
    property_id = await new_property(owner)
    ids = [await new_listing(owner, property_id) for _ in range(5)]
    responses = await asyncio.gather(*(owner.post(f"/api/v1/listings/{i}/submit") for i in ids))
    assert sorted(r.status_code for r in responses) == [200, 409, 409, 409, 409]
