import itertools
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from app.modules.agents.models import Agent
from app.modules.listings.models import Listing
from app.modules.listings.service import is_public, public_conditions
from app.modules.properties.models import Property
from app.modules.users.models import User
from tests.conftest import make_settings
from tests.integration.conftest import Api, running_api
from tests.integration.listing_helpers import (
    PROPERTY,
    approve,
    new_listing,
    new_property,
    picture,
    provider,
    upload,
)

SEARCH = "/api/v1/public/listings"
LEKKI = (6.4478, 3.4723)
IKEJA = {"state": "Lagos", "lga": "Ikeja", "city": "Ikeja", "neighbourhood": "GRA"}


async def publish(
    api: Api,
    owner: httpx.AsyncClient,
    listing: dict[str, Any] | None = None,
    **prop: Any,
) -> str:
    listing_id = await new_listing(owner, await new_property(owner, **prop), **(listing or {}))
    await approve(api, listing_id)
    return listing_id


async def find(api: Api, **params: Any) -> dict[str, Any]:
    response = await api.client().get(SEARCH, params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def ids(api: Api, **params: Any) -> list[str]:
    return [item["id"] for item in (await find(api, **params))["items"]]


def rent(price: str, frequency: str = "annual") -> dict[str, Any]:
    return {"price": price, "payment_frequency": frequency}


SALE = {"transaction_type": "sale", "payment_frequency": "one_off"}


async def test_filters(api: Api) -> None:
    owner = await provider(api)
    flat = await publish(api, owner)
    house = await publish(
        api,
        owner,
        SALE | {"price": "90000000"},
        category="duplex",
        location=IKEJA,
        bedrooms=4,
        bathrooms=5,
        parking_spaces=3,
        furnishing="furnished",
        condition="new",
        amenities=["pool", "borehole"],
    )
    land = await publish(api, owner, SALE, category="land", bedrooms=None, bathrooms=None)
    everything = {flat, house, land}

    async def only(**params: Any) -> set[str]:
        return set(await ids(api, **params))

    assert await only() == everything
    assert await only(transaction_type="rent") == {flat}
    assert await only(category="duplex") == {house}
    assert await only(category=["duplex", "land"]) == {house, land}
    assert await only(state="lagos") == everything
    assert await only(city="IKEJA") == {house}
    assert await only(lga="  eti-osa ") == {flat, land}
    assert await only(neighbourhood="gra") == {house}
    assert await only(state="Abuja") == set()
    assert await only(min_bedrooms=3) == {house}
    assert await only(min_bedrooms=2) == {flat, house}
    assert await only(min_bathrooms=5) == {house}
    assert await only(min_parking=1) == {house}
    assert await only(furnishing="furnished") == {house}
    assert await only(condition="new") == {house}
    assert await only(amenity="borehole") == everything
    assert await only(amenity=["borehole", "pool"]) == {house}
    assert await only(authority_verified=True) == set()
    assert await only(state="Lagos' OR '1'='1") == set()


async def test_rent_is_compared_per_year(api: Api) -> None:
    owner = await provider(api)
    monthly = await publish(api, owner, rent("300000", "monthly"))  # 3.6m a year
    quarterly = await publish(api, owner, rent("750000", "quarterly"))  # 3.0m
    biannual = await publish(api, owner, rent("2500000", "biannual"))  # 5.0m
    annual = await publish(api, owner, rent("4000000"))

    async def rentals(**params: Any) -> list[str]:
        return await ids(api, transaction_type="rent", **params)

    assert await rentals(sort="price_asc") == [quarterly, monthly, annual, biannual]
    assert await rentals(sort="price_desc") == [biannual, annual, monthly, quarterly]
    assert set(await rentals(max_price="3600000")) == {quarterly, monthly}
    assert set(await rentals(min_price="3600000", max_price="4000000")) == {monthly, annual}
    item = next(
        i for i in (await find(api, transaction_type="rent"))["items"] if i["id"] == monthly
    )
    assert (item["price"], item["payment_frequency"]) == ("300000.00", "monthly")
    assert item["annual_price"] == "3600000.00"


async def test_prices_are_compared_within_one_currency(api: Api) -> None:
    owner = await provider(api)
    naira = await publish(api, owner, rent("4000000"))
    dollars = await publish(api, owner, rent("3000") | {"currency": "USD"})
    assert await ids(api, transaction_type="rent", sort="price_asc") == [naira]
    assert await ids(api, transaction_type="rent", max_price="5000", currency="USD") == [dollars]
    assert set(await ids(api)) == {naira, dollars}


async def test_distance(api: Api) -> None:
    owner = await provider(api)
    near = await publish(api, owner, latitude=LEKKI[0], longitude=LEKKI[1])
    mid = await publish(api, owner, latitude=LEKKI[0] + 0.03, longitude=LEKKI[1])  # ~3.3 km
    far = await publish(api, owner, latitude=LEKKI[0] + 0.2, longitude=LEKKI[1])  # ~22 km
    nowhere = await publish(api, owner, latitude=None, longitude=None)
    here = {"latitude": LEKKI[0], "longitude": LEKKI[1]}

    page = await find(api, **here, sort="distance")  # default radius: 5 km
    assert [(i["id"], i["distance_km"]) for i in page["items"]] == [(near, 0.0), (mid, 3.3)]
    assert await ids(api, **here, radius_km=1) == [near]
    assert set(await ids(api, **here, radius_km=50)) == {near, mid, far}
    assert nowhere in await ids(api)
    assert (await find(api))["items"][0]["distance_km"] is None


async def test_distance_cannot_reveal_the_exact_position(api: Api) -> None:
    owner = await provider(api)
    listing = await publish(api, owner, latitude=6.447499, longitude=3.472499)
    async with api.db() as db:
        row = (await db.scalars(select(Property))).one()
        assert (row.public_latitude, row.public_longitude) == (6.447, 3.472)
    public = (await api.client().get(f"{SEARCH}/{listing}")).json()
    assert (public["latitude"], public["longitude"]) == (6.447, 3.472)
    # 531 m from the public point, but only 476 m from the real one.
    probe = {"latitude": 6.451800, "longitude": 3.472}
    assert await ids(api, **probe, radius_km=0.5) == []
    item = (await find(api, latitude=6.447, longitude=3.472))["items"][0]
    assert item["distance_km"] == 0.0


async def test_pages_are_stable_and_complete(api: Api) -> None:
    owner = await provider(api)
    published = [await publish(api, owner) for _ in range(5)]
    async with api.db() as db:  # identical timestamps must not shuffle between pages
        await db.execute(update(Listing).values(published_at=datetime.now(UTC)))
        await db.commit()
    seen: list[str] = []
    for page in (1, 2, 3):
        body = await find(api, page_size=2, page=page)
        assert (body["total"], body["pages"]) == (5, 3)
        seen += [i["id"] for i in body["items"]]
    assert seen == sorted(published, reverse=True)  # ties are broken by id
    by_price = [
        (await ids(api, transaction_type="rent", sort="price_asc", page_size=1, page=page))[0]
        for page in range(1, 6)
    ]
    assert by_price == sorted(published, reverse=True)
    assert await ids(api, page=4, page_size=2) == []


async def test_newest_first(api: Api) -> None:
    owner = await provider(api)
    first, second = await publish(api, owner), await publish(api, owner)
    assert await ids(api) == [second, first]


async def test_results_show_nothing_private(media_api: Api) -> None:
    owner = await provider(media_api)
    property_id = await new_property(owner)
    listing = await new_listing(owner, property_id)
    await upload(owner, property_id, picture())
    second = (await upload(owner, property_id, picture())).json()["id"]
    first = (await owner.get(f"/api/v1/properties/{property_id}")).json()["images"][0]["id"]
    await owner.put(f"/api/v1/properties/{property_id}/images/order", json=[second, first])
    await approve(media_api, listing)
    response = await media_api.client().get(SEARCH)
    [item] = response.json()["items"]
    assert "_thumb.jpg" in item["cover_url"]
    async with httpx.AsyncClient() as web:
        assert (await web.get(item["cover_url"])).status_code == 200
    for secret in ("Secret Close", "street_address", "owner@example.com", "6.447812"):
        assert secret not in response.text


async def test_query_rules(api: Api) -> None:
    queries: tuple[dict[str, Any], ...] = (
        {"max_price": "10"},  # which kind of price?
        {"sort": "price_asc"},
        {"transaction_type": "rent", "min_price": "5", "max_price": "1"},
        {"transaction_type": "rent", "max_price": "-1"},
        {"transaction_type": "rent", "max_price": "nan"},
        {"latitude": 6},
        {"radius_km": 5},
        {"sort": "distance"},
        {"latitude": 6, "longitude": 3, "radius_km": 500},
        {"latitude": "inf", "longitude": 3},
        {"category": "castle"},
        {"sort": "random"},
        {"page": 0},
        {"page": 501},
        {"page_size": 51},
        {"amenity": "<script>"},
        {"state": "x" * 101},
        {"status": "draft"},  # unknown filters are refused, not ignored
    )
    for params in queries:
        response = await api.client().get(SEARCH, params=params)
        assert response.status_code == 422, params


async def test_search_is_rate_limited(api_settings: dict[str, Any]) -> None:
    async with running_api(make_settings(**api_settings, search_rate_limit_per_ip=2)) as api:
        client = api.client()
        assert [(await client.get(SEARCH)).status_code for _ in range(3)] == [200, 200, 429]


async def test_the_search_filter_and_the_single_listing_rule_agree(api: Api) -> None:
    """Every combination of the things that can hide a listing."""
    owner = await provider(api)
    listing_id = uuid.UUID(await new_listing(owner, await new_property(owner, **PROPERTY)))
    now = datetime.now(UTC)
    dimensions = (
        ("draft", "pending_review", "approved", "suspended", "rented"),
        (None, now),  # paused_at
        (None, now - timedelta(days=1), now + timedelta(days=1)),  # expires_at
        ("verified", "pending"),
        ("active", "suspended"),
        (None, now),  # deleted_at
    )
    public = 0
    async with api.db() as db:
        for status, paused, expires, identity, account, deleted in itertools.product(*dimensions):
            await db.execute(
                update(Listing).values(status=status, paused_at=paused, expires_at=expires)
            )
            await db.execute(update(Agent).values(identity_status=identity))
            await db.execute(update(User).values(status=account))
            await db.execute(update(Property).values(deleted_at=deleted))
            await db.commit()
            db.expire_all()
            listing = await db.get_one(Listing, listing_id)
            user = await db.get_one(User, listing.provider.user_id)
            matched = await db.scalar(
                select(Listing.id)
                .join(Listing.property)
                .join(Listing.provider)
                .join(User, User.id == Agent.user_id)
                .where(*public_conditions())
            )
            expected = is_public(listing, user, datetime.now(UTC))
            assert (matched is not None) == expected, (status, paused, expires, identity, account)
            public += expected
    assert public == 2  # approved, not paused, unexpired or no expiry, verified, active, present


@pytest.mark.parametrize("path", [SEARCH, f"{SEARCH}/"])
async def test_search_needs_no_account(api: Api, path: str) -> None:
    response = await api.client().get(path, follow_redirects=True)
    assert response.status_code == 200
