import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class DocumentOut(BaseModel):
    """Metadata only. The storage key is never exposed."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    listing_id: uuid.UUID | None
    mime: str
    size_bytes: int
    status: str
    review_note: str | None
    created_at: datetime
    reviewed_at: datetime | None


class StatusOut(BaseModel):
    kind: str
    status: str
