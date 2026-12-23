import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.modules.agents.documents_schemas import DocumentOut

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
ReportReason = Literal[
    "fraud", "already_taken", "wrong_information", "offensive", "duplicate", "other"
]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Reason(_Input):
    reason: Note


class Approval(_Input):
    version: int  # the version the administrator actually reviewed
    reason: Note | None = None


class Rejection(_Input):
    version: int
    reason: Note


class Decision(_Input):
    reason: Note | None = None
    # Required to verify or reject: the documents the administrator actually looked at.
    document_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)


class ReportCreate(_Input):
    reason: ReportReason
    details: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    listing_id: uuid.UUID
    reporter_id: uuid.UUID
    reason: str
    details: str | None
    status: str
    resolution_note: str | None
    created_at: datetime
    resolved_at: datetime | None


class ReportReceipt(BaseModel):
    id: uuid.UUID
    status: str


class VerificationItem(BaseModel):
    kind: str
    subject_id: uuid.UUID  # agent id, or listing id for listing_authority
    agent_id: uuid.UUID
    name: str
    business_name: str | None
    documents: list[DocumentOut]


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    entity_type: str
    entity_id: uuid.UUID
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    reason: str | None
    created_at: datetime
