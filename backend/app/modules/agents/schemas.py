import uuid

from pydantic import BaseModel, ConfigDict, Field


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    business_name: str | None
    identity_status: str
    business_status: str


class AgentUpdate(BaseModel):
    # Verification statuses are deliberately absent; unknown fields are refused.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    business_name: str | None = Field(min_length=2, max_length=150)
