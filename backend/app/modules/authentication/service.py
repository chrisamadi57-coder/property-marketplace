import hashlib
import secrets
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import Conflict, Forbidden, InvalidCredentials, NotAuthenticated, NotFound
from app.modules.agents.models import Agent
from app.modules.authentication import passwords
from app.modules.authentication.models import UserSession
from app.modules.authentication.permissions import require_owner
from app.modules.authentication.schemas import RegisterRequest
from app.modules.users import repository as users
from app.modules.users.models import PROVIDER_ROLES, User, UserStatus

# How stale last_seen_at may get before it is written again.
_TOUCH_AFTER = timedelta(minutes=1)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token_for(token: str) -> str:
    """Derived from the session cookie, which a cross-site page cannot read."""
    return hashlib.sha256(f"csrf:{token}".encode()).hexdigest()


async def register(session: AsyncSession, data: RegisterRequest) -> User:
    user = User(
        email=data.email.lower(),
        password_hash=await passwords.hash_password(data.password.get_secret_value()),
        display_name=data.display_name,
        role=data.role,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("An account with this email already exists") from exc
    if user.role in PROVIDER_ROLES:
        session.add(Agent(user_id=user.id, business_name=data.business_name))
    await session.commit()
    return user


async def login(
    session: AsyncSession, settings: Settings, email: str, password: str
) -> tuple[User, str]:
    user = await users.get_by_email(session, email.strip())
    stored = user.password_hash if user else None
    if not await passwords.verify_password(stored, password) or user is None:
        raise InvalidCredentials

    # Re-read under a row lock so a concurrent suspension cannot leave a live session behind.
    await session.refresh(user, with_for_update=True)
    if user.status != UserStatus.ACTIVE:
        raise Forbidden("This account is suspended")
    if stored and passwords.needs_rehash(stored):
        user.password_hash = await passwords.hash_password(password)

    token = secrets.token_urlsafe(32)
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=token_digest(token),
            expires_at=datetime.now(UTC) + timedelta(hours=settings.session_lifetime_hours),
        )
    )
    await session.commit()
    return user, token


async def authenticate(
    session: AsyncSession, settings: Settings, token: str
) -> tuple[User, UserSession]:
    row = (
        await session.execute(
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(UserSession.token_hash == token_digest(token))
        )
    ).one_or_none()
    if row is None:
        raise NotAuthenticated
    current, user = row
    now = datetime.now(UTC)
    idle_limit = timedelta(minutes=settings.session_idle_minutes)
    if (
        current.revoked_at is not None
        or current.expires_at <= now
        or current.last_seen_at + idle_limit <= now
        or user.status != UserStatus.ACTIVE
    ):
        raise NotAuthenticated
    if now - current.last_seen_at >= _TOUCH_AFTER:
        current.last_seen_at = now
        await session.commit()
    return user, current


async def list_sessions(
    session: AsyncSession, settings: Settings, user: User
) -> Sequence[UserSession]:
    now = datetime.now(UTC)
    statement = (
        select(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
            UserSession.last_seen_at > now - timedelta(minutes=settings.session_idle_minutes),
        )
        .order_by(UserSession.created_at.desc())
    )
    return (await session.scalars(statement)).all()


async def revoke_session(session: AsyncSession, user: User, session_id: uuid.UUID) -> None:
    target = await session.get(UserSession, session_id)
    if target is None:
        raise NotFound
    require_owner(user, target.user_id)
    target.revoked_at = target.revoked_at or datetime.now(UTC)
    await session.commit()


async def revoke_all(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Part of the caller's transaction."""
    await session.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
