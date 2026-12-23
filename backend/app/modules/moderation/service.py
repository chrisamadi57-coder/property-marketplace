"""Administrator decisions and user reports. Every decision commits with its audit record."""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, Invalid, NotFound
from app.modules.agents import documents
from app.modules.agents.documents_models import AgentDocument
from app.modules.agents.documents_schemas import DocumentOut
from app.modules.agents.models import Agent, VerificationStatus
from app.modules.agents.verification import Kind, Step
from app.modules.audit_logs import service as audit
from app.modules.audit_logs.models import AuditLog
from app.modules.listings import service as listings
from app.modules.listings.models import Listing
from app.modules.listings.state import Action
from app.modules.matching import outbox
from app.modules.moderation.models import Report
from app.modules.moderation.schemas import ReportCreate, VerificationItem
from app.modules.users.models import User, UserStatus

_STATUS_COLUMN = {
    Kind.IDENTITY: Agent.identity_status,
    Kind.BUSINESS: Agent.business_status,
    Kind.LISTING_AUTHORITY: Listing.authority_status,
}
_NEEDS_REASON = (Step.REJECT, Step.SUSPEND, Step.REINSTATE)


async def verification_queue(
    session: AsyncSession, kind: Kind, limit: int, offset: int
) -> list[VerificationItem]:
    column = _STATUS_COLUMN[kind]
    subjects: list[tuple[Agent, Listing | None]]
    if kind == Kind.LISTING_AUTHORITY:
        rows = await session.scalars(
            select(Listing)
            .where(column == VerificationStatus.PENDING)
            .order_by(Listing.updated_at, Listing.id)
            .limit(limit)
            .offset(offset)
        )
        subjects = [(row.provider, row) for row in rows.unique()]
    else:
        agents = await session.scalars(
            select(Agent)
            .where(column == VerificationStatus.PENDING)
            .order_by(Agent.updated_at, Agent.id)
            .limit(limit)
            .offset(offset)
        )
        subjects = [(agent, None) for agent in agents]
    items = []
    for agent, listing in subjects:
        subject = documents.Subject(agent, kind, listing)
        found = await session.scalars(
            select(AgentDocument)
            .where(*subject.documents(), AgentDocument.status == "submitted")
            .order_by(AgentDocument.created_at, AgentDocument.id)
        )
        owner = await session.get_one(User, agent.user_id)
        items.append(
            VerificationItem(
                kind=kind,
                subject_id=subject.entity[1],
                agent_id=agent.id,
                name=owner.display_name,
                business_name=agent.business_name,
                documents=[DocumentOut.model_validate(d) for d in found],
            )
        )
    return items


async def _locked_subject(
    session: AsyncSession, kind: Kind, subject_id: uuid.UUID
) -> documents.Subject:
    agent_id: uuid.UUID | None = subject_id
    if kind == Kind.LISTING_AUTHORITY:
        agent_id = await session.scalar(select(Listing.provider_id).where(Listing.id == subject_id))
    agent = (
        await session.scalars(
            select(Agent).where(Agent.id == agent_id).with_for_update(key_share=True)
        )
    ).one_or_none()
    if agent is None:
        raise NotFound
    listing = None
    if kind == Kind.LISTING_AUTHORITY:
        listing = await listings.lock(session, subject_id)
    return documents.Subject(agent, kind, listing)


async def decide_verification(
    session: AsyncSession,
    admin: User,
    kind: Kind,
    subject_id: uuid.UUID,
    step: Step,
    reason: str | None,
    document_ids: list[uuid.UUID],
) -> str:
    if step in _NEEDS_REASON and not reason:
        raise Invalid(f"A reason is required to {step}")
    subject = await _locked_subject(session, kind, subject_id)
    before = subject.status
    subject.apply(step)
    reviewed: list[AgentDocument] = []
    if step in (Step.VERIFY, Step.REJECT):
        found = await session.scalars(
            select(AgentDocument).where(*subject.documents(), AgentDocument.status == "submitted")
        )
        reviewed = list(found)
        # The provider may have withdrawn and swapped files since the administrator looked.
        if {d.id for d in reviewed} != set(document_ids):
            raise Conflict("The documents have changed; review them again")
        for document in reviewed:
            document.status = "accepted" if step == Step.VERIFY else "rejected"
            document.review_note = reason
            document.reviewed_by = admin.id
            document.reviewed_at = datetime.now(UTC)
    entity_type, entity_id = subject.entity
    audit.record(
        session,
        actor_id=admin.id,
        action=f"{kind}.{step}",
        entity_type=entity_type,
        entity_id=entity_id,
        before={"status": before},
        after={"status": subject.status, "document_ids": [str(d.id) for d in reviewed]},
        reason=reason,
    )
    await session.commit()
    return subject.status


