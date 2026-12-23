import asyncio
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from app.models import (
    Listing,
    ListingMatch,
    NotificationConsent,
    OutboxEvent,
    SavedSearch,
    User,
)
from app.modules.matching import service as matching
from app.modules.matching.worker import Worker
from app.modules.search import service as search
from app.modules.search.schemas import SearchCriteria
from tests.conftest import make_settings
from tests.integration.conftest import Api, running_api
from tests.integration.listing_helpers import LISTING, PROPERTY, provider
from tests.integration.test_whatsapp import Chat, bodies, chat, publish  # noqa: F401

pytestmark = pytest.mark.integration

URL = "/api/v1/saved-searches"
RENT = {"criteria": {"transaction_type": "rent"}}


async def run_matching(api: Api) -> None:
    await Worker(api.app.state.session_factory).drain()


async def save(client: httpx.AsyncClient, **criteria: Any) -> dict[str, Any]:
    body = {"criteria": {"transaction_type": "rent"} | criteria}
    response = await client.post(URL, json=body)
    assert response.status_code == 201, response.text
    result: dict[str, Any] = response.json()
    return result


async def submitted(api: Api, owner: httpx.AsyncClient, **listing: Any) -> str:
    created = await owner.post("/api/v1/properties", json=PROPERTY)
    body = LISTING | {"property_id": created.json()["id"]} | listing
    listing_id = (await owner.post("/api/v1/listings", json=body)).json()["id"]
    assert (await owner.post(f"/api/v1/listings/{listing_id}/submit")).status_code == 200
    return str(listing_id)


async def approve(admin: httpx.AsyncClient, listing_id: str, version: int = 1) -> None:
    response = await admin.post(
        f"/api/v1/admin/listings/{listing_id}/approve", json={"version": version}
    )
    assert response.status_code == 200, response.text


async def matched(client: httpx.AsyncClient, saved: dict[str, Any]) -> list[str]:
    response = await client.get(f"{URL}/{saved['id']}/matches")
    assert response.status_code == 200, response.text
    return [m["listing"]["id"] for m in response.json()]


async def all_of(api: Api, model: Any) -> list[Any]:
    async with api.db() as db:
        return list(await db.scalars(select(model)))


async def test_approval_matches_saved_searches(api: Api) -> None:
    owner = await provider(api)
    admin = await api.admin()
    seeker = await api.user("s@example.com")
    wanted = await save(seeker, city="lekki", max_price="4000000", min_bedrooms=2)
    other = await save(seeker, city="Ikeja")
    buying = await save(seeker, transaction_type="sale", city="lekki")
    listing = await submitted(api, owner)
    await run_matching(api)
    assert await matched(seeker, wanted) == []  # not public yet

    await approve(admin, listing)
    [event] = await all_of(api, OutboxEvent)
    assert (event.status, event.entity_id) == ("pending", uuid.UUID(listing))
    await run_matching(api)
    assert await matched(seeker, wanted) == [listing]
    assert await matched(seeker, other) == []
    assert await matched(seeker, buying) == []
    [found] = [s for s in (await seeker.get(URL)).json() if s["id"] == wanted["id"]]
    assert found["new_matches"] == 1
    assert "Secret Close" not in (await seeker.get(f"{URL}/{wanted['id']}/matches")).text

    assert (await seeker.post(f"{URL}/{wanted['id']}/matches/seen")).status_code == 204
    [match] = (await seeker.get(f"{URL}/{wanted['id']}/matches")).json()
    assert match["new"] is False
    assert [s["new_matches"] for s in (await seeker.get(URL)).json()] == [0, 0, 0]


async def test_resuming_matches_but_never_twice(api: Api) -> None:
    owner = await provider(api)
    admin = await api.admin()
    seeker = await api.user("s@example.com")
    listing = await submitted(api, owner)
    await approve(admin, listing)
    await run_matching(api)
    saved = await save(seeker)
    assert await matched(seeker, saved) == []  # only what is new after saving
    for action in ("pause", "resume"):
        assert (await owner.post(f"/api/v1/listings/{listing}/{action}")).status_code == 200
    await run_matching(api)
    assert await matched(seeker, saved) == [listing]
    for action in ("pause", "resume"):
        await owner.post(f"/api/v1/listings/{listing}/{action}")
    await run_matching(api)
    assert len(await all_of(api, ListingMatch)) == 1


async def test_matches_that_stop_being_public_are_hidden(api: Api) -> None:
    owner = await provider(api)
    admin = await api.admin()
    seeker = await api.user("s@example.com")
    saved = await save(seeker)
    listing = await submitted(api, owner)
    await approve(admin, listing)
    await run_matching(api)
    await owner.post(f"/api/v1/listings/{listing}/pause")
    assert await matched(seeker, saved) == []
    assert (await seeker.get(URL)).json()[0]["new_matches"] == 0


