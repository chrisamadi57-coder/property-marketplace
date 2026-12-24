import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from app import worker as jobs
from app.models import Conversation, ConversationMessage, Listing, ListingMatch, User
from app.modules.listings import expiry
from app.modules.listings.state import Status
from app.modules.notifications import alerts
from app.modules.notifications import service as consent
from tests.conftest import make_settings
from tests.integration.conftest import Api
from tests.integration.listing_helpers import provider
from tests.integration.test_saved_searches import (
    all_of,
    approve,
    run_matching,
    save,
    search_lekki,
    submitted,
)
from tests.integration.test_whatsapp import CONFIG, Chat, bodies, chat  # noqa: F401

pytestmark = pytest.mark.integration

TEMPLATE: dict[str, Any] = {"whatsapp_alert_template": "new_matches"}


def settings_of(chat: Chat, **changes: Any) -> Any:  # noqa: F811
    return chat.api.app.state.settings.model_copy(update=changes)


async def queue(chat: Chat, now: datetime | None = None, **changes: Any) -> int:  # noqa: F811
    state = chat.api.app.state
    return await alerts.queue_due(state.session_factory, settings_of(chat, **changes), now)


async def deliver(chat: Chat) -> list[dict[str, Any]]:  # noqa: F811
    before = len(chat.meta.sent)
    await chat.worker.drain()
    return chat.meta.sent[before:]


async def change(api: Api, model: Any, **values: Any) -> None:
    async with api.db() as db:
        await db.execute(update(model).values(**values))
        await db.commit()


async def subscribed(chat: Chat, frequency: str = "instant", listings: int = 1) -> list[str]:  # noqa: F811
    """Someone saves a search in the chat, then matching listings are approved."""
    await search_lekki(chat)
    await chat.say("#search:save")
    await chat.say(f"#freq:{frequency}")
    owner = await provider(chat.api)
    admin = await chat.api.admin()
    ids = []
    for number in range(listings):
        ids.append(await submitted(chat.api, owner, title=f"Flat {number}"))
        await approve(admin, ids[-1])
    await run_matching(chat.api)
    return ids


async def alert_rows(api: Api) -> list[ConversationMessage]:
    return [m for m in await all_of(api, ConversationMessage) if m.alert_count is not None]


async def test_an_instant_alert_is_sent_once(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat, listings=3)
    assert await queue(chat) == 1
    assert await queue(chat) == 0
    [sent] = await deliver(chat)
    text = bodies([sent])
    assert "3 new matches" in text and "Rent · anywhere: 3" in text
    assert "My alerts" in str(sent) and "Stop alerts" in str(sent)
    # Announced is not the same as read: they are still new under My alerts.
    assert "3 new" in str(await chat.say("#menu:alerts"))


async def test_overlapping_runs_queue_one_message(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat)
    results = await asyncio.gather(*(queue(chat) for _ in range(5)))
    assert sum(results) == 1
    assert len(await alert_rows(chat.api)) == 1


async def test_several_searches_share_one_message(chat: Chat) -> None:  # noqa: F811
    await search_lekki(chat)
    await chat.say("#search:save")
    await chat.say("#freq:instant")
    for text in ("#menu:search", "#type:rent", "anywhere", "skip", "#beds:0", "save"):
        await chat.say(text)
    await chat.say("#freq:instant")
    owner = await provider(chat.api)
    await approve(await chat.api.admin(), await submitted(chat.api, owner))
    await run_matching(chat.api)
    assert await queue(chat) == 1
    [sent] = await deliver(chat)
    assert bodies([sent]).count("Rent · anywhere: 1") == 2


@pytest.mark.parametrize(
    ("now", "daily", "weekly"),
    [
        ("2026-12-23T07:59", "22T08:00", "21T08:00"),  # a Wednesday; Lagos is UTC+1
        ("2026-12-23T08:00", "23T08:00", "21T08:00"),
        ("2026-12-21T07:59", "20T08:00", "14T08:00"),  # a Monday, before the hour
        ("2026-12-21T08:00", "21T08:00", "21T08:00"),
    ],
)
def test_summary_times(now: str, daily: str, weekly: str) -> None:
    moment = datetime.fromisoformat(now + "+01:00")
    for is_weekly, expected in ((False, daily), (True, weekly)):
        slot = alerts.latest_slot(moment.astimezone(UTC), weekly=is_weekly)
        assert slot == datetime.fromisoformat(f"2026-12-{expected}+01:00")


@pytest.mark.parametrize(("frequency", "weekly"), [("daily", False), ("weekly", True)])
async def test_summaries_wait_for_their_time(chat: Chat, frequency: str, weekly: bool) -> None:  # noqa: F811
    await subscribed(chat, frequency)
    now = datetime.now(UTC)
    slot = alerts.latest_slot(now, weekly=weekly)
    await change(chat.api, ListingMatch, matched_at=slot + timedelta(minutes=1))
    assert await queue(chat, slot + timedelta(minutes=2), **TEMPLATE) == 0
    await change(chat.api, ListingMatch, matched_at=slot - timedelta(minutes=1))
    assert await queue(chat, slot + timedelta(minutes=2), **TEMPLATE) == 1


