"""Shared exception handlers."""

import logging
import re
import uuid
from contextvars import ContextVar
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import AppError, TooLarge


async def _app_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101 - registered for AppError only
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # The default handler echoes the submitted values, which would include passwords.
    errors = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse({"detail": errors}, status_code=422)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _validation_error)


_UPLOAD_PATH = re.compile(r"^/api/v1/(properties/[^/]+/images|verification/documents)/?$")
# Upload routes read the form themselves (after authorisation), so describe it by hand.
UPLOAD_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}
_MULTIPART_OVERHEAD = 16 * 1024
JSON_BODY_LIMIT = 128 * 1024
# Meta batches events into bodies of up to 3 MB.
WEBHOOK_BODY_LIMIT = 3 * 1024 * 1024


class BodyLimitMiddleware:
    """Refuse oversized bodies before they are buffered or spooled to disk."""

    def __init__(self, app: ASGIApp, max_upload_bytes: int) -> None:
        self.app = app
        self.max_upload = max_upload_bytes + _MULTIPART_OVERHEAD

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_upload = scope["method"] == "POST" and _UPLOAD_PATH.match(scope["path"])
        limit = self.max_upload if is_upload else JSON_BODY_LIMIT
        if scope["path"] == "/webhooks/whatsapp":
            limit = WEBHOOK_BODY_LIMIT
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            response = JSONResponse({"detail": TooLarge.detail}, status_code=413)
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:  # chunked bodies declare no length
                raise HTTPException(413, TooLarge.detail)
            return message

        await self.app(scope, limited_receive, send)


request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_NO_STORE_PREFIXES = (
    "/api/v1/auth",
    "/api/v1/admin",
    "/api/v1/verification",
    "/api/v1/agents",
    "/api/v1/properties",
    "/api/v1/listings",
    "/api/v1/saved-searches",
)


class RequestIdFilter(logging.Filter):
    """Attach the current request's id to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get()
        return True


def allowed_hosts(value: str) -> list[str]:
    """Configured hosts plus the names the app is reached by locally and between services."""
    hosts: list[str] = []
    for part in value.split(","):
        host = part.strip().lower()
        if "://" in host:
            host = urlsplit(f"//{host.split('://', 1)[1]}").netloc
        host = host.split("/")[0].strip()
        if host:
            hosts.append(host)
    for internal in ("localhost", "127.0.0.1", "api", "web", "test", "testserver"):
        if internal not in hosts:
            hosts.append(internal)
    return hosts


def _valid_request_id(value: str) -> str:
    return value if _REQUEST_ID.match(value) else uuid.uuid4().hex


class SecurityHeadersMiddleware:
    """Response hardening and request correlation, for every response incl. errors."""

    def __init__(self, app: ASGIApp, *, production: bool = False) -> None:
        self.app = app
        self.production = production

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = {
            k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])
        }
        request_id = _valid_request_id(incoming.get("x-request-id", ""))
        path = str(scope.get("path", ""))
        docs_page = path.startswith(("/docs", "/redoc")) or path == "/openapi.json"
        forwarded_proto = incoming.get("x-forwarded-proto", "").split(",")[0].strip()
        secure_transport = scope.get("scheme") == "https" or forwarded_proto == "https"
        token = request_id_ctx.set(request_id)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(raw=message["headers"])
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "no-referrer")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
                if not docs_page:
                    headers.setdefault(
                        "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
                    )
                if "Cache-Control" not in headers and (
                    scope.get("method") != "GET" or path.startswith(_NO_STORE_PREFIXES)
                ):
                    headers["Cache-Control"] = "no-store"
                if self.production and secure_transport:
                    headers.setdefault(
                        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                    )
                headers["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            request_id_ctx.reset(token)
