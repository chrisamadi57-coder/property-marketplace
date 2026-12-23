from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.core.config import Settings
from app.modules.authentication import rate_limit
from app.modules.authentication.dependencies import DbSession
from app.modules.search import service
from app.modules.search.schemas import SearchCriteria, SearchPage

router = APIRouter(prefix="/api/v1/public/listings", tags=["search"])


@router.get("")
async def search(
    criteria: Annotated[SearchCriteria, Query()], db: DbSession, request: Request
) -> SearchPage:
    settings: Settings = request.app.state.settings
    await rate_limit.hit(
        request.app.state.redis,
        prefix=settings.redis_key_prefix,
        scope="search",
        subject=request.client.host if request.client else "unknown",
        limit=settings.search_rate_limit_per_ip,
        window=60,
    )
    return await service.search(db, request.app.state.storage, criteria)
