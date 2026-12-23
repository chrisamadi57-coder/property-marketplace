import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from app.cli import CommandError, run_storage
from app.core.errors import Conflict, ServiceUnavailable
from app.modules.media.models import PropertyImage
from app.modules.media.processing import process_image
from app.modules.media.storage import ObjectStorage
from app.modules.properties import service as properties
from app.modules.users.models import User
from tests.conftest import closed_port, make_settings
from tests.integration.conftest import (
    Api,
    bucket_keys,
    documents_bucket,
    running_api,
    s3_client,
)
from tests.integration.listing_helpers import (
    approve,
    new_listing,
    new_property,
    picture,
    provider,
    upload,
)


async def test_upload_serve_and_delete(media_api: Api, storage_settings: dict[str, Any]) -> None:
    owner = await provider(media_api)
    property_id = await new_property(owner)
    response = await upload(owner, property_id, picture("PNG"), "../../etc/passwd.png")
    assert response.status_code == 201, response.text
    image = response.json()
    keys = bucket_keys(storage_settings)
    assert len(keys) == 2 and all(k.startswith(f"properties/{property_id}/") for k in keys)
    assert not any("passwd" in k for k in keys)

    async with httpx.AsyncClient() as web:
        served = await web.get(image["url"])
        assert served.status_code == 200 and served.content.startswith(b"\xff\xd8\xff")
        assert served.headers["content-type"] == "image/jpeg"
        assert (await web.get(image["thumbnail_url"])).status_code == 200
        # The bucket is private: no signature or an altered one gets nothing.
        assert (await web.get(image["url"].split("?")[0])).status_code == 403
        assert (await web.get(image["url"][:-4] + "0000")).status_code == 403

    url = f"/api/v1/properties/{property_id}/images/{image['id']}"
    assert (await owner.delete(url)).status_code == 204
    assert bucket_keys(storage_settings) == []
    assert (await owner.get(f"/api/v1/properties/{property_id}")).json()["images"] == []
    assert (await owner.delete(url)).status_code == 404


async def test_rejected_files_store_nothing(
    media_api: Api, storage_settings: dict[str, Any]
) -> None:
    owner = await provider(media_api)
    property_id = await new_property(owner)
    url = f"/api/v1/properties/{property_id}/images"
    assert (await upload(owner, property_id, b"MZ executable", "a.jpg")).status_code == 422
    assert (await upload(owner, property_id, picture(), "a.exe")).status_code == 422
    assert (await owner.post(url, files={"wrong": ("a.jpg", picture())})).status_code in (400, 422)
    two = [("file", ("a.jpg", picture())), ("file", ("b.jpg", picture()))]
    assert (await owner.post(url, files=two)).status_code == 400
    assert (await owner.post(url, data={"file": "text"})).status_code in (400, 422)
    assert bucket_keys(storage_settings) == []


async def test_size_limits(api_settings: dict[str, Any], storage_settings: dict[str, Any]) -> None:
    settings = make_settings(**api_settings, **storage_settings, max_upload_bytes=2048)
    async with running_api(settings) as api:
        owner = await provider(api)
        property_id = await new_property(owner)
        url = f"/api/v1/properties/{property_id}/images"
        assert (await upload(owner, property_id, b"\xff\xd8\xff" + b"0" * 4000)).status_code == 413
        assert (await upload(owner, property_id, b"0" * 100_000)).status_code == 413

        async def endless() -> Any:  # chunked: no Content-Length to check
            yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\n\r\n'
            for _ in range(100):
                yield b"0" * 1024

        response = await owner.post(
            url, content=endless(), headers={"content-type": "multipart/form-data; boundary=x"}
        )
        assert response.status_code == 413
        assert bucket_keys(storage_settings) == []


