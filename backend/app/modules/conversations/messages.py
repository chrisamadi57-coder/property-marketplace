"""Outbound message bodies in Cloud API shape, without the recipient (added when sending).

WhatsApp limits: 3 buttons with 20-character labels, 10 list rows with 24-character titles,
1024-character bodies and captions.
"""

from typing import Any

Message = dict[str, Any]
Choice = tuple[str, str]  # reply id, label


def text(body: str) -> Message:
    return {"type": "text", "text": {"body": body[:4096], "preview_url": False}}


def buttons(body: str, choices: list[Choice]) -> Message:
    return {
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body[:1024]},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": key, "title": label[:20]}}
                    for key, label in choices[:3]
                ]
            },
        },
    }


def menu_list(
    body: str, button: str, choices: list[Choice], details: list[str] | None = None
) -> Message:
    rows = [{"id": key, "title": label[:24]} for key, label in choices[:10]]
    for row, detail in zip(rows, details or [], strict=False):
        row["description"] = detail[:72]
    return {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": body[:1024]},
            "action": {"button": button[:20], "sections": [{"title": button[:24], "rows": rows}]},
        },
    }


def location_request(body: str) -> Message:
    return {
        "type": "interactive",
        "interactive": {
            "type": "location_request_message",
            "body": {"text": body[:1024]},
            "action": {"name": "send_location"},
        },
    }


def image(link: str, caption: str) -> Message:
    return {"type": "image", "image": {"link": link, "caption": caption[:1024]}}
