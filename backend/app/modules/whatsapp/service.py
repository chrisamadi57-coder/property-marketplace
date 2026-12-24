"""Saving webhook events, answering them, and sending the answers.

The database is the queue, so nothing is lost if the process stops:

* an event is committed before Meta is told it was received;
* one person's messages are answered strictly in order;
* a reply and the new conversation state are saved together, then sent;
* a send interrupted midway is marked "unknown" and never repeated.
"""

import logging
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.core.errors import RateLimited
from app.modules.authentication import rate_limit
from app.modules.conversations import flow
from app.modules.conversations import messages as say
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.media.storage import ObjectStorage
from app.modules.notifications import service as consent
from app.modules.users import service as users
from app.modules.users.models import User, UserStatus
from app.modules.whatsapp import payload
from app.modules.whatsapp.client import SendFailed, WhatsAppClient
from app.modules.whatsapp.models import WebhookEvent

log = logging.getLogger(__name__)

PROVIDER = "whatsapp"
WINDOW = timedelta(hours=24)
MAX_ATTEMPTS = 5
# Seconds before attempts 2 to 5.
BACKOFF = (5, 30, 120, 600)
LEASE = timedelta(seconds=60)
_RANK = {"sending": 0, "unknown": 0, "sent": 1, "delivered": 2, "read": 3}


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=BACKOFF[min(attempts, len(BACKOFF)) - 1])


async def record(
    session: AsyncSession,
    inbound: list[payload.InboundMessage],
    statuses: list[payload.DeliveryStatus],
) -> int:
    """Commit new messages and apply delivery reports. Returns how many messages were new."""
    added = 0
    for item in inbound:
        result = await session.execute(
            insert(WebhookEvent)
            .values(
                provider=PROVIDER,
                event_key=item.message_id,
                sender=item.sender,
                payload={
                    "bsuid": item.bsuid,
                    "phone": item.phone,
                    "name": item.name,
                    "timestamp": item.timestamp,
                    "message": item.message,
                },
            )
            .on_conflict_do_nothing(index_elements=["provider", "event_key"])
            .returning(WebhookEvent.id)
        )
        added += len(result.all())
    for status in statuses:
        await _apply_status(session, status)
    await session.commit()
    return added


async def _apply_status(session: AsyncSession, status: payload.DeliveryStatus) -> None:
    message = await session.scalar(
        select(ConversationMessage)
        .where(
            ConversationMessage.wa_message_id == status.message_id,
            ConversationMessage.direction == "outbound",
        )
        .with_for_update()
    )
    if message is None:
        return
    if status.status == "failed":
        if message.status not in ("delivered", "read"):
            message.status, message.error_code = "failed", status.error_code
    elif _RANK[status.status] > _RANK.get(message.status, 99):  # reports arrive out of order
        message.status = status.status


