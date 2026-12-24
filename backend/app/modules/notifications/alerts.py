"""Queues WhatsApp messages about new matches.

One message per person per run covers all their due searches. A match is stamped in the same
transaction that queues the message, so it is never announced twice. The message then goes through
the ordinary send queue, which checks consent again just before sending.

Daily and weekly summaries are due at 08:00 in Lagos (Mondays for weekly). Instead of firing at
that moment, each run takes what was matched before the latest such time, so a late run catches up.
"""

import uuid
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.modules.conversations import messages as say
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.listings.models import Listing
from app.modules.listings.service import public_conditions
from app.modules.matching.models import ListingMatch
from app.modules.notifications import service as consent
from app.modules.saved_searches import service as saved_searches
from app.modules.saved_searches.models import SavedSearch
from app.modules.search import service as search
from app.modules.users.models import User, UserStatus

LAGOS = timezone(timedelta(hours=1))  # no daylight saving
SEND_HOUR = 8
# Older news is not announced: long enough for a weekly summary that runs a day late.
MAX_AGE = timedelta(days=8)
WINDOW = timedelta(hours=24)
# Leaves the send queue time to deliver a free-form message before the window closes.
MARGIN = timedelta(minutes=30)
BATCH = 500


def latest_slot(now: datetime, *, weekly: bool) -> datetime:
    """The most recent time a summary became due."""
    local = now.astimezone(LAGOS)
    slot = local.replace(hour=SEND_HOUR, minute=0, second=0, microsecond=0)
    if weekly:
        slot -= timedelta(days=slot.weekday())
    if slot > local:
        slot -= timedelta(days=7 if weekly else 1)
    return slot


def _due(now: datetime) -> list[ColumnElement[bool]]:
    return [
        ListingMatch.alerted_at.is_(None),
        ListingMatch.seen_at.is_(None),
        ListingMatch.matched_at > now - MAX_AGE,
        SavedSearch.status == "active",
        or_(
            and_(SavedSearch.frequency == "instant", ListingMatch.matched_at <= now),
            and_(
                SavedSearch.frequency == "daily",
                ListingMatch.matched_at < latest_slot(now, weekly=False),
            ),
            and_(
                SavedSearch.frequency == "weekly",
                ListingMatch.matched_at < latest_slot(now, weekly=True),
            ),
        ),
    ]


def _message(total: int, lines: list[str]) -> say.Message:
    noun = "new match" if total == 1 else "new matches"
    return say.buttons(
        f"You have {total} {noun} for your saved searches.\n\n" + "\n".join(lines),
        [("menu:alerts", "My alerts"), ("alerts:stop", "Stop alerts")],
    )


async def _queue_for(
    session: AsyncSession, user_id: uuid.UUID, now: datetime, *, has_template: bool
) -> bool:
    # The lock makes overlapping runs take turns, so the second finds the matches stamped.
    conversation = await session.scalar(
        select(Conversation).where(Conversation.user_id == user_id).with_for_update()
    )
    if conversation is None or conversation.last_inbound_at is None:
        return False
    # Without an approved template only an open window can be used; the matches wait.
    if not has_template and now - conversation.last_inbound_at >= WINDOW - MARGIN:
        return False
    statement = search.joined(
        select(ListingMatch.id, SavedSearch.id)
        .select_from(ListingMatch)
        .join(SavedSearch, SavedSearch.id == ListingMatch.saved_search_id)
        .join(Listing, Listing.id == ListingMatch.listing_id),
        [*public_conditions(), *_due(now), SavedSearch.user_id == user_id],
    )
    rows = (await session.execute(statement)).all()
    if not rows:
        return False
    counts: dict[uuid.UUID, int] = {}
    for _, saved_id in rows:
        counts[saved_id] = counts.get(saved_id, 0) + 1
    lines = []
    for saved_id, count in counts.items():
        saved = await session.get_one(SavedSearch, saved_id)
        lines.append(f"• {saved_searches.title(saved)}: {count}")
    message = _message(len(rows), lines)
    session.add(
        ConversationMessage(
            conversation_id=conversation.id,
            direction="outbound",
            type=message["type"],
            payload=message,
            status="queued",
            alert_count=len(rows),
        )
    )
    await session.execute(
        update(ListingMatch)
        .where(ListingMatch.id.in_([match_id for match_id, _ in rows]))
        .values(alerted_at=now)
    )
    return True


async def queue_due(
    sessions: async_sessionmaker[AsyncSession], settings: Settings, now: datetime | None = None
) -> int:
    """Queue one message for each person with something due. Returns how many were queued."""
    if not (settings.whatsapp_access_token and settings.whatsapp_phone_number_id):
        return 0  # nothing could be sent
    now = now or datetime.now(UTC)
    has_template = bool(settings.whatsapp_alert_template)
    async with sessions() as session:
        statement = (
            select(SavedSearch.user_id)
            .join(ListingMatch, ListingMatch.saved_search_id == SavedSearch.id)
            .join(User, User.id == SavedSearch.user_id)
            .join(Conversation, Conversation.user_id == SavedSearch.user_id)
            .where(
                *_due(now),
                User.status == UserStatus.ACTIVE,
                exists().where(*consent.current(SavedSearch.user_id)),
            )
        )
        if not has_template:
            statement = statement.where(Conversation.last_inbound_at > now - WINDOW + MARGIN)
        # Oldest news first, so nobody is left behind when there are more than one batch.
        statement = (
            statement.group_by(SavedSearch.user_id)
            .order_by(func.min(ListingMatch.matched_at))
            .limit(BATCH)
        )
        users = (await session.scalars(statement)).all()
    queued = 0
    for user_id in users:
        async with sessions() as session:
            queued += await _queue_for(session, user_id, now, has_template=has_template)
            await session.commit()
    return queued
