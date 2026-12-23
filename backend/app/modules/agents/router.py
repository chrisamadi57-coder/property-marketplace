import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.errors import Forbidden
from app.modules.agents import service
from app.modules.agents.models import Agent
from app.modules.agents.schemas import AgentOut, AgentUpdate
from app.modules.authentication.dependencies import CurrentUser, DbSession, require_roles
from app.modules.users.models import PROVIDER_ROLES, Role, User

router = APIRouter(prefix="/api/v1/agents", tags=["agents"])

Provider = Annotated[User, Depends(require_roles(*PROVIDER_ROLES))]


@router.get("/me", response_model=AgentOut)
async def my_profile(user: Provider, session: DbSession) -> Agent:
    return await service.get_own(session, user)


@router.get("/{agent_id}", response_model=AgentOut)
async def profile(agent_id: uuid.UUID, user: CurrentUser, session: DbSession) -> Agent:
    if user.role != Role.ADMIN and user.role not in PROVIDER_ROLES:
        raise Forbidden
    return await service.get_visible(session, user, agent_id)


@router.patch("/{agent_id}", response_model=AgentOut)
async def update_profile(
    agent_id: uuid.UUID, body: AgentUpdate, user: Provider, session: DbSession
) -> Agent:
    return await service.update_own(session, user, agent_id, body.business_name)