async def test_old_news_is_not_announced(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat)
    await change(chat.api, ListingMatch, matched_at=datetime.now(UTC) - timedelta(days=9))
    assert await queue(chat) == 0


@pytest.mark.parametrize("why", ["read", "paused", "stopped", "withdrawn", "suspended"])
async def test_nothing_to_say(chat: Chat, why: str) -> None:  # noqa: F811
    await subscribed(chat)
    if why == "read":
        await change(chat.api, ListingMatch, seen_at=datetime.now(UTC))
    elif why == "paused":
        [overview] = await chat.say("#menu:alerts")
        row = overview["interactive"]["action"]["sections"][0]["rows"][0]
        await chat.say("#pause:" + row["id"].partition(":")[2])
    elif why == "stopped":
        await chat.say("#alerts:stop")
    elif why == "withdrawn":
        await change(chat.api, Listing, status=Status.DRAFT)
    else:
        async with chat.api.db() as db:
            query = update(User).where(User.whatsapp_user_id.is_not(None))
            await db.execute(query.values(status="suspended"))
            await db.commit()
    assert await queue(chat) == 0
    assert await alert_rows(chat.api) == []


async def revoke(api: Api) -> None:
    async with api.db() as db:
        user = await db.scalar(select(User).where(User.whatsapp_user_id.is_not(None)))
        assert user
        await consent.revoke(db, user)
        await db.commit()


async def test_no_consent_no_alert(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat)
    await revoke(chat.api)
    assert await queue(chat) == 0


async def test_consent_is_checked_again_when_sending(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat)
    assert await queue(chat) == 1
    await revoke(chat.api)
    assert await deliver(chat) == []
    [row] = await alert_rows(chat.api)
    assert (row.status, row.error_code) == ("failed", "opted_out")
    assert await queue(chat) == 0


async def test_without_a_template_alerts_wait_for_an_open_window(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat)
    await change(chat.api, Conversation, last_inbound_at=datetime.now(UTC) - timedelta(days=2))
    assert await queue(chat) == 0
    await chat.say("menu")  # the window opens again
    assert await queue(chat) == 1


async def test_outside_the_window_the_template_is_sent(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat, listings=2)
    await change(chat.api, Conversation, last_inbound_at=datetime.now(UTC) - timedelta(days=2))
    assert await queue(chat, **TEMPLATE) == 1
    chat.worker.settings = settings_of(chat, **TEMPLATE)
    [sent] = await deliver(chat)
    assert sent["type"] == "template" and "interactive" not in sent
    assert sent["template"]["name"] == "new_matches"
    assert sent["template"]["language"] == {"code": "en"}
    assert sent["template"]["components"][0]["parameters"] == [{"type": "text", "text": "2"}]


async def test_a_refused_send_is_retried_then_delivered_once(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat)
    await queue(chat)
    chat.meta.failures.append((500, {}))
    assert await deliver(chat) == []
    assert await queue(chat) == 0
    await change(chat.api, ConversationMessage, next_attempt_at=datetime.now(UTC))
    assert len(await deliver(chat)) == 1


async def test_my_alerts_answers_from_the_middle_of_a_search(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat)
    for text in ("menu", "#menu:search", "#type:rent"):
        await chat.say(text)
    assert "Your saved searches" in bodies(await chat.say("My alerts"))


async def test_searches_saved_on_the_web_send_nothing(chat: Chat) -> None:  # noqa: F811
    seeker = await chat.api.user("s@example.com")
    await save(seeker)
    owner = await provider(chat.api)
    await approve(await chat.api.admin(), await submitted(chat.api, owner))
    await run_matching(chat.api)
    assert await queue(chat, **TEMPLATE) == 0


async def test_nothing_is_queued_without_whatsapp(chat: Chat) -> None:  # noqa: F811
    await subscribed(chat)
    assert await queue(chat, whatsapp_access_token=None) == 0


async def test_lapsed_listings_are_marked_expired(chat: Chat) -> None:  # noqa: F811
    ids = await subscribed(chat, listings=2)
    state = chat.api.app.state
    assert await expiry.expire_due(state.session_factory, state.settings) == 0
    async with chat.api.db() as db:
        query = update(Listing).where(Listing.id == uuid.UUID(ids[0]))
        await db.execute(query.values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await db.commit()
    assert await expiry.expire_due(state.session_factory, state.settings) == 1
    statuses = {str(x.id): x.status for x in await all_of(chat.api, Listing)}
    assert statuses == {ids[0]: Status.EXPIRED, ids[1]: Status.APPROVED}


async def test_the_celery_tasks_do_the_work(
    chat: Chat,  # noqa: F811
    api_settings: dict[str, Any],
) -> None:
    await subscribed(chat)
    settings = make_settings(**api_settings, **CONFIG, alert_interval_seconds=30)
    celery = jobs.create_celery(settings)
    schedule = celery.conf.beat_schedule
    assert {item["task"] for item in schedule.values()} == {"alerts", "expire-listings"}
    assert schedule["send-alerts"]["schedule"] == 30
    for name in ("alerts", "expire-listings"):
        result = await asyncio.to_thread(celery.tasks[name].apply)
        assert result.successful(), result.traceback
    assert len(await alert_rows(chat.api)) == 1