async def test_who_is_not_matched(api: Api) -> None:
    owner = await provider(api)
    admin = await api.admin()
    paused = await api.user("paused@example.com")
    suspended = await api.user("gone@example.com")
    await save(owner)  # your own listing
    mine = await save(paused)
    await paused.patch(f"{URL}/{mine['id']}", json={"status": "paused"})
    await save(suspended)
    async with api.db() as db:
        await db.execute(
            update(User).where(User.email == "gone@example.com").values(status="suspended")
        )
        await db.commit()
    await approve(admin, await submitted(api, owner))
    await run_matching(api)
    assert await all_of(api, ListingMatch) == []


async def test_a_listing_withdrawn_before_matching_is_not_matched(api: Api) -> None:
    owner = await provider(api)
    admin = await api.admin()
    seeker = await api.user("s@example.com")
    await save(seeker)
    listing = await submitted(api, owner)
    await approve(admin, listing)
    await owner.post(f"/api/v1/listings/{listing}/withdraw")
    await run_matching(api)
    assert await all_of(api, ListingMatch) == []


# The same answers as searching: every criterion, matching and not.
CRITERIA: list[dict[str, Any]] = [
    {},
    {"category": ["apartment", "duplex"]},
    {"category": ["land"]},
    {"state": "LAGOS"},
    {"state": "Oyo"},
    {"lga": "eti-osa"},
    {"lga": "Ikeja"},
    {"city": " Lekki "},
    {"city": "Epe"},
    {"neighbourhood": "phase 1"},
    {"neighbourhood": "Phase 2"},
    {"min_price": "3000000"},
    {"min_price": "3600000"},
    {"max_price": "3500000"},
    {"max_price": "3000000"},
    {"currency": "NGN"},
    {"currency": "USD"},
    {"min_bedrooms": 2},
    {"min_bedrooms": 3},
    {"min_bathrooms": 2},
    {"min_bathrooms": 3},
    {"min_parking": 1},
    {"min_parking": 2},
    {"furnishing": "furnished"},
    {"furnishing": "unfurnished"},
    {"condition": "new"},
    {"condition": "good"},
    {"amenity": ["borehole"]},
    {"amenity": ["borehole", "24h_power"]},
    {"amenity": ["pool"]},
    {"authority_verified": True},
    {"latitude": 6.45, "longitude": 3.47},
    {"latitude": 6.50, "longitude": 3.47, "radius_km": 4},
    {"latitude": 6.50, "longitude": 3.47, "radius_km": 10},
]


async def test_matching_agrees_with_search_for_every_criterion(api: Api) -> None:
    from app.modules.saved_searches import service  # noqa: PLC0415

    owner = await provider(api)
    features = {"parking_spaces": 1, "furnishing": "furnished", "condition": "new"}
    first = await publish(api, owner, property=features)
    elsewhere = {
        "category": "duplex",
        "location": {"state": "Oyo", "lga": "Ibadan North", "city": "Ibadan"},
        "latitude": 7.4,
        "longitude": 3.9,
        "bedrooms": 4,
        "amenities": ["pool"],
    }
    second = await publish(api, owner, property=elsewhere, price="1000000")
    async with api.db() as db:
        await db.execute(
            update(Listing)
            .where(Listing.id == uuid.UUID(second))
            .values(authority_status="verified")
        )
        await db.commit()
    await api.user("s@example.com")
    async with api.db() as db:
        user = await db.scalar(select(User).where(User.email == "s@example.com"))
    assert user
    expected: set[tuple[int, uuid.UUID]] = set()
    numbers = {}
    for number, criteria in enumerate(CRITERIA):
        full = SearchCriteria(transaction_type="rent", **criteria)
        async with api.db() as db:
            found = await search.search(db, None, full)
            expected |= {(number, item.id) for item in found.items}
            saved = await service.save(db, user, full, "daily", 100)
            await db.commit()
            numbers[saved.id] = number
    assert len(numbers) == len(CRITERIA)
    async with api.db() as db:
        for listing in (first, second):
            await matching.match_listing(db, uuid.UUID(listing))
        await db.commit()
    actual = {(numbers[m.saved_search_id], m.listing_id) for m in await all_of(api, ListingMatch)}
    assert actual == expected
    assert 0 < len(expected) < 2 * len(CRITERIA)


async def test_saving_the_same_search_twice_keeps_one(api: Api) -> None:
    seeker = await api.user("s@example.com")
    first = await save(seeker, city="Lekki", max_price="4000000")
    await seeker.patch(f"{URL}/{first['id']}", json={"status": "paused"})
    again = await save(seeker, city="  LEKKI ", max_price="4000000.00", currency="NGN")
    assert again["id"] == first["id"] and again["status"] == "active"
    assert len((await seeker.get(URL)).json()) == 1
    assert again["criteria"]["city"] == "lekki" and again["summary"].startswith("Rent · Lekki")


