import uuid
from datetime import datetime
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, field_validator

from app.modules.search.schemas import SearchCriteria, SearchResult

Frequency = Literal["instant", "daily", "weekly"]
FREQUENCIES: tuple[str, ...] = get_args(Frequency)


class SavedSearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    criteria: SearchCriteria
    frequency: Frequency = "daily"

    @field_validator("criteria")
    @classmethod
    def _saveable(cls, criteria: SearchCriteria) -> SearchCriteria:
        if criteria.transaction_type is None:
            raise ValueError("choose a transaction_type")
        if criteria.model_fields_set & {"sort", "page", "page_size"}:
            raise ValueError("sort and paging are not part of a saved search")
        return criteria


class SavedSearchChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["active", "paused"] | None = None
    frequency: Frequency | None = None


class SavedSearchOut(BaseModel):
    id: uuid.UUID
    summary: str
    criteria: dict[str, Any]
    frequency: str
    status: str
    new_matches: int
    created_at: datetime


class MatchOut(BaseModel):
    matched_at: datetime
    new: bool
    listing: SearchResult