async def test_only_the_owner_can_change_pictures(
    media_api: Api, storage_settings: dict[str, Any]
) -> None:
    owner = await provider(media_api)
    other = await provider(media_api, "other@example.com")
    mine, theirs = await new_property(owner), await new_property(other)
    image = (await upload(owner, mine, picture())).json()["id"]

    assert (await upload(other, mine, picture())).status_code == 404
    assert (await other.delete(f"/api/v1/properties/{mine}/images/{image}")).status_code == 404
    # Own property in the path, somebody else's image.
    assert (await other.delete(f"/api/v1/properties/{theirs}/images/{image}")).status_code == 404
    response = await other.put(f"/api/v1/properties/{theirs}/images/order", json=[image])
    assert response.status_code == 409
    seeker = await media_api.user("seeker@example.com")
    assert (await upload(seeker, mine, picture())).status_code == 403
    assert (await upload(media_api.client(), mine, picture())).status_code == 401
    assert len(bucket_keys(storage_settings)) == 2


async def test_order_review_and_public_view(media_api: Api) -> None:
    owner = await provider(media_api)
    property_id = await new_property(owner)
    listing = await new_listing(owner, property_id)
    first = (await upload(owner, property_id, picture())).json()["id"]
    await approve(media_api, listing)
    second = (await upload(owner, property_id, picture())).json()["id"]
    assert (await owner.get(f"/api/v1/listings/{listing}")).json()["status"] == "pending_review"

    order = f"/api/v1/properties/{property_id}/images/order"
    for bad in ([first], [first, first], [first, str(uuid.uuid4())]):
        assert (await owner.put(order, json=bad)).status_code == 409
    assert (await owner.put(order, json=[second, first])).status_code == 204
    await approve(media_api, listing)
    public = (await media_api.client().get(f"/api/v1/public/listings/{listing}")).json()
    assert [i["id"] for i in public["images"]] == [second, first]


async def test_limit_holds_under_concurrency(
    api_settings: dict[str, Any], storage_settings: dict[str, Any]
) -> None:
    settings = make_settings(**api_settings, **storage_settings, max_images_per_property=3)
    async with running_api(settings) as api:
        owner = await provider(api)
        property_id = await new_property(owner)
        responses = await asyncio.gather(*(upload(owner, property_id, picture()) for _ in range(8)))
        assert sorted(r.status_code for r in responses) == [201] * 3 + [409] * 5
        assert len(bucket_keys(storage_settings)) == 6


async def test_upload_rate_limit(
    api_settings: dict[str, Any], storage_settings: dict[str, Any]
) -> None:
    settings = make_settings(**api_settings, **storage_settings, upload_rate_limit_per_user=2)
    async with running_api(settings) as api:
        owner = await provider(api)
        property_id = await new_property(owner)
        codes = [(await upload(owner, property_id, picture())).status_code for _ in range(3)]
        assert codes == [201, 201, 429]


