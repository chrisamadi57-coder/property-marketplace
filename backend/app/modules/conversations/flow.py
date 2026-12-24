"""The guided chat: what to say in reply to one message.

Menus and buttons only; free text is read just for place names, budgets and names. Everything
happens inside the caller's transaction.
"""

from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.agents.models import Agent
from app.modules.conversations import alerts
from app.modules.conversations import messages as say
from app.modules.conversations.listing_text import listing_message
from app.modules.conversations.messages import Message
from app.modules.conversations.models import Conversation
from app.modules.conversations.parsing import parse_budget
from app.modules.locations.models import Location
from app.modules.media.storage import ObjectStorage
from app.modules.saved_searches.schemas import FREQUENCIES, Frequency
from app.modules.search import service as search
from app.modules.search.schemas import SearchCriteria
from app.modules.users.models import PROVIDER_ROLES, Role, User

PAGE_SIZE = 3
MAX_PAGES = 100
GREETINGS = {"hi", "hello", "hey", "menu", "start", "restart", "cancel", "home"}
SKIP = {"skip", "any", "anywhere", "no", "none"}
TYPES = {"rent": "rent", "buy": "sale", "sale": "sale", "lease": "lease"}


@dataclass(frozen=True)
class Incoming:
    kind: str  # text, reply, location, other
    text: str = ""
    reply_id: str = ""
    latitude: float | None = None
    longitude: float | None = None


def welcome(prefix: str = "") -> Message:
    body = (
        f"{prefix}I can help you find property to rent, buy or lease.\n\n"
        "We keep your WhatsApp ID and your choices here to run this service."
    )
    return say.buttons(
        body,
        [
            ("menu:search", "Find property"),
            ("menu:alerts", "My alerts"),
            ("menu:register", "Register"),
        ],
    )


def _ask_type() -> Message:
    return say.buttons(
        "Are you looking to rent, buy or lease?",
        [("type:rent", "Rent"), ("type:sale", "Buy"), ("type:lease", "Lease")],
    )


def _ask_location() -> list[Message]:
    return [
        say.location_request(
            "Where? Type a neighbourhood, city or state (for example Lekki, Ikeja or Lagos), "
            "or share a location to search within 5 km. Reply 'anywhere' to skip."
        )
    ]


def _ask_budget(kind: str) -> Message:
    per_year = " per year" if kind != "sale" else ""
    return say.text(
        f"What is your maximum budget in naira{per_year}? For example 800k, 2.5m or "
        "2,500,000. Reply 'skip' for any price."
    )


def _ask_bedrooms() -> Message:
    choices = [("beds:0", "Any")] + [(f"beds:{n}", f"{n} or more") for n in range(1, 6)]
    return say.menu_list("How many bedrooms?", "Bedrooms", choices)


def _ask_role() -> Message:
    return say.buttons(
        "How will you use the service?",
        [("role:seeker", "I'm looking"), ("role:owner", "I own property"), ("role:agent", "Agent")],
    )


