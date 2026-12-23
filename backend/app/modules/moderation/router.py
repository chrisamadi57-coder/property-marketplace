import uuid
from collections.abc import Sequence
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, status

from app.core.config import Settings
from app.modules.agents import documents
from app.modules.agents.documents_schemas import DocumentOut, StatusOut
from app.modules.agents.verification import Kind, Step
from app.modules.audit_logs.models import AuditLog
from app.modules.authentication import rate_limit
from app.modules.authentication.dependencies import CurrentUser, DbSession, require_roles
from app.modules.listings import service as listings
from app.modules.listings.schemas import ListingOut
from app.modules.listings.state import Action, Status
from app.modules.moderation import service
from app.modules.moderation.models import Report
from app.modules.moderation.schemas import (
    Approval,
    AuditOut,
    Decision,
    Reason,
    Rejection,
    ReportCreate,
    ReportOut,
    ReportReceipt,
    VerificationItem,
)
from app.modules.users.models import Role, User

require_admin = require_roles(Role.ADMIN)
# The router-level dependency protects every route added here, including future ones.
router = APIRouter(
    prefix="/api/v1/admin", tags=["moderation"], dependencies=[Depends(require_admin)]
)
report_router = APIRouter(prefix="/api/v1/public/listings", tags=["reports"])
Admin = Annotated[User, Depends(require_admin)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]


@router.get("/verifications")
async def verification_queue(
    kind: Kind, db: DbSession, limit: Limit = 20, offset: Offset = 0
) -> list[VerificationItem]:
    return await service.verification_queue(db, kind, limit, offset)


@router.get("/agents/{agent_id}/documents")
async def agent_documents(agent_id: uuid.UUID, db: DbSession) -> list[DocumentOut]:
    return [DocumentOut.model_validate(d) for d in await documents.list_for(db, agent_id)]


@router.post("/verifications/{kind}/{subject_id}/{decision}")
async def decide(
    kind: Kind,
    subject_id: uuid.UUID,
    decision: Literal["verify", "reject", "suspend", "reinstate"],
    body: Decision,
    admin: Admin,
    db: DbSession,
) -> StatusOut:
    result = await service.decide_verification(
        db, admin, kind, subject_id, Step(decision), body.reason, body.document_ids
    )
    return StatusOut(kind=kind, status=result)


@router.get("/listings")
async def listing_queue(
    db: DbSession,
    listing_status: Annotated[Status, Query(alias="status")] = Status.PENDING_REVIEW,
    limit: Limit = 20,
    offset: Offset = 0,
) -> list[ListingOut]:
    rows = await listings.list_all(db, listing_status, limit, offset)
    return [await listings.to_out(db, row) for row in rows]


@router.post("/listings/{listing_id}/approve")
async def approve(
    listing_id: uuid.UUID, body: Approval, admin: Admin, db: DbSession, request: Request
) -> ListingOut:
    settings: Settings = request.app.state.settings
    listing = await service.approve(
        db, admin, listing_id, body.version, body.reason, settings.listing_lifetime_days
    )
    return await listings.to_out(db, listing)


@router.post("/listings/{listing_id}/reject")
async def reject(listing_id: uuid.UUID, body: Rejection, admin: Admin, db: DbSession) -> ListingOut:
    listing = await service.reject(db, admin, listing_id, body.version, body.reason)
    return await listings.to_out(db, listing)


@router.post("/listings/{listing_id}/suspend")
async def suspend(listing_id: uuid.UUID, body: Reason, admin: Admin, db: DbSession) -> ListingOut:
    listing = await service.suspend_or_reinstate(db, admin, listing_id, Action.SUSPEND, body.reason)
    return await listings.to_out(db, listing)


@router.post("/listings/{listing_id}/reinstate")
async def reinstate(listing_id: uuid.UUID, body: Reason, admin: Admin, db: DbSession) -> ListingOut:
    listing = await service.suspend_or_reinstate(
        db, admin, listing_id, Action.REINSTATE, body.reason
    )
    return await listings.to_out(db, listing)


@router.get("/reports", response_model=list[ReportOut])
async def reports(
    db: DbSession,
    report_status: Annotated[
        Literal["open", "resolved", "dismissed"], Query(alias="status")
    ] = "open",
    limit: Limit = 20,
    offset: Offset = 0,
) -> Sequence[Report]:
    return await service.list_reports(db, report_status, limit, offset)


@router.post("/reports/{report_id}/resolve", response_model=ReportOut)
async def resolve(report_id: uuid.UUID, body: Reason, admin: Admin, db: DbSession) -> Report:
    return await service.close_report(db, admin, report_id, "resolved", body.reason)


@router.post("/reports/{report_id}/dismiss", response_model=ReportOut)
async def dismiss(report_id: uuid.UUID, body: Reason, admin: Admin, db: DbSession) -> Report:
    return await service.close_report(db, admin, report_id, "dismissed", body.reason)


@router.get("/audit-logs", response_model=list[AuditOut])
async def audit_logs(
    db: DbSession,
    entity_type: Annotated[str | None, Query(max_length=64)] = None,
    entity_id: uuid.UUID | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Sequence[AuditLog]:
    return await service.list_audit(db, entity_type, entity_id, limit, offset)


@report_router.post("/{listing_id}/reports", status_code=status.HTTP_201_CREATED)
async def report_listing(
    listing_id: uuid.UUID,
    body: ReportCreate,
    user: CurrentUser,
    db: DbSession,
    request: Request,
) -> ReportReceipt:
    settings: Settings = request.app.state.settings
    await rate_limit.hit(
        request.app.state.redis,
        prefix=settings.redis_key_prefix,
        scope="report",
        subject=str(user.id),
        limit=settings.report_rate_limit_per_user,
        window=3600,
    )
    item = await service.report(db, user, listing_id, body)
    return ReportReceipt(id=item.id, status=item.status)