async def _claim_event(session: AsyncSession) -> WebhookEvent | None:
    earlier = aliased(WebhookEvent)
    now = datetime.now(UTC)
    event = await session.scalar(
        select(WebhookEvent)
        .where(
            WebhookEvent.status == "pending",
            WebhookEvent.next_attempt_at <= now,
            ~exists().where(
                earlier.status == "pending",
                earlier.sender == WebhookEvent.sender,
                earlier.seq < WebhookEvent.seq,
            ),
        )
        .order_by(WebhookEvent.seq)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if event is None:
        return None
    event.attempts += 1
    event.next_attempt_at = now + LEASE
    await session.commit()
    return event


async def process_next_event(
    sessions: async_sessionmaker[AsyncSession],
    redis: Redis,
    storage: ObjectStorage | None,
    settings: Settings,
) -> bool:
    """Answer the oldest waiting message. False when there is nothing to do."""
    async with sessions() as session:
        event = await _claim_event(session)
    if event is None:
        return False
    try:
        async with sessions() as session:
            await _answer(session, redis, storage, settings, event)
    except Exception as exc:
        # No traceback or message: either could repeat what the person wrote.
        log.error("webhook event %s failed: %s", event.id, type(exc).__name__)
        async with sessions() as session:
            values: dict[str, object] = {
                "next_attempt_at": datetime.now(UTC) + _backoff(event.attempts)
            }
            if event.attempts >= MAX_ATTEMPTS:
                values |= {"status": "failed", "processed_at": func.now(), "payload": None}
            await session.execute(
                update(WebhookEvent)
                .where(WebhookEvent.id == event.id, WebhookEvent.status == "pending")
                .values(values)
            )
            await session.commit()
    return True


async def _answer(
    session: AsyncSession,
    redis: Redis,
    storage: ObjectStorage | None,
    settings: Settings,
    claimed: WebhookEvent,
) -> None:
    data = claimed.payload or {}
    user = await users.get_or_create_whatsapp_sender(
        session,
        whatsapp_user_id=data.get("bsuid"),
        phone_e164=data.get("phone"),
        display_name=data.get("name") or "",
    )
    # From here on, one transaction.
    event = await session.get(WebhookEvent, claimed.id, with_for_update=True)
    if event is None or event.status != "pending" or event.attempts != claimed.attempts:
        return  # another worker took over after our lease ran out

    received = datetime.fromtimestamp(data.get("timestamp") or 0, UTC)
    # Meta's clock, but never in the future.
    received = min(received, datetime.now(UTC))
    stale = datetime.now(UTC) - received >= WINDOW
    try:
        await rate_limit.hit(
            redis,
            prefix=settings.redis_key_prefix,
            scope="whatsapp",
            subject=event.sender,
            limit=settings.whatsapp_rate_limit_per_sender,
            window=60,
        )
        flooding = False
    except RateLimited:
        flooding = True

    if not stale and not flooding:
        await _reply(session, storage, user, data, received, settings.max_saved_searches_per_user)
    event.status, event.processed_at, event.payload = "processed", datetime.now(UTC), None
    await session.commit()


async def _reply(
    session: AsyncSession,
    storage: ObjectStorage | None,
    user: User,
    data: dict[str, object],
    received: datetime,
    max_saved_searches: int,
) -> None:
    await session.execute(
        insert(Conversation)
        .values(user_id=user.id)
        .on_conflict_do_nothing(index_elements=["user_id"])
    )
    conversation = await session.scalar(
        select(Conversation).where(Conversation.user_id == user.id).with_for_update()
    )
    assert conversation is not None  # noqa: S101 - inserted above
    first = conversation.last_inbound_at is None
    conversation.last_inbound_at = max(received, conversation.last_inbound_at or received)

    message = data["message"]
    assert isinstance(message, dict)  # noqa: S101 - stored by record()
    incoming = payload.incoming(message)
    session.add(
        ConversationMessage(
            conversation_id=conversation.id,
            direction="inbound",
            wa_message_id=message["id"],
            type=incoming.kind,
            # A shared position is not kept here; the search stores a rounded copy.
            payload={"text": incoming.text, "reply_id": incoming.reply_id},
            status="received",
        )
    )

    if user.status != UserStatus.ACTIVE:
        replies = [say.text("This account is suspended.")]
    elif first:
        # Whatever was typed first, start with what the service is.
        replies = [flow.welcome("Welcome! ")]
    else:
        replies = await flow.respond(
            session, storage, conversation, user, incoming, max_saved_searches
        )

    for reply in replies:
        session.add(
            ConversationMessage(
                conversation_id=conversation.id,
                direction="outbound",
                type=reply["type"],
                payload=reply,
                status="queued",
            )
        )
        await session.flush()  # keeps the sequence in speaking order


async def _claim_reply(
    session: AsyncSession,
) -> tuple[ConversationMessage, Conversation, User] | None:
    now = datetime.now(UTC)
    # A send that never reported back may or may not have gone out.
    await session.execute(
        update(ConversationMessage)
        .where(ConversationMessage.status == "sending", ConversationMessage.next_attempt_at < now)
        .values(status="unknown", error_code="interrupted")
    )
    earlier = aliased(ConversationMessage)
    message = await session.scalar(
        select(ConversationMessage)
        .where(
            ConversationMessage.status == "queued",
            ConversationMessage.next_attempt_at <= now,
            ~exists().where(
                earlier.conversation_id == ConversationMessage.conversation_id,
                earlier.status.in_(("queued", "sending")),
                earlier.seq < ConversationMessage.seq,
            ),
        )
        .order_by(ConversationMessage.seq)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if message is None:
        await session.commit()
        return None
    conversation = await session.get_one(Conversation, message.conversation_id)
    user = await session.get_one(User, conversation.user_id)
    message.status, message.next_attempt_at = "sending", now + LEASE
    message.attempts += 1
    await session.commit()
    return message, conversation, user


def _template(settings: Settings, count: int) -> dict[str, object]:
    return {
        "type": "template",
        "template": {
            "name": settings.whatsapp_alert_template,
            "language": {"code": settings.whatsapp_alert_template_language},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": str(count)}]}],
        },
    }


async def send_next_reply(
    sessions: async_sessionmaker[AsyncSession], client: WhatsAppClient, settings: Settings
) -> bool:
    async with sessions() as session:
        claimed = await _claim_reply(session)
    if claimed is None:
        return False
    message, conversation, user = claimed
    values: dict[str, object] = {}
    recipient = (
        {"recipient": user.whatsapp_user_id}
        if user.whatsapp_user_id
        else {"to": user.phone_e164 or ""}
    )
    last = conversation.last_inbound_at
    is_open = last is not None and datetime.now(UTC) - last < WINDOW
    body = message.payload
    refused = None
    if message.alert_count is not None:
        # Permission may have been withdrawn since the alert was queued.
        async with sessions() as session:
            allowed = await consent.has_consent(session, user)
        if not allowed or user.status != UserStatus.ACTIVE:
            refused = "opted_out"
        elif not is_open and settings.whatsapp_alert_template:
            body, is_open = _template(settings, message.alert_count), True
    if refused or not is_open:
        values = {"status": "failed", "error_code": refused or "window_closed"}
    else:
        try:
            message_id = await client.send(recipient, body)
            values = {"status": "sent", "wa_message_id": message_id, "error_code": None}
        except SendFailed as exc:
            status = exc.outcome
            if status == "retry":
                status = "queued" if message.attempts < MAX_ATTEMPTS else "failed"
            values = {
                "status": status,
                "error_code": exc.code,
                "next_attempt_at": datetime.now(UTC) + _backoff(message.attempts),
            }
            log.warning("message %s not sent: %s %s", message.id, exc.outcome, exc.code)
    async with sessions() as session:
        await session.execute(
            update(ConversationMessage).where(ConversationMessage.id == message.id).values(values)
        )
        await session.commit()
    return True
