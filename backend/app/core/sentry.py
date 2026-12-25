"""Sentry error reporting, off unless SENTRY_DSN is set. Nothing is sent by default."""

import re
from typing import Any, cast
from urllib.parse import parse_qsl, urlencode

from app.core.config import Settings

_SENSITIVE = re.compile(
    r"password|passwd|pwd|token|secret|authorization|cookie|api[_-]?key|email|phone", re.IGNORECASE
)
_QUERY_SENSITIVE = re.compile(r"token|secret|password|hub\.", re.IGNORECASE)


def _scrub_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[Filtered]" if _SENSITIVE.search(str(key)) else _scrub_value(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_scrub_value(item) for item in value]
    return value


def _scrub_query(query: Any) -> str:
    text = query.decode("utf-8", "replace") if isinstance(query, bytes) else str(query or "")
    if not _QUERY_SENSITIVE.search(text):
        return text
    try:
        pairs = parse_qsl(text, keep_blank_values=True)
    except ValueError:
        return "[Filtered]"
    return urlencode(
        [(key, "[Filtered]" if _QUERY_SENSITIVE.search(key) else value) for key, value in pairs]
    )


def scrub_event(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any]:
    """Drop credentials and personal data before an event leaves the process."""
    request = event.get("request")
    if isinstance(request, dict):
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = _scrub_value(headers)
        if "data" in request:
            request["data"] = _scrub_value(request["data"])
        request.pop("cookies", None)
        if "query_string" in request:
            request["query_string"] = _scrub_query(request["query_string"])
    user = event.get("user")
    if isinstance(user, dict):
        event["user"] = {k: v for k, v in user.items() if k == "id"}
    if "extra" in event:
        event["extra"] = _scrub_value(event["extra"])
    contexts = event.get("contexts")
    if isinstance(contexts, dict):
        event["contexts"] = _scrub_value(contexts)
    return event


def init_sentry(settings: Settings) -> bool:
    """Initialise Sentry when configured. Returns whether it is active."""
    dsn = settings.sentry_dsn.get_secret_value() if settings.sentry_dsn else ""
    if not dsn:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.fastapi import FastApiIntegration

    sentry_sdk.init(
        dsn=dsn,
        environment=settings.app_env,
        release=settings.sentry_release or None,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        # Collect as little as possible; scrub_event is a second layer.
        data_collection={
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_headers": {"request": {"mode": "denylist"}},
            "http_bodies": [],
            "url_query_params": {"mode": "denylist"},
            "stack_frame_variables": False,
        },
        before_send=cast(Any, scrub_event),
        integrations=[
            FastApiIntegration(),
            CeleryIntegration(),
        ],
    )
    return True
