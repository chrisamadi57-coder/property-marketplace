"""The saved-search part of the chat. Part of the caller's transaction."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules.conversations import messages as say
from app.modules.conversations.listing_text import listing_message
from app.modules.conversations.messages import Message
from app.modules.media.storage import ObjectStorage
from app.modules.notifications import service as consent
from app.modules.saved_searches import service as saved_searches
from app.modules.saved_searches.schemas import Frequency
from app.modules.search.schemas import SearchCriteria
from app.modules.users.models import User

ACTIONS = ("alert", "pause", "resume", "delete")
PAGE = 3
_HOW_OFTEN = {"instant": "as they come", "daily": "daily", "weekly": "weekly"}


def ask_frequency() -> Message:
    return say.buttons(
        "How often should we tell you about new matches? Daily and weekly summaries come at "
        "8am (weekly on Mondays). By choosing, you agree to get WhatsApp messages about this "
        "search. Send 'stop' at any time to end them.",
        [("freq:instant", "As they come"), ("freq:daily", "Daily"), ("freq:weekly", "Weekly")],
    )


def _after(body: str) -> Message:
    return say.buttons(
        body,
        [("menu:alerts", "My alerts"), ("menu:search", "New search"), ("menu:home", "Menu")],
    )


async def save(
    session: AsyncSession, user: User, criteria: SearchCriteria, frequency: Frequency, limit: int
) -> list[Message]:
    try:
        saved = await saved_searches.save(session, user, criteria, frequency, limit)
    except Conflict:
        return [_after(f"You already have {limit} saved searches. Delete one to add another.")]
    await consent.grant(session, user, source="saved_search")
    return [
        _after(
            f"Saved: {saved_searches.summary(saved)}.\n\nWe'll message you about new "
            "matches. You can also open 'My alerts' at any time."
        )
    ]


async def overview(session: AsyncSession, user: User) -> list[Message]:
    found = await saved_searches.list_own(session, user)
    if not found:
        return [
            say.buttons(
                "You have no saved searches. Search, then choose 'Save search'.",
                [("menu:search", "Find property"), ("menu:home", "Menu")],
            )
        ]
    new = await saved_searches.new_counts(session, [s.id for s in found])
    choices = [(f"alert:{s.id}", saved_searches.title(s)) for s in found]
    details = [
        ("Paused" if s.status == "paused" else f"{new.get(s.id, 0)} new")
        + f" · {saved_searches.details(s)}"
        for s in found
    ]
    return [say.menu_list("Your saved searches.", "Saved searches", choices, details)]


async def act(
    session: AsyncSession,
    storage: ObjectStorage | None,
    user: User,
    action: str,
    target: str,
) -> list[Message]:
    try:
        saved = await saved_searches.get_own(session, user, uuid.UUID(target))
    except (ValueError, NotFound):
        return [_after("That saved search no longer exists.")]
    if action == "delete":
        await session.delete(saved)
        await session.flush()
        return [_after("Deleted.")]
    if action in ("pause", "resume"):
        saved.status = "paused" if action == "pause" else "active"
        if action == "resume":
            await consent.grant(session, user, source="saved_search")
        await session.flush()
        return [_after("Paused." if action == "pause" else "Resumed.")]

    matches = await saved_searches.matches(
        session, storage, saved, limit=PAGE, offset=0, unseen_only=True
    )
    replies = [listing_message(m.listing) for m in matches]
    await saved_searches.mark_seen(session, saved, [m.listing.id for m in matches])
    remaining = (await saved_searches.new_counts(session, [saved.id])).get(saved.id, 0)
    paused = saved.status == "paused"
    first = (f"alert:{saved.id}", "See more") if remaining else ("menu:home", "Menu")
    state = "Paused" if paused else f"Alerts {_HOW_OFTEN[saved.frequency]}"
    note = "" if replies else " No new matches since you last looked."
    replies.append(
        say.buttons(
            f"{saved_searches.summary(saved)}. {state}.{note}",
            [
                first,
                (f"resume:{saved.id}", "Resume") if paused else (f"pause:{saved.id}", "Pause"),
                (f"delete:{saved.id}", "Delete"),
            ],
        )
    )
    return replies


async def stop(session: AsyncSession, user: User) -> None:
    await consent.revoke(session, user)
    await saved_searches.pause_all(session, user)
