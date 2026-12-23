"""How one listing looks in the chat."""

from decimal import Decimal

from app.modules.conversations import messages as say
from app.modules.conversations.messages import Message
from app.modules.search.schemas import SearchResult

_PERIOD = {
    "monthly": " per month",
    "quarterly": " per quarter",
    "biannual": " every 6 months",
    "annual": " per year",
    "one_off": "",
}


def money(amount: Decimal, currency: str) -> str:
    number = f"{amount:,.2f}".removesuffix(".00")
    return f"₦{number}" if currency == "NGN" else f"{currency} {number}"


def _describe(item: SearchResult) -> str:
    place = ", ".join(
        part
        for part in (item.location.neighbourhood, item.location.city, item.location.state)
        if part
    )
    facts = [item.category.replace("_", " ").capitalize()]
    if item.bedrooms is not None:
        facts.append(f"{item.bedrooms} bed")
    if item.bathrooms is not None:
        facts.append(f"{item.bathrooms} bath")
    lines = [
        f"*{item.title}*",
        money(item.price, item.currency) + _PERIOD.get(item.payment_frequency, ""),
        place,
        " · ".join(facts),
    ]
    if item.distance_km is not None:
        lines.append(f"About {item.distance_km} km away")
    if item.listing_authority_verified:
        lines.append("✅ Listing authority verified")
    return "\n".join(lines)


def listing_message(item: SearchResult) -> Message:
    caption = _describe(item)
    # WhatsApp fetches pictures itself, so only a public HTTPS link can work.
    if item.cover_url and item.cover_url.startswith("https://"):
        return say.image(item.cover_url, caption)
    return say.text(caption)
