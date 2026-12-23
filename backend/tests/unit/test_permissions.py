import uuid

import pytest

from app.core.errors import NotFound
from app.modules.authentication import passwords
from app.modules.authentication.permissions import require_owner
from app.modules.users.models import User


@pytest.mark.parametrize("role", ["seeker", "owner", "agent", "admin"])
def test_owner_is_always_allowed(role: str) -> None:
    user = User(id=uuid.uuid4(), role=role)
    require_owner(user, user.id)


@pytest.mark.parametrize(
    ("role", "admin_allowed", "allowed"),
    [
        ("agent", True, False),
        ("seeker", False, False),
        ("admin", False, False),
        ("admin", True, True),
    ],
)
def test_others_are_refused_unless_admin_is_permitted(
    role: str, admin_allowed: bool, allowed: bool
) -> None:
    user = User(id=uuid.uuid4(), role=role)
    if allowed:
        require_owner(user, uuid.uuid4(), admin_allowed=admin_allowed)
    else:
        with pytest.raises(NotFound):
            require_owner(user, uuid.uuid4(), admin_allowed=admin_allowed)


async def test_password_verification() -> None:
    stored = await passwords.hash_password("a long enough password")
    assert stored != await passwords.hash_password("a long enough password")  # salted
    assert await passwords.verify_password(stored, "a long enough password")
    assert not await passwords.verify_password(stored, "A long enough password")
    assert not await passwords.verify_password(None, "not-a-real-password")
