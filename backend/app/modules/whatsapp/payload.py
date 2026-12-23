"""Reading Meta's webhook body. Anything unexpected is skipped rather than trusted.

Users may have no phone number in the payload (WhatsApp usernames), so the business-scoped user
ID (``from_user_id``) is the identity and the number is optional.
"""

import re
from dataclasses import dataclass
from typing import Any

from app.modules.conversations.flow import Incoming

_BSUID = re.compile(r"^[A-Z]{2}(\.ENT)?\.[A-Za-z0-9]{1,128}$")
_PHONE = re.compile(r"^\+?([1-9][0-9]{6,14})$")
_STATUSES = {"sent", "delivered", "read", "failed"}
# Not something the person said to us.
_IGNORED_TYPES = {"reaction", "system"}


@dataclass(frozen=True)
class InboundMessage:
    message_id: str
    bsuid: str | None
    phone: str | None
    name: str
    timestamp: int
    message: dict[str, Any]

    @property
    def sender(self) -> str:
        return self.bsuid or self.phone or ""


@dataclass(frozen=True)
class DeliveryStatus:
    message_id: str
    status: str
    error_code: str | None


def _dicts(value: object) -> list[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _match(pattern: re.Pattern[str], value: object) -> re.Match[str] | None:
    return pattern.match(value) if isinstance(value, str) else None


def parse(
    body: object, phone_number_id: str | None
) -> tuple[list[InboundMessage], list[DeliveryStatus]]:
    inbound: list[InboundMessage] = []
    statuses: list[DeliveryStatus] = []
    root = _dict(body)
    if root.get("object") != "whatsapp_business_account":
        return inbound, statuses
    for entry in _dicts(root.get("entry")):
        for change in _dicts(entry.get("changes")):
            value = _dict(change.get("value"))
            if change.get("field") != "messages":
                continue
            # One app can receive events for several numbers; answer only our own.
            if phone_number_id and _dict(value.get("metadata")).get("phone_number_id") != (
                phone_number_id
            ):
                continue
            contacts = _dicts(value.get("contacts"))
            for message in _dicts(value.get("messages")):
                parsed = _message(message, contacts)
                if parsed:
                    inbound.append(parsed)
            for status in _dicts(value.get("statuses")):
                message_id, name = status.get("id"), status.get("status")
                if isinstance(message_id, str) and name in _STATUSES:
                    errors = _dicts(status.get("errors"))
                    code = str(errors[0].get("code", ""))[:32] if errors else None
                    statuses.append(DeliveryStatus(message_id[:255], str(name), code))
    return inbound, statuses


def _message(message: dict[str, Any], contacts: list[dict[str, Any]]) -> InboundMessage | None:
    message_id = message.get("id")
    if not isinstance(message_id, str) or not 0 < len(message_id) <= 255:
        return None
    if message.get("type") in _IGNORED_TYPES:
        return None
    user_id = message.get("from_user_id")
    bsuid = user_id if _match(_BSUID, user_id) else None
    number = _match(_PHONE, message.get("from"))
    phone = f"+{number[1]}" if number else None
    if not bsuid and not phone:
        return None
    name = ""
    for contact in contacts:
        if (bsuid and contact.get("user_id") == bsuid) or (
            phone and contact.get("wa_id") == phone[1:]
        ):
            name = str(_dict(contact.get("profile")).get("name") or "")
    raw_time = str(message.get("timestamp", ""))
    timestamp = int(raw_time) if raw_time.isdigit() and len(raw_time) <= 11 else 0
    return InboundMessage(message_id, bsuid, phone, name[:100], timestamp, message)


def incoming(message: dict[str, Any]) -> Incoming:
    kind = message.get("type")
    if kind == "text":
        return Incoming("text", text=str(_dict(message.get("text")).get("body", ""))[:1000])
    if kind == "interactive":
        interactive = _dict(message.get("interactive"))
        chosen = _dict(interactive.get("button_reply") or interactive.get("list_reply"))
        if chosen.get("id"):
            return Incoming(
                "reply",
                text=str(chosen.get("title", ""))[:100],
                reply_id=str(chosen["id"])[:200],
            )
    if kind == "location":
        location = _dict(message.get("location"))
        latitude, longitude = location.get("latitude"), location.get("longitude")
        if (
            isinstance(latitude, int | float)
            and isinstance(longitude, int | float)
            and -90 <= latitude <= 90
            and -180 <= longitude <= 180
        ):
            return Incoming("location", latitude=float(latitude), longitude=float(longitude))
    return Incoming("other")
