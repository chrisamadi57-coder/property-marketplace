import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, NotFound
from app.modules.audit_logs import service as audit
from app.modules.authentication import service as authentication
from app.modules.users import repository as users
from app.modules.users.models import Role, User, UserStatus


async def set_user_status(
    session: AsyncSession,
    *,
    actor: User | None,
    user_id: uuid.UUID,
    status: UserStatus,
    reason: str,
) -> User:
    """Suspend or reactivate. `actor=None` means an operator using the command line."""
    user = await users.get(session, user_id, lock=True)
    if user is None:
        raise NotFound
    if actor is not None and user.role == Role.ADMIN:
        raise Forbidden("Administrator accounts are managed from the command line")
    previous = user.status
    user.status = status
    if status == UserStatus.SUSPENDED:
        await authentication.revoke_all(session, user.id)
    audit.record(
        session,
        actor_id=actor.id if actor else None,
        action="user.suspend" if status == UserStatus.SUSPENDED else "user.reactivate",
        entity_type="user",
        entity_id=user.id,
        before={"status": previous},
        after={"status": status.value},
        reason=reason,
    )
    await session.commit()
    return user
