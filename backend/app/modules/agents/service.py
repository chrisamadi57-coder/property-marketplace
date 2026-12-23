import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules.agents.models import Agent, VerificationStatus
from app.modules.agents.verification import Step, advance
from app.modules.authentication.permissions import require_owner
from app.modules.users.models import User


async def get_own(session: AsyncSession, user: User) -> Agent:
    agent = await session.scalar(select(Agent).where(Agent.user_id == user.id))
    if agent is None:
        raise NotFound
    return agent


async def get_visible(session: AsyncSession, user: User, agent_id: uuid.UUID) -> Agent:
    agent = await session.get(Agent, agent_id)
    if agent is None:
        raise NotFound
    require_owner(user, agent.user_id, admin_allowed=True)
    return agent


async def update_own(
    session: AsyncSession, user: User, agent_id: uuid.UUID, business_name: str | None
) -> Agent:
    agent = await session.get(
        Agent, agent_id, with_for_update={"key_share": True}, populate_existing=True
    )
    if agent is None:
        raise NotFound
    require_owner(user, agent.user_id)
    if business_name != agent.business_name:
        if agent.business_status == VerificationStatus.PENDING:
            raise Conflict("The business name is being reviewed; withdraw the request first")
        # A verified badge must not carry over to a different name.
        agent.business_status = advance(agent.business_status, Step.RESET)
    agent.business_name = business_name
    await session.commit()
    return agent
