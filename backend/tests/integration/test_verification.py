import asyncio
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from app.cli import run_storage
from app.core.errors import Conflict, ServiceUnavailable
from app.modules.agents.documents_models import AgentDocument
from app.modules.agents.models import Agent
from app.modules.agents.verification import Kind, Step
from app.modules.audit_logs.models import AuditLog
from app.modules.media.storage import ObjectStorage
from app.modules.moderation import service as moderation
from app.modules.users.models import User
from tests.integration.conftest import Api, bucket_keys, documents_bucket
from tests.integration.listing_helpers import (
    approve,
    new_listing,
    new_property,
    picture,
)

PDF = b"%PDF-1.7\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"
BASE = "/api/v1/verification"
ADMIN = "/api/v1/admin"


async def add_document(
    client: httpx.AsyncClient,
    kind: str = "identity",
    listing_id: str | None = None,
    data: bytes = PDF,
    name: str = "id.pdf",
) -> httpx.Response:
    params = {"kind": kind} | ({"listing_id": listing_id} if listing_id else {})
    return await client.post(f"{BASE}/documents", params=params, files={"file": (name, data)})


async def queue(admin: httpx.AsyncClient, kind: str) -> list[dict[str, Any]]:
    response = await admin.get(f"{ADMIN}/verifications", params={"kind": kind})
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()
    return items


async def decide(
    admin: httpx.AsyncClient, item: dict[str, Any], decision: str, **body: Any
) -> httpx.Response:
    body.setdefault("document_ids", [d["id"] for d in item["documents"]])
    return await admin.post(
        f"{ADMIN}/verifications/{item['kind']}/{item['subject_id']}/{decision}", json=body
    )


async def statuses(client: httpx.AsyncClient) -> tuple[str, str]:
    body = (await client.get("/api/v1/agents/me")).json()
    return body["identity_status"], body["business_status"]


async def verified_owner(api: Api, email: str = "owner@example.com") -> httpx.AsyncClient:
    """Verified through the real workflow."""
    owner = await api.user(email, "owner")
    assert (await add_document(owner)).status_code == 201
    assert (await owner.post(f"{BASE}/identity/submit")).status_code == 200
    admin = await api.admin(f"admin-{email}")
    item = next(i for i in await queue(admin, "identity"))
    assert (await decide(admin, item, "verify")).status_code == 200
    return owner


async def test_identity_from_upload_to_verified(
    media_api: Api, storage_settings: dict[str, Any]
) -> None:
    owner = await media_api.user("owner@example.com", "owner")
    assert (await owner.post(f"{BASE}/identity/submit")).status_code == 409  # nothing to review
    uploaded = await add_document(owner)
    assert uploaded.status_code == 201, uploaded.text
    assert "storage_key" not in uploaded.text
    # Evidence is kept in its own bucket, not with the photographs.
    assert bucket_keys(storage_settings) == []
    assert len(bucket_keys(storage_settings, documents_bucket(storage_settings))) == 1

    assert (await owner.post(f"{BASE}/identity/submit")).json()["status"] == "pending"
    assert (await add_document(owner)).status_code == 409  # frozen while under review
    async with media_api.db() as db:  # refused before anything was recorded or stored
        assert len((await db.scalars(select(AgentDocument))).all()) == 1
    url = f"{BASE}/documents/{uploaded.json()['id']}"
    assert (await owner.delete(url)).status_code == 409

    admin = await media_api.admin()
    [item] = await queue(admin, "identity")
    assert (await decide(admin, item, "verify", document_ids=[])).status_code == 409
    assert (await statuses(owner))[0] == "pending"
    assert (await decide(admin, item, "verify")).json()["status"] == "verified"
    assert await statuses(owner) == ("verified", "unverified")
    assert await queue(admin, "identity") == []
    assert (await decide(admin, item, "verify")).status_code == 409
    [document] = (await owner.get(f"{BASE}/documents")).json()
    assert document["status"] == "accepted" and document["reviewed_at"]
    assert (await owner.delete(url)).status_code == 409  # kept as evidence