async def test_storage_failure_leaves_no_picture_and_can_be_cleaned_up(
    media_api: Api, storage_settings: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await provider(media_api)
    property_id = await new_property(owner)
    listing = await new_listing(owner, property_id)
    await approve(media_api, listing)
    real_put, real_delete = ObjectStorage.put, ObjectStorage.delete
    calls = 0

    async def put_then_fail(self: ObjectStorage, key: str, data: bytes, kind: str) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:  # the thumbnail
            raise ServiceUnavailable
        await real_put(self, key, data, kind)

    async def delete_fails(self: ObjectStorage, key: str) -> None:
        raise ServiceUnavailable

    monkeypatch.setattr(ObjectStorage, "put", put_then_fail)
    monkeypatch.setattr(ObjectStorage, "delete", delete_fails)
    assert (await upload(owner, property_id, picture())).status_code == 503
    assert (await owner.get(f"/api/v1/properties/{property_id}")).json()["images"] == []
    assert (await owner.get(f"/api/v1/listings/{listing}")).json()["status"] == "approved"
    assert len(bucket_keys(storage_settings)) == 1  # orphan, still tracked

    monkeypatch.setattr(ObjectStorage, "delete", real_delete)
    async with media_api.db() as db:
        await run_storage("purge-media", db, media_api.app.state.settings)
        row = (await db.scalars(select(PropertyImage))).one()
        assert row.purged_at is not None
    assert bucket_keys(storage_settings) == []


async def test_without_storage_uploads_are_unavailable(api: Api) -> None:
    owner = await provider(api)
    property_id = await new_property(owner)
    assert (await upload(owner, property_id, picture())).status_code == 503


async def test_init_storage_and_abandoned_uploads(
    api_settings: dict[str, Any], storage_settings: dict[str, Any]
) -> None:
    fresh = storage_settings | {"storage_bucket": f"{storage_settings['storage_bucket']}-new"}
    settings = make_settings(**api_settings, **fresh)
    async with running_api(settings) as api:
        async with api.db() as db:
            await run_storage("init-storage", db, settings)
            await run_storage("init-storage", db, settings)  # safe to repeat
        owner = await provider(api)
        property_id = await new_property(owner)
        assert (await upload(owner, property_id, picture())).status_code == 201

        async def counts() -> str:
            async with api.db() as db:
                await run_storage("purge-media", db, settings)
            return ",".join(bucket_keys(fresh))

        assert await counts() != ""  # a finished upload is kept
        async with api.db() as db:  # as if the process died during an upload
            await db.execute(
                update(PropertyImage).values(
                    ready=False, created_at=datetime.now(UTC) - timedelta(minutes=30)
                )
            )
            await db.commit()
        assert await counts() != ""  # might still be uploading
        async with api.db() as db:
            await db.execute(
                update(PropertyImage).values(created_at=datetime.now(UTC) - timedelta(hours=2))
            )
            await db.commit()
        assert await counts() == ""
        for bucket in (fresh["storage_bucket"], documents_bucket(fresh)):
            s3_client(fresh).delete_bucket(Bucket=bucket)


async def test_unreachable_or_refusing_storage_is_reported(
    api_settings: dict[str, Any], storage_settings: dict[str, Any]
) -> None:
    for broken in (
        {"storage_endpoint": f"http://127.0.0.1:{closed_port()}"},
        {"storage_secret_key": "wrong-secret"},
    ):
        settings = make_settings(**api_settings, **(storage_settings | broken))
        async with running_api(settings) as api:
            async with api.db() as db:
                with pytest.raises(CommandError) as error:
                    await run_storage("init-storage", db, settings)
            assert "wrong-secret" not in str(error.value)
    async with running_api(make_settings(**api_settings)) as api, api.db() as db:
        with pytest.raises(CommandError, match="STORAGE_ENDPOINT"):
            await run_storage("init-storage", db, make_settings(**api_settings))


async def test_presigned_links_use_the_public_address() -> None:
    storage = ObjectStorage.from_settings(
        make_settings(
            storage_endpoint="http://storage:8333",
            storage_public_endpoint="https://media.example.com",
            storage_access_key="k",
            storage_secret_key="s",
            storage_bucket="b",
        )
    )
    assert storage is not None
    assert storage.url("x.jpg").startswith("https://media.example.com/b/x.jpg?")


async def test_limit_holds_when_uploads_really_overlap(media_api: Api) -> None:
    """Bypasses the decoding queue, which would otherwise stagger the requests."""
    owner = await provider(media_api)
    property_id = uuid.UUID(await new_property(owner))
    storage = media_api.app.state.storage
    processed = process_image(picture(), "a.jpg", 1_000_000)

    async def attempt() -> bool:
        async with media_api.db() as db:
            user = (await db.scalars(select(User).where(User.email == "owner@example.com"))).one()
            try:
                await properties.add_image(db, storage, user, property_id, processed, 2)
            except Conflict:
                return False
            return True

    assert sorted(await asyncio.gather(*(attempt() for _ in range(8)))) == [False] * 6 + [True] * 2


async def test_failed_upload_removes_what_was_stored(
    media_api: Api, storage_settings: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await provider(media_api)
    property_id = await new_property(owner)
    real_put = ObjectStorage.put

    async def fail_on_thumbnail(self: ObjectStorage, key: str, data: bytes, kind: str) -> None:
        if key.endswith("_thumb.jpg"):
            raise ServiceUnavailable
        await real_put(self, key, data, kind)

    monkeypatch.setattr(ObjectStorage, "put", fail_on_thumbnail)
    assert (await upload(owner, property_id, picture())).status_code == 503
    assert bucket_keys(storage_settings) == []
    async with media_api.db() as db:
        row = (await db.scalars(select(PropertyImage))).one()
        assert row.purged_at is not None and not row.ready
