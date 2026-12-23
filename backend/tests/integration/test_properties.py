from sqlalchemy import func, select, text

from app.modules.locations.models import Location
from tests.integration.conftest import Api
from tests.integration.listing_helpers import PROPERTY, new_listing, new_property, provider


async def test_create_and_read(api: Api) -> None:
    owner = await provider(api)
    property_id = await new_property(owner)
    body = (await owner.get(f"/api/v1/properties/{property_id}")).json()
    assert body["amenities"] == ["24h_power", "borehole"]
    assert body["street_address"] == "12 Secret Close" and body["images"] == []
    assert [p["id"] for p in (await owner.get("/api/v1/properties")).json()] == [property_id]


async def test_database_derives_the_map_point(api: Api) -> None:
    await new_property(await provider(api))
    async with api.db() as db:
        metres = await db.scalar(
            text(
                "SELECT ST_Distance(geo, ST_MakePoint(3.472345, 6.447812)::geography) "
                "FROM properties"
            )
        )
    assert metres is not None and metres < 1


async def test_locations_are_shared_regardless_of_spelling_case(api: Api) -> None:
    owner = await provider(api)
    await new_property(owner)
    await new_property(
        owner,
        location={
            "state": "LAGOS",
            "lga": "eti-osa",
            "city": " Lekki ",
            "neighbourhood": "phase 1",
        },
    )
    async with api.db() as db:
        assert await db.scalar(select(func.count()).select_from(Location)) == 1


async def test_invalid_input(api: Api) -> None:
    owner = await provider(api)
    for changes in (
        {"category": "castle"},
        {"latitude": 91},
        {"latitude": None},
        {"bedrooms": -1},
        {"category": "land"},
        {"amenities": ["<script>"]},
        {"location": {"state": "Lagos", "lga": "a|b", "city": "Ikeja"}},
        {"created_by": "someone-else"},
    ):
        response = await owner.post("/api/v1/properties", json=PROPERTY | changes)
        assert response.status_code == 422, changes


async def test_partial_update_validates_the_result(api: Api) -> None:
    owner = await provider(api)
    property_id = await new_property(owner)
    url = f"/api/v1/properties/{property_id}"
    assert (await owner.patch(url, json={"bedrooms": 3})).json()["bedrooms"] == 3
    assert (await owner.patch(url, json={"latitude": None})).status_code == 422
    assert (await owner.patch(url, json={"category": "land"})).status_code == 422
    assert (await owner.patch(url, json={"deleted_at": None})).status_code == 422
    moved = await owner.patch(url, json={"location": PROPERTY["location"] | {"city": "Ajah"}})
    assert moved.json()["location"]["city"] == "Ajah"


async def test_only_providers_create_and_only_the_owner_touches(api: Api) -> None:
    owner = await provider(api)
    property_id = await new_property(owner)
    seeker = await api.user("seeker@example.com")
    other = await provider(api, "other@example.com")
    admin = await api.admin()
    url = f"/api/v1/properties/{property_id}"

    assert (await api.client().get(url)).status_code == 401
    assert (await seeker.post("/api/v1/properties", json=PROPERTY)).status_code == 403
    for intruder in (seeker, other):
        assert (await intruder.get(url)).status_code == 404
    assert (await other.patch(url, json={"bedrooms": 9})).status_code == 404
    assert (await other.delete(url)).status_code == 404
    assert (await other.get("/api/v1/properties")).json() == []
    assert (await admin.get(url)).status_code == 200
    assert (await admin.patch(url, json={"bedrooms": 9})).status_code == 403


async def test_writes_need_the_csrf_token(api: Api) -> None:
    owner = await provider(api)
    del owner.headers["X-CSRF-Token"]
    assert (await owner.post("/api/v1/properties", json=PROPERTY)).status_code == 403


async def test_remove(api: Api) -> None:
    owner = await provider(api)
    listed, unlisted = await new_property(owner), await new_property(owner)
    await new_listing(owner, listed)
    assert (await owner.delete(f"/api/v1/properties/{listed}")).status_code == 409
    assert (await owner.delete(f"/api/v1/properties/{unlisted}")).status_code == 204
    assert (await owner.get(f"/api/v1/properties/{unlisted}")).status_code == 404
    assert [p["id"] for p in (await owner.get("/api/v1/properties")).json()] == [listed]


async def test_oversized_json_is_refused(api: Api) -> None:
    owner = await provider(api)
    response = await owner.post("/api/v1/properties", content=b"x" * 200_000)
    assert response.status_code == 413
