import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.modules.administration import service
from app.modules.administration.schemas import ModerationReason
from app.modules.authentication.dependencies import DbSession, require_roles
from app.modules.users import repository as users
from app.modules.users.models import Role, User, UserStatus
from app.modules.users.schemas import UserOut

require_admin = require_roles(Role.ADMIN)
# The router-level dependency protects every route added here, including future ones.
router = APIRouter(
    prefix="/api/v1/admin", tags=["administration"], dependencies=[Depends(require_admin)]
)
Admin = Annotated[User, Depends(require_admin)]


@router.get("/users", response_model=list[UserOut])
async def list_users(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Sequence[User]:
    return await users.list_page(db, limit, offset)


@router.post("/users/{user_id}/suspend", response_model=UserOut)
async def suspend(user_id: uuid.UUID, body: ModerationReason, admin: Admin, db: DbSession) -> User:
    return await service.set_user_status(
        db, actor=admin, user_id=user_id, status=UserStatus.SUSPENDED, reason=body.reason
    )


@router.post("/users/{user_id}/reactivate", response_model=UserOut)
async def reactivate(
    user_id: uuid.UUID, body: ModerationReason, admin: Admin, db: DbSession
) -> User:
    return await service.set_user_status(
        db, actor=admin, user_id=user_id, status=UserStatus.ACTIVE, reason=body.reason
    )