async def test_location_is_saved_rounded(api: Api) -> None:
    seeker = await api.user("s@example.com")
    saved = await save(seeker, latitude=6.4512345, longitude=3.4712345)
    assert saved["criteria"] | {"transaction_type": "rent"} == saved["criteria"]
    assert (saved["criteria"]["latitude"], saved["criteria"]["radius_km"]) == (6.451, 5.0)


@pytest.mark.parametrize(
    "body",
    [
        {"criteria": {}},
        {"criteria": {"transaction_type": "rent", "page": 2}},
        {"criteria": {"transaction_type": "rent", "nonsense": 1}},
        {"criteria": {"transaction_type": "rent"}, "frequency": "hourly"},
        {"criteria": {"transaction_type": "rent"}, "user_id": str(uuid.uuid4())},
    ],
)
async def test_invalid_saved_searches_are_refused(api: Api, body: dict[str, Any]) -> None:
    seeker = await api.user("s@example.com")
    assert (await seeker.post(URL, json=body)).status_code == 422


async def test_the_limit_holds_even_for_concurrent_requests(api: Api) -> None:
    seeker = await api.user("s@example.com")
    responses = await asyncio.gather(
        *(
            seeker.post(URL, json={"criteria": {"transaction_type": "rent", "min_bedrooms": n}})
            for n in range(1, 16)
        )
    )
    assert sorted(r.status_code for r in responses) == [201] * 10 + [409] * 5


async def test_nobody_else_can_touch_a_saved_search(api: Api) -> None:
    seeker = await api.user("s@example.com")
    saved = await save(seeker)
    for client in (await api.user("other@example.com"), await api.admin()):
        base = f"{URL}/{saved['id']}"
        assert (await client.get(URL)).json() == []
        assert (await client.get(f"{base}/matches")).status_code == 404
        assert (await client.patch(base, json={"status": "paused"})).status_code == 404
        assert (await client.post(f"{base}/matches/seen")).status_code == 404
        assert (await client.delete(base)).status_code == 404
    assert (await seeker.get(URL)).json()[0]["status"] == "active"
    del seeker.headers["X-CSRF-Token"]
    assert (await seeker.delete(f"{URL}/{saved['id']}")).status_code == 403


async def test_change_and_delete(api: Api) -> None:
    seeker = await api.user("s@example.com")
    saved = await save(seeker)
    changed = await seeker.patch(f"{URL}/{saved['id']}", json={"frequency": "weekly"})
    assert (changed.json()["frequency"], changed.json()["status"]) == ("weekly", "active")
    assert (await seeker.delete(f"{URL}/{saved['id']}")).status_code == 204
    assert (await seeker.get(URL)).json() == []


