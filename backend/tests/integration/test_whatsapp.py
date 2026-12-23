import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from app.models import Agent, Conversation, ConversationMessage, User, WebhookEvent
from app.modules.conversations import console, flow
from app.modules.conversations.parsing import parse_budget
from app.modules.whatsapp import service
from app.modules.whatsapp.client import WhatsAppClient
from app.modules.whatsapp.router import signature_for
from app.modules.whatsapp.worker import Worker
from tests.conftest import make_settings
from tests.integration.conftest import Api, running_api
from tests.integration.listing_helpers import LISTING, PROPERTY, approve, picture, provider

pytestmark = pytest.mark.integration

PATH = "/webhooks/whatsapp"
SECRET = "app-secret-for-tests"
PHONE_ID = "100200300"
BSUID = "NG.13491208655302741918"
PHONE = "2348030000001"
CONFIG: dict[str, Any] = {
    "whatsapp_app_secret": SECRET,
    "whatsapp_verify_token": "verify-me",
    "whatsapp_access_token": "test-token",
    "whatsapp_phone_number_id": PHONE_ID,
    "whatsapp_api_base": "https://graph.test",
    "whatsapp_worker_enabled": False,
}
_ids = count(1)


class Meta:
    """Stands in for the Cloud API."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.headers: list[httpx.Headers] = []
        self.urls: list[str] = []
        self.failures: list[Any] = []  # consumed one per request

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            status, body = failure
            return httpx.Response(status, json=body)
        self.sent.append(json.loads(request.content))
        self.headers.append(request.headers)
        self.urls.append(str(request.url))
        return httpx.Response(200, json={"messages": [{"id": f"wamid.out{next(_ids)}"}]})


class Chat:
    def __init__(self, api: Api, meta: Meta, worker: Worker) -> None:
        self.api, self.meta, self.worker = api, meta, worker
        self.http = api.client()

    async def post(self, body: Any, secret: str = SECRET) -> httpx.Response:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers = {"X-Hub-Signature-256": signature_for(secret, raw)}
        return await self.http.post(PATH, content=raw, headers=headers)

    async def say(self, content: Any, **sender: Any) -> list[dict[str, Any]]:
        """Send one message as the user and return what came back."""
        before = len(self.meta.sent)
        response = await self.post(envelope(message(content, **sender)))
        assert response.status_code == 200, response.text
        await self.worker.drain()
        return self.meta.sent[before:]


def message(
    content: Any,
    *,
    bsuid: str | None = BSUID,
    phone: str | None = PHONE,
    message_id: str | None = None,
    at: datetime | None = None,
) -> dict[str, Any]:
    """A string is text; "#id" is a button or list choice; a tuple is a location."""
    result: dict[str, Any] = {
        "id": message_id or f"wamid.in{next(_ids)}",
        "timestamp": str(int((at or datetime.now(UTC)).timestamp())),
    }
    if bsuid:
        result["from_user_id"] = bsuid
    if phone:
        result["from"] = phone
    if isinstance(content, dict):
        result |= content
    elif isinstance(content, tuple):
        result |= {
            "type": "location",
            "location": dict(zip(("latitude", "longitude"), content, strict=True)),
        }
    elif content.startswith("#"):
        chosen = {"id": content[1:], "title": "x"}
        result |= {"type": "interactive", "interactive": {"button_reply": chosen}}
    else:
        result |= {"type": "text", "text": {"body": content}}
    return result


def envelope(
    *messages: dict[str, Any], statuses: list[Any] | None = None, number: str = PHONE_ID
) -> dict[str, Any]:
    value: dict[str, Any] = {
        "metadata": {"phone_number_id": number},
        "contacts": [{"user_id": BSUID, "wa_id": PHONE, "profile": {"name": "Ada"}}],
        "messages": list(messages),
        "statuses": statuses or [],
    }
    return {
        "object": "whatsapp_business_account",
        "entry": [{"changes": [{"field": "messages", "value": value}]}],
    }


def bodies(replies: list[dict[str, Any]]) -> str:
    return "\n".join(console.render(r)[0] for r in replies)


def client_for(meta: Meta) -> WhatsAppClient:
    return WhatsAppClient(make_settings(**CONFIG), transport=httpx.MockTransport(meta.handle))


async def chat_on(api: Api) -> AsyncIterator[Chat]:
    meta = Meta()
    state = api.app.state
    client = client_for(meta)
    worker = Worker(state.session_factory, state.redis, state.storage, state.settings, client)
    yield Chat(api, meta, worker)
    await client.close()


@pytest.fixture
async def chat(api_settings: dict[str, Any]) -> AsyncIterator[Chat]:
    async with running_api(make_settings(**api_settings, **CONFIG)) as api:
        async for value in chat_on(api):
            yield value


async def publish(api: Api, owner: httpx.AsyncClient, **listing: Any) -> str:
    body = PROPERTY | listing.pop("property", {})
    created = await owner.post("/api/v1/properties", json=body)
    assert created.status_code == 201, created.text
    values = LISTING | {"property_id": created.json()["id"]} | listing
    response = await owner.post("/api/v1/listings", json=values)
    assert response.status_code == 201, response.text
    await approve(api, response.json()["id"])
    return str(response.json()["id"])


async def rows(api: Api, model: Any) -> list[Any]:
    async with api.db() as db:
        return list(await db.scalars(select(model)))


async def make_due(api: Api) -> None:
    async with api.db() as db:
        past = datetime.now(UTC) - timedelta(seconds=1)
        await db.execute(update(ConversationMessage).values(next_attempt_at=past))
        await db.execute(update(WebhookEvent).values(next_attempt_at=past))
        await db.commit()


# --- the webhook ---


async def test_meta_verification_handshake(chat: Chat) -> None:
    good = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "1158"}
    response = await chat.http.get(PATH, params=good)
    assert (response.status_code, response.text) == (200, "1158")
    for wrong in ({"hub.verify_token": "nope"}, {"hub.mode": "unsubscribe"}):
        assert (await chat.http.get(PATH, params=good | wrong)).status_code == 403


async def test_unconfigured_webhook_accepts_nothing(api: Api) -> None:
    client = api.client()
    assert (await client.get(PATH)).status_code == 503
    assert (await client.post(PATH, json=envelope(message("hi")))).status_code == 503
    assert await rows(api, WebhookEvent) == []


async def test_only_correctly_signed_bodies_are_accepted(chat: Chat) -> None:
    body = envelope(message("hi"))
    assert (await chat.post(body, secret="wrong")).status_code == 403
    assert (await chat.http.post(PATH, json=body)).status_code == 403
    signature = signature_for(SECRET, json.dumps(body).encode())
    tampered = json.dumps(body).replace("hi", "yo").encode()
    headers = {"X-Hub-Signature-256": signature}
    assert (await chat.http.post(PATH, content=tampered, headers=headers)).status_code == 403
    assert await rows(chat.api, WebhookEvent) == []
    assert await rows(chat.api, User) == []


@pytest.mark.parametrize("raw", [b"not json", b'{"a":"\\u0000"}', b"[" * 100_000])
async def test_signed_rubbish_is_refused(chat: Chat, raw: bytes) -> None:
    assert (await chat.post(raw)).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"object": "page"},
        {"object": "whatsapp_business_account", "entry": "x"},
        envelope({"id": "wamid.x", "type": "text"}),  # no sender
        envelope(message("hi", bsuid="not a bsuid", phone="abc")),
        envelope(message({"type": "reaction"})),
        envelope(message({"type": "system"})),
        envelope(message("hi"), number="someone-elses-number"),
    ],
)
async def test_irrelevant_events_are_acknowledged_and_ignored(chat: Chat, body: Any) -> None:
    assert (await chat.post(body)).status_code == 200
    assert await rows(chat.api, WebhookEvent) == []


async def test_large_batches_are_accepted_but_not_unlimited(chat: Chat) -> None:
    padded = envelope(message("hi")) | {"padding": "x" * 500_000}
    assert (await chat.post(padded)).status_code == 200
    assert (await chat.post(b"x" * (4 * 1024 * 1024))).status_code == 413


async def test_a_repeated_delivery_is_answered_once(chat: Chat) -> None:
    body = envelope(message("hi", message_id="wamid.same"))
    for _ in range(3):
        assert (await chat.post(body)).status_code == 200
    await chat.worker.drain()
    assert (await chat.post(body)).status_code == 200
    await chat.worker.drain()
    assert len(chat.meta.sent) == 1
    assert len(await rows(chat.api, WebhookEvent)) == 1


async def test_saved_before_acknowledged_and_scrubbed_after(chat: Chat) -> None:
    await chat.post(envelope(message("hi")))
    [event] = await rows(chat.api, WebhookEvent)
    assert event.status == "pending" and event.payload["message"]["text"]["body"] == "hi"
    assert chat.meta.sent == []  # nothing is sent while Meta waits
    await chat.worker.drain()
    [event] = await rows(chat.api, WebhookEvent)
    assert (event.status, event.payload) == ("processed", None)


# --- identity and registration ---


async def test_first_contact_creates_a_seeker_and_welcomes(chat: Chat) -> None:
    replies = await chat.say("I need a flat")
    assert "Welcome" in bodies(replies)
    [user] = await rows(chat.api, User)
    assert (user.whatsapp_user_id, user.phone_e164) == (BSUID, f"+{PHONE}")
    assert (user.role, user.display_name) == ("seeker", "Ada")
    assert chat.meta.sent[0]["recipient"] == BSUID and "to" not in chat.meta.sent[0]
    assert chat.meta.sent[0]["messaging_product"] == "whatsapp"
    assert chat.meta.headers[0]["authorization"] == "Bearer test-token"
    assert chat.meta.urls[0] == f"https://graph.test/v27.0/{PHONE_ID}/messages"


async def test_people_without_a_shared_number_are_served(chat: Chat) -> None:
    await chat.say("hi", phone=None)
    [user] = await rows(chat.api, User)
    assert user.phone_e164 is None and chat.meta.sent[0]["recipient"] == BSUID


async def test_a_number_without_a_user_id_is_replied_to_by_number(chat: Chat) -> None:
    await chat.say("hi", bsuid=None)
    assert chat.meta.sent[0]["to"] == f"+{PHONE}"


async def test_a_number_held_by_another_account_does_not_block_the_sender(chat: Chat) -> None:
    async with chat.api.db() as db:
        db.add(User(phone_e164=f"+{PHONE}", display_name="Old", role="seeker"))
        db.add(
            User(
                whatsapp_user_id="NG.other",
                phone_e164="+2348039999999",
                display_name="Other",
                role="seeker",
            )
        )
        await db.commit()
    # "Other" now writes from a number that belongs to a phone-only account.
    replies = await chat.say("hi", bsuid="NG.other")
    assert replies and replies[0]["recipient"] == "NG.other"


@pytest.mark.parametrize(("role", "business"), [("owner", None), ("agent", "Ada Homes")])
async def test_registering_as_a_provider(chat: Chat, role: str, business: str | None) -> None:
    await chat.say("hi")
    assert "How will you use" in bodies(await chat.say("#menu:register"))
    assert "What name" in bodies(await chat.say(f"#role:{role}"))
    replies = await chat.say("Ada Obi")
    if business:
        assert "business name" in bodies(replies)
        replies = await chat.say(business)
    assert "You are registered" in bodies(replies) and "not available yet" in bodies(replies)
    [user] = await rows(chat.api, User)
    [agent] = await rows(chat.api, Agent)
    assert (user.role, user.display_name, agent.business_name) == (role, "Ada Obi", business)
    assert agent.identity_status == "unverified"
    assert "already registered" in bodies(await chat.say("#menu:register"))


async def test_registering_as_a_seeker_creates_no_provider(chat: Chat) -> None:
    for text in ("hi", "#menu:register", "#role:seeker"):
        await chat.say(text)
    assert "between 2 and 100" in bodies(await chat.say("A"))
    await chat.say("Ada Obi")
    [user] = await rows(chat.api, User)
    assert (user.role, user.display_name) == ("seeker", "Ada Obi")
    assert await rows(chat.api, Agent) == []


async def test_a_role_cannot_be_chosen_by_text_outside_registration(chat: Chat) -> None:
    for text in ("hi", "#role:agent", "agent"):
        await chat.say(text)
    [user] = await rows(chat.api, User)
    assert user.role == "seeker"


async def test_stop_is_acknowledged_without_a_menu(chat: Chat) -> None:
    await chat.say("hi")
    await chat.say("#menu:search")
    replies = await chat.say("STOP")
    assert [r["type"] for r in replies] == ["text"] and "only message you" in bodies(replies)
    [conversation] = await rows(chat.api, Conversation)
    assert (conversation.state, conversation.context) == ("menu", {})


async def test_suspended_accounts_get_no_service(chat: Chat) -> None:
    await chat.say("hi")
    async with chat.api.db() as db:
        await db.execute(update(User).values(status="suspended"))
        await db.commit()
    assert bodies(await chat.say("#menu:search")) == "This account is suspended."


# --- finding property ---


async def test_guided_search_applies_every_answer(chat: Chat) -> None:
    owner = await provider(chat.api)
    match = await publish(chat.api, owner, title="The right one")
    await publish(chat.api, owner, title="Too dear", price="9000000")
    await publish(chat.api, owner, title="Too small", property={"bedrooms": 1})
    await publish(
        chat.api, owner, title="For sale", transaction_type="sale", payment_frequency="one_off"
    )
    elsewhere = {
        "location": {"state": "Oyo", "lga": "Ibadan North", "city": "Ibadan"},
        "latitude": 7.4,
        "longitude": 3.9,
    }
    await publish(chat.api, owner, title="Other state", property=elsewhere)
    assert match

    await chat.say("hi")
    assert "rent, buy or lease" in bodies(await chat.say("#menu:search"))
    asked = await chat.say("#type:rent")
    assert asked[0]["interactive"]["type"] == "location_request_message"
    assert "per year" in bodies(await chat.say("in LEKKI"))
    assert "How many bedrooms" in bodies(await chat.say("4m"))
    text = bodies(await chat.say("#beds:2"))
    assert "The right one" in text and "₦3,500,000 per year" in text and "Showing 1 of 1" in text
    for other in ("Too dear", "Too small", "For sale", "Other state"):
        assert other not in text
    assert "Secret Close" not in text


async def test_typed_answers_work_without_buttons(chat: Chat) -> None:
    owner = await provider(chat.api)
    await publish(chat.api, owner)
    for text in ("hi", "search", "rent", "lagos", "300k per month", "2"):
        replies = await chat.say(text)
    assert "Showing 1 of 1" in bodies(replies)


async def test_shared_location_searches_nearby_and_is_stored_rounded(chat: Chat) -> None:
    owner = await provider(chat.api)
    await publish(chat.api, owner)
    for content in ("hi", "#menu:search", "#type:rent"):
        await chat.say(content)
    await chat.say((6.4512345, 3.4712345))
    await chat.say("skip")
    text = bodies(await chat.say("#beds:0"))
    assert "km away" in text
    [conversation] = await rows(chat.api, Conversation)
    assert conversation.context["place"] == {"latitude": 6.451, "longitude": 3.471}
    assert all(
        "6.45" not in json.dumps(m.payload)
        for m in await rows(chat.api, ConversationMessage)
        if m.direction == "inbound"
    )


async def test_more_results_come_three_at_a_time(chat: Chat) -> None:
    owner = await provider(chat.api)
    for number in range(4):
        await publish(chat.api, owner, title=f"Flat number {number}")
    for text in ("hi", "#menu:search", "#type:rent", "anywhere", "skip"):
        await chat.say(text)
    first = await chat.say("#beds:0")
    assert len(first) == 4 and "Showing 3 of 4" in bodies(first)
    assert "results:more" in json.dumps(first[-1])
    second = await chat.say("#results:more")
    assert len(second) == 2 and "Showing 4 of 4" in bodies(second)
    assert "results:more" not in json.dumps(second[-1])
    shown = bodies(first) + bodies(second)
    assert all(shown.count(f"Flat number {n}") == 1 for n in range(4))
    assert "last of them" in bodies(await chat.say("more"))


async def test_bad_answers_are_asked_again(chat: Chat) -> None:
    for text in ("hi", "#menu:search"):
        await chat.say(text)
    assert "rent, buy" not in bodies(await chat.say("#type:rent"))
    assert "don't know of any property" in bodies(await chat.say("Atlantis"))
    await chat.say("anywhere")
    assert "didn't understand" in bodies(await chat.say("cheap"))
    await chat.say("2m")
    assert "How many bedrooms" in bodies(await chat.say("#beds:99"))
    assert "Nothing matches" in bodies(await chat.say("#beds:5"))
    assert "can only read" in bodies(await chat.say({"type": "audio"}))


async def test_old_buttons_never_break_the_conversation(chat: Chat) -> None:
    await chat.say("hi")
    for stale in ("#results:more", "#beds:2"):
        assert "rent, buy or lease" in bodies(await chat.say(stale))
    assert "Welcome" not in bodies(await chat.say("#menu:home"))
    assert "find property" in bodies(await chat.say("#nonsense"))


async def test_pictures_are_sent_only_from_https_storage(
    api_settings: dict[str, Any], storage_settings: dict[str, Any]
) -> None:
    for endpoint, kind in (("https://media.test", "image"), (None, "text")):
        settings = make_settings(
            **api_settings, **storage_settings, **CONFIG, storage_public_endpoint=endpoint
        )
        async with running_api(settings) as api:
            async for chat in chat_on(api):
                if kind == "image":
                    owner = await provider(api)
                    listing = await publish(api, owner)
                    detail = (await owner.get(f"/api/v1/listings/{listing}")).json()
                    upload = await owner.post(
                        f"/api/v1/properties/{detail['property_id']}/images",
                        files={"file": ("a.png", picture("PNG"), "image/png")},
                    )
                    assert upload.status_code == 201, upload.text
                    await approve(api, listing)  # a new photograph goes back to review
                sender = {"bsuid": f"NG.{kind}", "phone": None}
                for text in ("hi", "#menu:search", "#type:rent", "anywhere", "skip"):
                    await chat.say(text, **sender)
                replies = await chat.say("#beds:0", **sender)
                assert replies[0]["type"] == kind
                if kind == "image":
                    assert replies[0]["image"]["link"].startswith("https://media.test/")
                    assert LISTING["title"] in replies[0]["image"]["caption"]


# --- ordering, windows, failures ---


async def test_messages_in_one_batch_are_answered_in_order(chat: Chat) -> None:
    await chat.say("hi")
    batch = [message(t) for t in ("#menu:search", "#type:rent", "anywhere", "2m", "#beds:0")]
    await chat.post(envelope(*batch))
    await chat.worker.drain()
    text = bodies(chat.meta.sent[1:])
    order = ["rent, buy", "Where?", "maximum budget", "How many", "Nothing matches"]
    assert [text.index(part) for part in order] == sorted(text.index(part) for part in order)


async def test_a_later_message_waits_for_an_earlier_one(chat: Chat) -> None:
    await chat.post(envelope(message("first")))
    await chat.post(envelope(message("second")))
    async with chat.api.db() as db:  # the first is being handled elsewhere
        first = await db.scalar(select(WebhookEvent).order_by(WebhookEvent.seq).limit(1))
        assert first is not None
        first.next_attempt_at = datetime.now(UTC) + timedelta(minutes=1)
        await db.commit()
    await chat.worker.drain()
    assert chat.meta.sent == []
    await chat.post(envelope(message("hi", bsuid="NG.someoneelse", phone=None)))
    await chat.worker.drain()
    assert len(chat.meta.sent) == 1  # other people are not held up


async def test_old_messages_are_not_answered(chat: Chat) -> None:
    old = message("hi", at=datetime.now(UTC) - timedelta(hours=25))
    await chat.post(envelope(old))
    await chat.worker.drain()
    assert chat.meta.sent == []
    assert await rows(chat.api, ConversationMessage) == []  # not even queued


async def test_a_reply_is_never_sent_after_the_24_hour_window(chat: Chat) -> None:
    await chat.post(envelope(message("hi")))
    state = chat.api.app.state
    await service.process_next_event(state.session_factory, state.redis, None, state.settings)
    async with chat.api.db() as db:
        await db.execute(
            update(Conversation).values(last_inbound_at=datetime.now(UTC) - timedelta(hours=25))
        )
        await db.commit()
    await chat.worker.drain()
    assert chat.meta.sent == []
    [reply] = [m for m in await rows(chat.api, ConversationMessage) if m.direction == "outbound"]
    assert (reply.status, reply.error_code) == ("failed", "window_closed")


async def test_flooding_stops_replies(api_settings: dict[str, Any]) -> None:
    settings = make_settings(**api_settings, **CONFIG, whatsapp_rate_limit_per_sender=2)
    async with running_api(settings) as api:
        async for chat in chat_on(api):
            for _ in range(5):
                await chat.say("hi")
            assert len(chat.meta.sent) == 2


async def outbound(api: Api) -> list[ConversationMessage]:
    found = await rows(api, ConversationMessage)
    return sorted((m for m in found if m.direction == "outbound"), key=lambda m: m.seq)


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("down"),
        (500, {}),
        (429, {"error": {"code": 130429}}),
        (400, {"error": {"code": 131056}}),
    ],
)
async def test_safe_failures_are_retried_in_order(chat: Chat, failure: Any) -> None:
    for content in ("hi", "#menu:search"):
        await chat.say(content)
    for content in ("#type:rent", "anywhere", "skip"):
        await chat.say(content)
    chat.meta.failures = [failure]
    assert await chat.say("#beds:0") == []
    await chat.say("menu")  # queued behind the one that is waiting
    assert "find property" not in bodies(chat.meta.sent[-1:])
    await make_due(chat.api)
    before = len(chat.meta.sent)
    await chat.worker.drain()
    later = chat.meta.sent[before:]
    assert "Nothing matches" in bodies(later[:1]) and "find property" in bodies(later[1:])


async def test_retries_stop_eventually(chat: Chat) -> None:
    chat.meta.failures = [(503, {})] * 10
    await chat.say("hi")
    for _ in range(8):
        await make_due(chat.api)
        await chat.worker.drain()
    [reply] = await outbound(chat.api)
    assert (reply.status, reply.attempts) == ("failed", service.MAX_ATTEMPTS)


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (httpx.ReadTimeout("slow"), "unknown"),  # may have arrived: never resend
        (httpx.RemoteProtocolError("cut"), "unknown"),
        ((200, {"unexpected": True}), "unknown"),
        ((400, {"error": {"code": 131026}}), "failed"),
    ],
)
async def test_failures_that_must_not_be_retried(chat: Chat, failure: Any, status: str) -> None:
    chat.meta.failures = [failure]
    await chat.say("hi")
    await make_due(chat.api)
    await chat.worker.drain()
    [reply] = await outbound(chat.api)
    assert (reply.status, reply.attempts, chat.meta.sent) == (status, 1, [])


async def test_an_interrupted_send_is_not_repeated(chat: Chat) -> None:
    await chat.post(envelope(message("hi")))
    state = chat.api.app.state
    await service.process_next_event(state.session_factory, state.redis, None, state.settings)
    async with chat.api.db() as db:  # the process died while sending
        await db.execute(
            update(ConversationMessage)
            .where(ConversationMessage.direction == "outbound")
            .values(status="sending")
        )
        await db.commit()
    await make_due(chat.api)
    await chat.worker.drain()
    [reply] = await outbound(chat.api)
    assert (reply.status, chat.meta.sent) == ("unknown", [])


async def test_delivery_reports_only_move_forward(chat: Chat) -> None:
    await chat.say("hi")
    [reply] = await outbound(chat.api)
    for name, expected in [("read", "read"), ("delivered", "read"), ("failed", "read")]:
        report = {"id": reply.wa_message_id, "status": name}
        assert (await chat.post(envelope(statuses=[report]))).status_code == 200
        assert (await outbound(chat.api))[0].status == expected
    await chat.say("menu")
    second = (await outbound(chat.api))[1]
    failure = {"id": second.wa_message_id, "status": "failed", "errors": [{"code": 131047}]}
    await chat.post(envelope(statuses=[failure, {"id": "wamid.unknown", "status": "sent"}]))
    second = (await outbound(chat.api))[1]
    assert (second.status, second.error_code) == ("failed", "131047")


async def test_a_processing_error_is_retried_then_abandoned(
    chat: Chat, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real = flow.welcome

    def broken(prefix: str = "") -> Any:
        raise RuntimeError("my private message text")

    monkeypatch.setattr(flow, "welcome", broken)
    await chat.say("hi")
    [event] = await rows(chat.api, WebhookEvent)
    assert (event.status, event.attempts) == ("pending", 1) and event.payload
    assert "RuntimeError" in caplog.text and "private" not in caplog.text
    assert await rows(chat.api, ConversationMessage) == []  # nothing half-saved
    for _ in range(service.MAX_ATTEMPTS - 1):
        await make_due(chat.api)
        await chat.worker.drain()
    [event] = await rows(chat.api, WebhookEvent)
    assert (event.status, event.payload) == ("failed", None)
    monkeypatch.setattr(flow, "welcome", real)
    assert await chat.say("hello")  # the sender is not stuck behind it


async def test_the_running_app_answers_on_its_own(
    api_settings: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio  # noqa: PLC0415

    meta = Meta()
    original = WhatsAppClient.__init__

    def mocked(self: WhatsAppClient, settings: Any) -> None:
        original(self, settings, transport=httpx.MockTransport(meta.handle))

    monkeypatch.setattr(WhatsAppClient, "__init__", mocked)
    values = CONFIG | {"whatsapp_worker_enabled": True}
    async with running_api(make_settings(**api_settings, **values)) as api:
        chat = Chat(api, meta, api.app.state.whatsapp_worker)
        await chat.post(envelope(message("hi", message_id=f"wamid.{uuid.uuid4().hex}")))
        for _ in range(100):
            if meta.sent:
                break
            await asyncio.sleep(0.05)
        assert "Welcome" in bodies(meta.sent)


async def test_console_demo_shows_samples_and_keeps_nothing(
    api: Api, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typed = iter(["1", "1", "lekki", "3m", "1"])

    def fake_input(_: str) -> str:
        try:
            return next(typed)
        except StopIteration:
            raise KeyboardInterrupt from None  # Ctrl+C ends the chat quietly

    monkeypatch.setattr("builtins.input", fake_input)
    await console.chat(api.app.state.session_factory, None, samples=True)
    output = capsys.readouterr().out
    assert "SAMPLE: 2 bedroom apartment in Lekki" in output and "Showing 1 of 1" in output
    assert await rows(api, User) == [] and await rows(api, Conversation) == []


# --- smaller pieces ---


@pytest.mark.parametrize(
    ("typed", "amount"),
    [
        ("2.5m", 2_500_000),
        ("₦2,500,000", 2_500_000),
        ("800k", 800_000),
        ("1.2 million naira", 1_200_000),
        ("ngn 900000", 900_000),
        ("1b", 1_000_000_000),
        ("300k per month", 3_600_000),
        ("300k/month", 3_600_000),
        ("300k monthly", 3_600_000),
        ("300k pm", 3_600_000),
        ("4m per year", 4_000_000),
        ("5", None),
        ("2,50", None),
        ("-4m", None),
        ("lots", None),
        ("9999999999999999", None),
    ],
)
def test_budget_parsing(typed: str, amount: int | None) -> None:
    assert parse_budget(typed) == amount


def test_production_refuses_to_send_the_token_over_http() -> None:
    with pytest.raises(ValueError, match="https"):
        make_settings(app_env="production", whatsapp_api_base="http://graph.test")