def _record(
    session: AsyncSession,
    admin: User,
    listing: Listing,
    action: Action,
    before: str,
    reason: str | None,
) -> None:
    audit.record(
        session,
        actor_id=admin.id,
        action=f"listing.{action}",
        entity_type="listing",
        entity_id=listing.id,
        before={"status": before},
        after={"status": listing.status, "version": listing.version},
        reason=reason,
    )


def _same_version(listing: Listing, version: int) -> None:
    if listing.version != version:
        raise Conflict("The listing has changed since you reviewed it")


async def approve(
    session: AsyncSession,
    admin: User,
    listing_id: uuid.UUID,
    version: int,
    reason: str | None,
    lifetime_days: int,
) -> Listing:
    listing = await listings.lock(session, listing_id)
    _same_version(listing, version)
    before = listing.status
    listings.apply(listing, Action.APPROVE)
    owner = await session.get_one(User, listing.provider.user_id)
    if listing.provider.identity_status != VerificationStatus.VERIFIED:
        raise Conflict("The provider's identity is not verified")
    if owner.status != UserStatus.ACTIVE:
        raise Conflict("The provider's account is suspended")
    if listing.property.deleted_at is not None:
        raise Conflict("The property has been removed")
    await listings.refuse_if_suspended(session, listing.property_id)
    now = datetime.now(UTC)
    listing.published_at = listing.published_at or now
    listing.expires_at = now + timedelta(days=lifetime_days)
    listing.rejection_reason = None
    _record(session, admin, listing, Action.APPROVE, before, reason)
    outbox.listing_published(session, listing.id)
    await session.commit()
    return listing


async def reject(
    session: AsyncSession, admin: User, listing_id: uuid.UUID, version: int, reason: str
) -> Listing:
    listing = await listings.lock(session, listing_id)
    _same_version(listing, version)
    before = listing.status
    listings.apply(listing, Action.REJECT)
    listing.rejection_reason = reason
    _record(session, admin, listing, Action.REJECT, before, reason)
    await session.commit()
    return listing


async def suspend_or_reinstate(
    session: AsyncSession, admin: User, listing_id: uuid.UUID, action: Action, reason: str
) -> Listing:
    listing = await listings.lock(session, listing_id)
    before = listing.status
    listings.apply(listing, action)
    # Shown to the provider, so they know why.
    listing.rejection_reason = reason if action == Action.SUSPEND else None
    listing.paused_at = None
    _record(session, admin, listing, action, before, reason)
    await session.commit()
    return listing


async def report(
    session: AsyncSession, reporter: User, listing_id: uuid.UUID, data: ReportCreate
) -> Report:
    listing, owner = await listings.get_public(session, listing_id)
    if owner.id == reporter.id:
        raise Conflict("You cannot report your own listing")
    item = Report(listing_id=listing.id, reporter_id=reporter.id, **data.model_dump())
    session.add(item)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if "uq_reports_one_open_per_reporter" in str(exc.orig):
            raise Conflict("You have already reported this listing") from exc
        raise
    return item


async def list_reports(
    session: AsyncSession, status: str, limit: int, offset: int
) -> Sequence[Report]:
    statement = (
        select(Report)
        .where(Report.status == status)
        .order_by(Report.created_at, Report.id)
        .limit(limit)
        .offset(offset)
    )
    return (await session.scalars(statement)).all()


async def close_report(
    session: AsyncSession, admin: User, report_id: uuid.UUID, outcome: str, reason: str
) -> Report:
    """Records the outcome only. Acting on the listing is a separate, deliberate step."""
    item = await session.get(Report, report_id, with_for_update=True)
    if item is None:
        raise NotFound
    if item.status != "open":
        raise Conflict("This report has already been closed")
    item.status = outcome
    item.resolution_note = reason
    item.resolved_by = admin.id
    item.resolved_at = datetime.now(UTC)
    audit.record(
        session,
        actor_id=admin.id,
        action=f"report.{outcome}",
        entity_type="report",
        entity_id=item.id,
        before={"status": "open"},
        after={"status": outcome},
        reason=reason,
    )
    await session.commit()
    return item


async def list_audit(
    session: AsyncSession,
    entity_type: str | None,
    entity_id: uuid.UUID | None,
    limit: int,
    offset: int,
) -> Sequence[AuditLog]:
    statement = select(AuditLog)
    if entity_type:
        statement = statement.where(AuditLog.entity_type == entity_type)
    if entity_id:
        statement = statement.where(AuditLog.entity_id == entity_id)
    statement = statement.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    return (await session.scalars(statement.limit(limit).offset(offset))).all()
