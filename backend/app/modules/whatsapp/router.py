import hashlib
import hmac
import json

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse

from app.core.config import Settings
from app.core.errors import Forbidden, Invalid, ServiceUnavailable
from app.modules.authentication.dependencies import DbSession
from app.modules.whatsapp import payload, service

PATH = "/webhooks/whatsapp"
router = APIRouter(tags=["whatsapp"])


def signature_for(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


@router.get(PATH, response_class=PlainTextResponse)
async def verify(request: Request) -> str:
    """Meta's one-off check that this address is ours."""
    settings: Settings = request.app.state.settings
    if not settings.whatsapp_verify_token:
        raise ServiceUnavailable("WhatsApp is not configured")
    query = request.query_params
    expected = settings.whatsapp_verify_token.get_secret_value()
    if query.get("hub.mode") != "subscribe" or not hmac.compare_digest(
        query.get("hub.verify_token", "").encode(), expected.encode()
    ):
        raise Forbidden("Verification failed")
    return query.get("hub.challenge", "")[:255]


@router.post(PATH)
async def receive(request: Request, db: DbSession) -> dict[str, str]:
    settings: Settings = request.app.state.settings
    if not settings.whatsapp_app_secret:
        raise ServiceUnavailable("WhatsApp is not configured")
    body = await request.body()
    expected = signature_for(settings.whatsapp_app_secret.get_secret_value(), body)
    supplied = request.headers.get("X-Hub-Signature-256", "")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise Forbidden("Invalid signature")
    try:
        data = json.loads(body)
        # PostgreSQL cannot store NUL characters.
        if "\\u0000" in body.decode():
            raise ValueError("NUL")
    except (ValueError, RecursionError) as exc:
        raise Invalid("Invalid JSON") from exc
    inbound, statuses = payload.parse(data, settings.whatsapp_phone_number_id)
    added = await service.record(db, inbound, statuses)
    worker = getattr(request.app.state, "whatsapp_worker", None)
    if added and worker:
        worker.wake.set()
    return {"status": "ok"}
