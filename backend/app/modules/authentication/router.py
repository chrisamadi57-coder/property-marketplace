import uuid

from fastapi import APIRouter, Request, Response, status

from app.core.config import Settings
from app.modules.authentication import rate_limit, service
from app.modules.authentication.dependencies import CurrentPrincipal, DbSession, cookie_name
from app.modules.authentication.schemas import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    SessionOut,
)
from app.modules.users.models import User
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


async def _limit(request: Request, scope: str, subject: str, limit: int, window: int) -> None:
    await rate_limit.hit(
        request.app.state.redis,
        prefix=request.app.state.settings.redis_key_prefix,
        scope=scope,
        subject=subject,
        limit=limit,
        window=window,
    )


def _client_ip(request: Request) -> str:
    # The direct peer only. Forwarded headers are spoofable without a configured proxy.
    return request.client.host if request.client else "unknown"


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserOut)
async def register(body: RegisterRequest, request: Request, db: DbSession) -> User:
    settings: Settings = request.app.state.settings
    await _limit(
        request,
        "register-ip",
        _client_ip(request),
        settings.register_rate_limit_per_ip,
        settings.register_rate_window_seconds,
    )
    return await service.register(db, body)


@router.post("/login")
async def login(
    body: LoginRequest, request: Request, response: Response, db: DbSession
) -> AuthResponse:
    settings: Settings = request.app.state.settings
    window = settings.login_rate_window_seconds
    ip = _client_ip(request)
    email = body.email.strip().lower()
    await _limit(request, "login-ip", ip, settings.login_rate_limit_per_ip, window)
    # Keyed on account and address, so a stranger cannot lock the real user out.
    await _limit(
        request, "login-account", f"{ip}|{email}", settings.login_rate_limit_per_account, window
    )
    user, token = await service.login(db, settings, email, body.password.get_secret_value())
    response.set_cookie(
        cookie_name(settings),
        token,
        max_age=settings.session_lifetime_hours * 3600,
        httponly=True,
        secure=settings.app_env != "development",
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return AuthResponse(user=UserOut.model_validate(user), csrf_token=service.csrf_token_for(token))


@router.get("/me")
async def me(principal: CurrentPrincipal, response: Response) -> AuthResponse:
    response.headers["Cache-Control"] = "no-store"
    return AuthResponse(
        user=UserOut.model_validate(principal.user),
        csrf_token=service.csrf_token_for(principal.token),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    principal: CurrentPrincipal, request: Request, response: Response, db: DbSession
) -> None:
    await service.revoke_session(db, principal.user, principal.session.id)
    settings: Settings = request.app.state.settings
    response.delete_cookie(
        cookie_name(settings),
        path="/",
        httponly=True,
        secure=settings.app_env != "development",
        samesite="lax",
    )


@router.get("/sessions")
async def sessions(
    principal: CurrentPrincipal, request: Request, db: DbSession
) -> list[SessionOut]:
    rows = await service.list_sessions(db, request.app.state.settings, principal.user)
    return [
        SessionOut(
            id=row.id,
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
            expires_at=row.expires_at,
            current=row.id == principal.session.id,
        )
        for row in rows
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke(session_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession) -> None:
    await service.revoke_session(db, principal.user, session_id)
