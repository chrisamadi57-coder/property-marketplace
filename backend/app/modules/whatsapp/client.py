"""Sending through the Cloud API, and sorting failures by whether a retry is safe."""

from typing import Any

import httpx

from app.core.config import Settings

# Meta's throughput and pair-rate limits: the message was not accepted.
_THROTTLED = {4, 80007, 130429, 131056}


class SendFailed(Exception):
    """``outcome``: "retry" (not delivered), "failed" (never will be) or "unknown"."""

    def __init__(self, outcome: str, code: str) -> None:
        super().__init__(f"{outcome}: {code}")
        self.outcome = outcome
        self.code = code[:32]


class WhatsAppClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id:
            raise ValueError("WhatsApp sending is not configured")
        base = str(settings.whatsapp_api_base).rstrip("/")
        self._url = (
            f"{base}/{settings.whatsapp_api_version}/{settings.whatsapp_phone_number_id}/messages"
        )
        self._http = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {settings.whatsapp_access_token.get_secret_value()}"
            },
            timeout=httpx.Timeout(10.0, connect=5.0),
            transport=transport,
            trust_env=False,
        )

    async def send(self, recipient: dict[str, str], message: dict[str, Any]) -> str:
        """Return WhatsApp's message id. ``recipient`` is {"recipient": BSUID} or {"to": phone}."""
        body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **recipient,
            **message,
        }
        try:
            response = await self._http.post(self._url, json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise SendFailed("retry", type(exc).__name__) from exc
        except httpx.HTTPError as exc:
            # The request may have arrived, so sending again could message the person twice.
            raise SendFailed("unknown", type(exc).__name__) from exc

        try:
            data = response.json()
        except ValueError:
            data = None
        if response.is_success:
            try:
                return str(data["messages"][0]["id"])[:255]
            except (KeyError, IndexError, TypeError) as exc:
                raise SendFailed("unknown", "bad_response") from exc
        error = data.get("error") if isinstance(data, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        retry = response.status_code in (401, 429) or response.status_code >= 500
        outcome = "retry" if retry or code in _THROTTLED else "failed"
        raise SendFailed(outcome, str(code or response.status_code))

    async def close(self) -> None:
        await self._http.aclose()