async def test_a_failing_event_is_retried_then_left(
    api: Api, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    owner = await provider(api)
    admin = await api.admin()
    await approve(admin, await submitted(api, owner))

    async def broken(*_: Any) -> int:
        raise RuntimeError("secret detail")

    monkeypatch.setattr(matching, "match_listing", broken)
    for attempt in range(1, matching.MAX_ATTEMPTS + 1):
        await run_matching(api)
        [event] = await all_of(api, OutboxEvent)
        assert event.attempts == attempt
        async with api.db() as db:
            await db.execute(update(OutboxEvent).values(next_attempt_at=event.created_at))
            await db.commit()
    assert event.status == "failed"
    assert "RuntimeError" in caplog.text and "secret detail" not in caplog.text


async def test_the_change_and_its_event_are_saved_together(api: Api) -> None:
    owner = await provider(api)
    admin = await api.admin()
    listing = await submitted(api, owner)
    stale = await admin.post(f"/api/v1/admin/listings/{listing}/approve", json={"version": 9})
    assert stale.status_code == 409
    assert await all_of(api, OutboxEvent) == []


async def test_the_running_app_matches_on_its_own(api_settings: dict[str, Any]) -> None:
    async with running_api(
        make_settings(**api_settings | {"matching_worker_enabled": True})
    ) as api:
        owner = await provider(api)
        admin = await api.admin()
        seeker = await api.user("s@example.com")
        saved = await save(seeker)
        listing = await submitted(api, owner)
        await approve(admin, listing)
        for _ in range(100):
            if await matched(seeker, saved):
                break
            await asyncio.sleep(0.1)
        assert await matched(seeker, saved) == [listing]


# --- the chat ---


async def search_lekki(chat: Chat) -> list[dict[str, Any]]:  # noqa: F811
    for text in ("hi", "#menu:search", "#type:rent", "anywhere", "4m"):
        await chat.say(text)
    return await chat.say("#beds:2")


async def test_saving_from_the_chat_records_consent(chat: Chat) -> None:  # noqa: F811
    results = await search_lekki(chat)
    assert "search:save" in str(results)
    assert "you agree" in bodies(await chat.say("#search:save"))
    assert await all_of(chat.api, SavedSearch) == []  # nothing until they choose
    assert "can't send alerts yet" in bodies(await chat.say("#freq:weekly"))
    [saved] = await all_of(chat.api, SavedSearch)
    assert (saved.frequency, saved.max_price, saved.min_bedrooms) == ("weekly", 4_000_000, 2)
    [consent] = await all_of(chat.api, NotificationConsent)
    assert consent.revoked_at is None and consent.source == "saved_search"


async def test_reading_new_matches_in_the_chat(chat: Chat) -> None:  # noqa: F811
    await search_lekki(chat)
    await chat.say("save")
    await chat.say("daily")
    owner = await provider(chat.api)
    admin = await chat.api.admin()
    for number in range(4):
        await approve(admin, await submitted(chat.api, owner, title=f"New flat {number}"))
    await run_matching(chat.api)

    [overview] = await chat.say("#menu:alerts")
    [row] = overview["interactive"]["action"]["sections"][0]["rows"]
    assert row["title"] == "Rent · anywhere" and row["description"].startswith("4 new")
    first = await chat.say(f"#{row['id']}")
    assert len(first) == 4 and "See more" in str(first[-1])
    second = await chat.say(f"#{row['id']}")
    assert len(second) == 2 and "See more" not in str(second[-1])
    shown = bodies(first) + bodies(second)
    assert all(shown.count(f"New flat {n}") == 1 for n in range(4))
    assert "No new matches" in bodies(await chat.say(f"#{row['id']}"))


async def test_pausing_stopping_and_deleting_in_the_chat(chat: Chat) -> None:  # noqa: F811
    await search_lekki(chat)
    await chat.say("#search:save")
    await chat.say("#freq:instant")
    [saved] = await all_of(chat.api, SavedSearch)

    async def status() -> str:
        return str((await all_of(chat.api, SavedSearch))[0].status)

    await chat.say(f"#pause:{saved.id}")
    assert await status() == "paused"
    await chat.say(f"#resume:{saved.id}")
    assert await status() == "active"
    assert "Alerts are off" in bodies(await chat.say("STOP"))
    assert await status() == "paused"
    [consent] = await all_of(chat.api, NotificationConsent)
    assert consent.revoked_at is not None
    await chat.say(f"#resume:{saved.id}")  # opting in again is a new record
    assert len(await all_of(chat.api, NotificationConsent)) == 2
    assert "Deleted" in bodies(await chat.say(f"#delete:{saved.id}"))
    assert await all_of(chat.api, SavedSearch) == []
    assert "no longer exists" in bodies(await chat.say(f"#delete:{saved.id}"))
    assert "no saved searches" in bodies(await chat.say("my alerts"))


async def test_one_person_cannot_act_on_anothers_search_by_chat(chat: Chat) -> None:  # noqa: F811
    await search_lekki(chat)
    await chat.say("#search:save")
    await chat.say("#freq:daily")
    [saved] = await all_of(chat.api, SavedSearch)
    stranger = {"bsuid": "NG.stranger", "phone": None}
    await chat.say("hi", **stranger)
    for action in ("alert", "pause", "delete"):
        assert "no longer exists" in bodies(await chat.say(f"#{action}:{saved.id}", **stranger))
    assert "no longer exists" in bodies(await chat.say("#alert:not-an-id", **stranger))
    assert (await all_of(chat.api, SavedSearch))[0].status == "active"


async def test_the_chat_explains_the_limit(api_settings: dict[str, Any]) -> None:
    from tests.integration.test_whatsapp import CONFIG, chat_on  # noqa: PLC0415

    settings = make_settings(**api_settings, **CONFIG, max_saved_searches_per_user=1)
    async with running_api(settings) as api:
        async for conversation in chat_on(api):
            await search_lekki(conversation)
            await conversation.say("#search:save")
            await conversation.say("#freq:daily")
            for text in ("#menu:search", "#type:sale", "anywhere", "skip", "#beds:0"):
                await conversation.say(text)
            await conversation.say("#search:save")
            assert "already have 1" in bodies(await conversation.say("#freq:daily"))
            assert len(await all_of(api, SavedSearch)) == 1


async def test_save_buttons_from_nowhere_start_a_search(chat: Chat) -> None:  # noqa: F811
    await chat.say("hi")
    for button in ("#search:save", "#freq:daily"):
        assert "rent, buy or lease" in bodies(await chat.say(button))
