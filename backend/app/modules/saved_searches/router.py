"""Each person's own saved searches. Somebody else's looks like it does not exist."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from app.core.config import Settings
from app.modules.authentication.dependencies import CurrentUser, DbSession
from app.modules.saved_searches import service
from app.modules.saved_searches.models import SavedSearch
from app.modules.saved_searches.schemas import (
    MatchOut,
    SavedSearchChange,
    SavedSearchCreate,
    SavedSearchOut,
)

router = APIRouter(prefix="/api/v1/saved-searches", tags=["saved searches"])


def _out(saved: SavedSearch, new: int) -> SavedSearchOut:
    return SavedSearchOut(
        id=saved.id,
        summary=service.summary(saved),
        criteria=service.criteria_of(saved),
        frequency=saved.frequency,
        status=saved.status,
        new_matches=new,
        created_at=saved.created_at,
    )


async def _one(db: DbSession, saved: SavedSearch) -> SavedSearchOut:
    return _out(saved, (await service.new_counts(db, [saved.id])).get(saved.id, 0))


@router.post("", status_code=201)
async def create(
    data: SavedSearchCreate, user: CurrentUser, db: DbSession, request: Request
) -> SavedSearchOut:
    settings: Settings = request.app.state.settings
    saved = await service.save(
        db, user, data.criteria, data.frequency, settings.max_saved_searches_per_user
    )
    await db.commit()
    return await _one(db, saved)


@router.get("")
async def list_own(user: CurrentUser, db: DbSession) -> list[SavedSearchOut]:
    found = await service.list_own(db, user)
    new = await service.new_counts(db, [s.id for s in found])
    return [_out(s, new.get(s.id, 0)) for s in found]


@router.patch("/{saved_search_id}")
async def change(
    saved_search_id: uuid.UUID, data: SavedSearchChange, user: CurrentUser, db: DbSession
) -> SavedSearchOut:
    saved = await service.get_own(db, user, saved_search_id)
    saved.status = data.status or saved.status
    saved.frequency = data.frequency or saved.frequency
    await db.commit()
    await db.refresh(saved)
    return await _one(db, saved)


@router.delete("/{saved_search_id}", status_code=204)
async def delete(saved_search_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    await db.delete(await service.get_own(db, user, saved_search_id))
    await db.commit()
    return Response(status_code=204)


@router.get("/{saved_search_id}/matches")
async def matches(
    saved_search_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> list[MatchOut]:
    saved = await service.get_own(db, user, saved_search_id)
    return await service.matches(db, request.app.state.storage, saved, limit=limit, offset=offset)


@router.post("/{saved_search_id}/matches/seen", status_code=204)
async def seen(saved_search_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    await service.mark_seen(db, await service.get_own(db, user, saved_search_id))
    await db.commit()
    return Response(status_code=204)