async def respond(
    session: AsyncSession,
    storage: ObjectStorage | None,
    conversation: Conversation,
    user: User,
    incoming: Incoming,
    max_saved_searches: int = 10,
) -> list[Message]:
    state = conversation.state
    context: dict[str, Any] = dict(conversation.context or {})
    words = " ".join(incoming.text.split())
    lowered = words.lower().strip(".!?")

    def move(to: str, **values: Any) -> None:
        conversation.state = to
        context.update(values)
        conversation.context = context

    def reset(to: str = "menu") -> None:
        context.clear()
        move(to)

    if incoming.kind == "other":
        return [say.text("I can only read text, menu choices and shared locations. Send 'menu'.")]

    reply = incoming.reply_id
    if (incoming.kind == "text" and lowered == "stop") or reply == "alerts:stop":
        reset()
        await alerts.stop(session, user)
        return [
            say.text(
                "Okay. Alerts are off and any saved searches are paused. We will only message "
                "you when you message us. Send 'menu' to return."
            )
        ]
    if incoming.kind == "text" and (lowered in GREETINGS):
        reset()
        return [welcome()]
    if reply == "menu:home":
        reset()
        return [welcome()]
    if reply == "menu:search" or (state == "menu" and lowered in {"find property", "search"}):
        reset("type")
        return [_ask_type()]
    if reply == "menu:register" or (state == "menu" and lowered == "register"):
        if user.role != Role.SEEKER:
            reset()
            return [welcome(f"You are already registered as: {user.role}.\n\n")]
        reset("role")
        return [_ask_role()]

    # Alerts invite this reply, whatever the person was last doing.
    typed_alerts = incoming.kind == "text" and lowered in {"my alerts", "alerts"}
    if reply == "menu:alerts" or typed_alerts:
        reset()
        return await alerts.overview(session, user)
    action, _, target = reply.partition(":")
    if action in alerts.ACTIONS:
        reset()
        return await alerts.act(session, storage, user, action, target)
    if reply == "search:save" or (state == "results" and lowered == "save"):
        if "page" not in context:
            reset("type")
            return [_ask_type()]
        move("frequency")
        return [alerts.ask_frequency()]
    if reply.startswith("freq:") or state == "frequency":
        if "page" not in context:
            reset("type")
            return [_ask_type()]
        frequency = reply.removeprefix("freq:") if reply else lowered
        if frequency not in FREQUENCIES:
            return [alerts.ask_frequency()]
        criteria = _criteria(context)
        reset()
        return await alerts.save(
            session, user, criteria, cast(Frequency, frequency), max_saved_searches
        )

    # Choices made with buttons work even from an older message.
    kind = reply.removeprefix("type:") if reply.startswith("type:") else None
    if state == "type" and incoming.kind == "text":
        kind = TYPES.get(lowered)
    if kind in TYPES.values():
        reset("location")
        context["type"] = kind
        move("location")
        return _ask_location()

    if state == "location" and "type" in context:
        if incoming.kind == "location":
            # Rounded: a search needs no more, and less is stored.
            place: dict[str, Any] = {
                "latitude": round(incoming.latitude or 0.0, 3),
                "longitude": round(incoming.longitude or 0.0, 3),
            }
        elif lowered in SKIP:
            place = {}
        else:
            found = await _find_place(session, lowered)
            if found is None:
                return [
                    say.text(
                        "I don't know of any property there yet. Check the spelling, try a "
                        "wider area such as the state, or reply 'anywhere'."
                    )
                ]
            place = found
        move("budget", place=place)
        return [_ask_budget(context["type"])]

    if state == "budget" and "type" in context:
        if lowered in SKIP:
            move("bedrooms", max_price=None)
            return [_ask_bedrooms()]
        amount = parse_budget(lowered)
        if amount is None:
            return [say.text("I didn't understand that amount. Try 800k or 2.5m, or 'skip'.")]
        move("bedrooms", max_price=str(amount))
        return [_ask_bedrooms()]

    if reply.startswith("beds:") or state == "bedrooms":
        choice = reply.removeprefix("beds:") if reply else lowered
        if "type" not in context:
            reset("type")
            return [_ask_type()]
        if choice in SKIP:
            choice = "0"
        if not (len(choice) == 1 and choice in "012345"):
            return [_ask_bedrooms()]
        move("results", bedrooms=int(choice), page=1)
        return await _results(session, storage, context)

    if reply == "results:more" or (state == "results" and lowered == "more"):
        if "page" not in context:
            reset("type")
            return [_ask_type()]
        move("results", page=min(context["page"] + 1, MAX_PAGES))
        return await _results(session, storage, context)

    if state == "role":
        role = reply.removeprefix("role:") if reply.startswith("role:") else lowered
        if role not in (Role.SEEKER, *PROVIDER_ROLES):
            return [_ask_role()]
        move("name", role=role)
        return [say.text("What name should we use for you?")]

    if state == "name" and incoming.kind == "text":
        if not 2 <= len(words) <= 100:
            return [say.text("Please send a name between 2 and 100 characters.")]
        if context.get("role") == Role.AGENT:
            move("business", name=words)
            return [say.text("What is your business name? Reply 'skip' if you have none.")]
        await _register(session, user, context.get("role", Role.SEEKER), words, None)
        reset()
        return [_registered(user)]

    if state == "business" and incoming.kind == "text":
        business = None if lowered in SKIP else words
        if business is not None and not 2 <= len(business) <= 150:
            return [say.text("Please send a business name between 2 and 150 characters.")]
        await _register(session, user, Role.AGENT, context.get("name", words), business)
        reset()
        return [_registered(user)]

    reset()
    return [welcome()]


async def _register(
    session: AsyncSession, user: User, role: str, name: str, business: str | None
) -> None:
    user.display_name = name
    # Only a seeker can become a provider here; other roles are never changed by a chat.
    if user.role == Role.SEEKER and role in PROVIDER_ROLES:
        user.role = role
        session.add(Agent(user_id=user.id, business_name=business))
    await session.flush()


def _registered(user: User) -> Message:
    if user.role in PROVIDER_ROLES:
        note = " Adding listings and verification documents through WhatsApp is not available yet."
    else:
        note = ""
    return say.buttons(
        f"Thank you, {user.display_name}. You are registered.{note}",
        [("menu:search", "Find property")],
    )


async def _find_place(session: AsyncSession, name: str) -> dict[str, str] | None:
    name = name.removeprefix("in ").strip()
    if not 2 <= len(name) <= 100:
        return None
    # Broadest first: "Lagos" means the state.
    for level in ("state", "lga", "city", "neighbourhood"):
        column = getattr(Location, level)
        if await session.scalar(select(Location.id).where(func.lower(column) == name).limit(1)):
            return {level: name}
    return None


def _criteria(context: dict[str, Any]) -> SearchCriteria:
    place: dict[str, Any] = context.get("place") or {}
    return SearchCriteria(
        transaction_type=context["type"],
        max_price=context.get("max_price"),
        min_bedrooms=context.get("bedrooms") or None,
        sort="distance" if "latitude" in place else "newest",
        page=context["page"],
        page_size=PAGE_SIZE,
        **place,
    )


async def _results(
    session: AsyncSession, storage: ObjectStorage | None, context: dict[str, Any]
) -> list[Message]:
    found = await search.search(session, storage, _criteria(context))
    save = ("search:save", "Save search")
    again: list[tuple[str, str]] = [save, ("menu:search", "New search"), ("menu:home", "Menu")]
    if not found.items:
        body = (
            "Nothing matches yet. Save the search to keep an eye on it, or try a wider area."
            if found.total == 0
            else "That was the last of them."
        )
        return [say.buttons(body, again)]

    replies = [listing_message(item) for item in found.items]
    shown = (context["page"] - 1) * PAGE_SIZE + len(found.items)
    if shown < found.total and context["page"] < MAX_PAGES:
        again = [("results:more", "Show more"), save, ("menu:search", "New search")]
    replies.append(say.buttons(f"Showing {shown} of {found.total}.", again))
    return replies
