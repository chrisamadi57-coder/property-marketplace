import uuid

from pydantic import BaseModel


class ImageOut(BaseModel):
    id: uuid.UUID
    position: int
    width: int
    height: int
    url: str | None
    thumbnail_url: str | None