async def test_rejection_needs_a_reason_and_can_be_retried(media_api: Api) -> None:
    owner = await media_api.user("owner@example.com", "owner")
    await add_document(owner)
    await owner.post(f"{BASE}/identity/submit")
    admin = await media_api.admin()
    [item] = await queue(admin, "identity")
    assert (await decide(admin, item, "reject")).status_code == 422
    assert (await decide(admin, item, "reject", reason="Unreadable")).status_code == 200
    [document] = (await owner.get(f"{BASE}/documents")).json()
    assert (document["status"], document["review_note"]) == ("rejected", "Unreadable")
    assert (await owner.post(f"{BASE}/identity/submit")).status_code == 409  # needs a new file
    await add_document(owner)
    assert (await owner.post(f"{BASE}/identity/submit")).status_code == 200


async def test_withdraw_and_swap_invalidates_the_administrators_view(media_api: Api) -> None:
    owner = await media_api.user("owner@example.com", "owner")
    first = (await add_document(owner)).json()["id"]
    await owner.post(f"{BASE}/identity/submit")
    admin = await media_api.admin()
    [seen] = await queue(admin, "identity")
    await owner.post(f"{BASE}/identity/withdraw")
    assert (await owner.delete(f"{BASE}/documents/{first}")).status_code == 204
    await add_document(owner)
    await owner.post(f"{BASE}/identity/submit")
    assert (await decide(admin, seen, "verify")).status_code == 409
    assert (await statuses(owner))[0] == "pending"


async def test_suspending_identity_hides_listings(media_api: Api) -> None:
    owner = await verified_owner(media_api)
    listing = await new_listing(owner, await new_property(owner))
    await approve(media_api, listing)
    public = f"/api/v1/public/listings/{listing}"
    assert (await media_api.client().get(public)).status_code == 200
    admin = await media_api.admin("second@example.com")
    agent = (await owner.get("/api/v1/agents/me")).json()["id"]
    item = {"kind": "identity", "subject_id": agent, "documents": []}
    assert (await decide(admin, item, "suspend")).status_code == 422
    assert (await decide(admin, item, "suspend", reason="Forged ID")).status_code == 200
    assert (await media_api.client().get(public)).status_code == 404
    assert (await add_document(owner)).status_code == 409
    assert (await owner.post(f"{BASE}/identity/submit")).status_code == 409
    assert (await decide(admin, item, "reinstate", reason="Appeal")).json()["status"] == (
        "unverified"
    )
    assert (await media_api.client().get(public)).status_code == 404  # must be checked again


async def test_business_verification_is_tied_to_the_name(media_api: Api) -> None:
    owner = await media_api.user("agent@example.com", "agent")
    await add_document(owner, "business")
    assert (await owner.post(f"{BASE}/business/submit")).status_code == 409  # no name yet
    agent = (await owner.get("/api/v1/agents/me")).json()["id"]
    profile = f"/api/v1/agents/{agent}"
    await owner.patch(profile, json={"business_name": "Acme Homes"})
    assert (await owner.post(f"{BASE}/business/submit")).status_code == 200
    assert (await owner.patch(profile, json={"business_name": "Other"})).status_code == 409
    admin = await media_api.admin()
    [item] = await queue(admin, "business")
    assert item["business_name"] == "Acme Homes"
    await decide(admin, item, "verify")
    assert await statuses(owner) == ("unverified", "verified")  # separate from identity
    await owner.patch(profile, json={"business_name": "Acme Homes"})
    assert (await statuses(owner))[1] == "verified"
    await owner.patch(profile, json={"business_name": "Famous Bank Estates"})
    assert (await statuses(owner))[1] == "unverified"


