"""Resource ownership. Every module that serves user-owned data goes through this."""

import uuid

from app.core.errors import NotFound
from app.modules.users.models import Role, User


def require_owner(user: User, owner_id: uuid.UUID, *, admin_allowed: bool = False) -> None:
    """Raise 404 rather than 403, so other people's resource IDs are not confirmed."""
    if user.id == owner_id:
        return
    if admin_allowed and user.role == Role.ADMIN:
        return
    raise NotFound
