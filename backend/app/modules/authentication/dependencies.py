import hmac
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_db_session
from app.core.errors import Forbidden, NotAuthenticated
from app.modules.authentication import service
from app.modules.authentication.models import UserSession
from app.modules.users.models import Role, User

CSRF_HEADER = "X-CSRF-Token"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

DbSession = Annotated[AsyncSession, Depends(get_db_session)]


def cookie_name(settings: Settings) -> str:
    # The __Host- prefix makes browsers insist on Secure, Path=/ and no Domain.
    return "session" if settings.app_env == "development" else "__Host-session"


@dataclass
class Principal:
    user: User
    session: UserSession
    token: str


async def get_principal(request: Request, db: DbSession) -> Principal:
    """Authenticate the cookie and, for state-changing methods, require the CSRF token."""
    settings: Settings = request.app.state.settings
    token = request.cookies.get(cookie_name(settings))
    if not token:
        raise NotAuthenticated
    user, current = await service.authenticate(db, settings, token)
    if request.method not in _SAFE_METHODS:
        supplied = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(supplied.encode(), service.csrf_token_for(token).encode()):
            raise Forbidden("Missing or invalid CSRF token")
    return Principal(user=user, session=current, token=token)


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


async def get_current_user(principal: CurrentPrincipal) -> User:
    return principal.user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: Role) -> Callable[[User], Coroutine[Any, Any, User]]:
    async def dependency(user: CurrentUser) -> User:
        if user.role not in roles:
            raise Forbidden
        return user

    return dependency