async def test_listing_authority(media_api: Api) -> None:
    owner = await verified_owner(media_api)
    property_id = await new_property(owner)
    listing = await new_listing(owner, property_id)
    admin = await media_api.admin("second@example.com")
    query = f"?listing_id={listing}"

    async def verify_authority() -> None:
        assert (await add_document(owner, "listing_authority", listing)).status_code == 201
        response = await owner.post(f"{BASE}/listing_authority/submit{query}")
        assert response.status_code == 200, response.text
        [item] = await queue(admin, "listing_authority")
        assert item["subject_id"] == listing
        assert (await decide(admin, item, "verify")).status_code == 200

    async def authority() -> str:
        return str((await owner.get(f"/api/v1/listings/{listing}")).json()["authority_status"])

    assert (await add_document(owner, "listing_authority")).status_code == 422
    assert (await add_document(owner, "identity", listing)).status_code == 422
    await verify_authority()
    await approve(media_api, listing)
    body = (await media_api.client().get(f"/api/v1/public/listings/{listing}")).json()
    assert body["listing_authority_verified"] is True
    assert body["property_inspected"] is False
    assert body["provider"]["business_verified"] is False

    url = f"/api/v1/properties/{property_id}"
    await owner.patch(url, json={"bedrooms": 5})  # same property
    assert await authority() == "verified"
    await owner.patch(url, json={"street_address": "1 Somewhere Else"})
    assert await authority() == "unverified"
    await verify_authority()
    await owner.patch(
        f"/api/v1/listings/{listing}",
        json={"transaction_type": "sale", "payment_frequency": "one_off"},
    )
    assert await authority() == "unverified"


async def test_deleting_a_draft_removes_unreviewed_evidence(
    media_api: Api, storage_settings: dict[str, Any]
) -> None:
    owner = await media_api.user("owner@example.com", "owner")
    listing = await new_listing(owner, await new_property(owner))
    await add_document(owner, "listing_authority", listing)
    assert (await owner.delete(f"/api/v1/listings/{listing}")).status_code == 204
    assert (await owner.get(f"{BASE}/documents")).json() == []
    async with media_api.db() as db:
        await run_storage("purge-media", db, media_api.app.state.settings)
    assert bucket_keys(storage_settings, documents_bucket(storage_settings)) == []


async def test_documents_are_private(media_api: Api, storage_settings: dict[str, Any]) -> None:
    owner = await media_api.user("owner@example.com", "owner")
    other = await media_api.user("other@example.com", "owner")
    seeker = await media_api.user("seeker@example.com")
    listing = await new_listing(owner, await new_property(owner))
    document = (await add_document(owner)).json()["id"]
    content = f"{BASE}/documents/{document}/content"

    response = await owner.get(content)
    assert response.content == PDF
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    for intruder in (other, seeker):
        assert (await intruder.get(content)).status_code == 404
    assert (await media_api.client().get(content)).status_code == 401
    assert (await other.delete(f"{BASE}/documents/{document}")).status_code == 404
    assert (await other.get(f"{BASE}/documents")).json() == []
    assert (await add_document(other, "listing_authority", listing)).status_code == 404
    response = await other.post(f"{BASE}/listing_authority/submit?listing_id={listing}")
    assert response.status_code == 404
    assert (await add_document(seeker)).status_code == 403
    [key] = bucket_keys(storage_settings, documents_bucket(storage_settings))
    async with httpx.AsyncClient() as web:
        endpoint = storage_settings["storage_endpoint"]
        direct = await web.get(f"{endpoint}/{documents_bucket(storage_settings)}/{key}")
        assert direct.status_code == 403

    admin = await media_api.admin()
    assert (await admin.get(content)).status_code == 200
    async with media_api.db() as db:
        views = (await db.scalars(select(AuditLog).where(AuditLog.action == "document.view"))).all()
    assert [str(v.entity_id) for v in views] == [document]  # only the administrator's look


@pytest.mark.parametrize(
    ("data", "name"),
    [
        (b"<html><script>x</script>", "a.pdf"),
        (b"%PDF-1.7 truncated", "a.pdf"),
        (picture(), "a.pdf"),
        (PDF, "a.jpg"),
        (PDF, "a.exe"),
        (picture("WEBP"), "a.webp"),
    ],
)
async def test_bad_documents_are_refused(
    media_api: Api, storage_settings: dict[str, Any], data: bytes, name: str
) -> None:
    owner = await media_api.user("owner@example.com", "owner")
    assert (await add_document(owner, data=data, name=name)).status_code == 422
    assert bucket_keys(storage_settings, documents_bucket(storage_settings)) == []


async def test_picture_documents_are_reencoded(media_api: Api) -> None:
    owner = await media_api.user("owner@example.com", "owner")
    data = picture("PNG") + b"<?php evil() ?>"
    body = (await add_document(owner, data=data, name="id.png")).json()
    assert body["mime"] == "image/jpeg"
    content = (await owner.get(f"{BASE}/documents/{body['id']}/content")).content
    assert content.startswith(b"\xff\xd8\xff") and b"evil" not in content


