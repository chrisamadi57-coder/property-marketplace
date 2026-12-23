import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserOut(BaseModel):
    """Public view of an account. The password hash is never part of it."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str | None
    phone_e164: str | None
    display_name: str
    role: str
    status: str
    created_at: datetime