async def test_failed_document_upload_leaves_nothing(
    media_api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await media_api.user("owner@example.com", "owner")

    async def broken(self: ObjectStorage, key: str, data: bytes, kind: str) -> None:
        raise ServiceUnavailable

    monkeypatch.setattr(ObjectStorage, "put", broken)
    assert (await add_document(owner)).status_code == 503
    assert (await owner.get(f"{BASE}/documents")).json() == []
    async with media_api.db() as db:
        row = (await db.scalars(select(AgentDocument))).one()
        assert not row.ready and row.deleted_at is not None
        assert row.purged_at is not None  # cleaned up at once, not left for later
    assert (await owner.post(f"{BASE}/identity/submit")).status_code == 409


async def test_concurrent_decisions_apply_once(media_api: Api) -> None:
    owner = await media_api.user("owner@example.com", "owner")
    await add_document(owner)
    await owner.post(f"{BASE}/identity/submit")
    admin = await media_api.admin()
    [item] = await queue(admin, "identity")
    responses = await asyncio.gather(
        *(decide(admin, item, "verify") for _ in range(3)),
        *(decide(admin, item, "reject", reason="No good") for _ in range(3)),
    )
    assert sorted(r.status_code for r in responses) == [200] + [409] * 5
    async with media_api.db() as db:
        rows = await db.scalars(select(AuditLog).where(AuditLog.entity_type == "agent"))
        assert len(rows.all()) == 1


async def decide_together(api: Api, *steps: Step) -> tuple[list[bool], str]:
    """Separate sessions started together, without the request stack staggering them."""
    owner = await api.user("owner@example.com", "owner")
    document = uuid.UUID((await add_document(owner)).json()["id"])
    await owner.post(f"{BASE}/identity/submit")
    agent = uuid.UUID((await owner.get("/api/v1/agents/me")).json()["id"])
    await api.admin()
    barrier = asyncio.Barrier(len(steps))

    async def attempt(step: Step) -> bool:
        async with api.db() as db:
            admin = (await db.scalars(select(User).where(User.role == "admin"))).one()
            await barrier.wait()  # every session already holds a connection
            try:
                await moderation.decide_verification(
                    db, admin, Kind.IDENTITY, agent, step, "Checked", [document]
                )
            except Conflict:
                return False
            return True

    results = await asyncio.gather(*(attempt(step) for step in steps))
    return results, (await statuses(owner))[0]


async def test_opposite_decisions_that_really_overlap_apply_once(media_api: Api) -> None:
    results, _ = await decide_together(
        media_api, Step.VERIFY, Step.REJECT, Step.VERIFY, Step.REJECT
    )
    assert sum(results) == 1


async def test_a_verification_cannot_overwrite_a_concurrent_suspension(media_api: Api) -> None:
    owner = await media_api.user("owner@example.com", "owner")
    document = uuid.UUID((await add_document(owner)).json()["id"])
    await owner.post(f"{BASE}/identity/submit")
    agent = uuid.UUID((await owner.get("/api/v1/agents/me")).json()["id"])
    await media_api.admin()

    async with media_api.db() as suspending, media_api.db() as verifying:
        admin = (await verifying.scalars(select(User).where(User.role == "admin"))).one()
        # A suspension that has written but not yet committed.
        await suspending.execute(
            update(Agent).where(Agent.id == agent).values(identity_status="suspended")
        )
        attempt = asyncio.create_task(
            moderation.decide_verification(
                verifying, admin, Kind.IDENTITY, agent, Step.VERIFY, None, [document]
            )
        )
        await asyncio.sleep(0.5)
        assert not attempt.done()  # waiting for the suspension
        await suspending.commit()
        with pytest.raises(Conflict):
            await attempt
    assert (await statuses(owner))[0] == "suspended"


async def test_unknown_subjects(api: Api) -> None:
    admin = await api.admin()
    for kind in ("identity", "business", "listing_authority"):
        item: dict[str, Any] = {"kind": kind, "subject_id": str(uuid.uuid4()), "documents": []}
        assert (await decide(admin, item, "suspend", reason="Testing")).status_code == 404
