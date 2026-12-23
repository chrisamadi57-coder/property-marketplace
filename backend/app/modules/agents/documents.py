"""Verification documents and the provider's side of the verification workflow."""

import hashlib
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, Forbidden, Invalid, NotFound, ServiceUnavailable
from app.modules.agents.documents_models import AgentDocument
from app.modules.agents.models import Agent
from app.modules.agents.verification import Kind, Step, advance
from app.modules.audit_logs import service as audit
from app.modules.authentication.permissions import require_owner
from app.modules.listings import service as listings
from app.modules.listings.models import Listing
from app.modules.media import service as media
from app.modules.media.storage import ObjectStorage
from app.modules.users.models import Role, User

logger = logging.getLogger(__name__)
_DOCUMENT_EDGE = 3000


@dataclass(frozen=True)
class CheckedDocument:
    data: bytes
    mime: str
    extension: str
    sha256: str


async def check_file(data: bytes, filename: str, max_pixels: int) -> CheckedDocument:
    """PDF, JPEG or PNG. Pictures are re-encoded; a PDF is kept as it is."""
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix == ".pdf":
        if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
            raise Invalid("The file is not a complete PDF")
        mime, extension = "application/pdf", "pdf"
    elif suffix in (".jpg", ".jpeg", ".png"):
        data = await media.reencode_upload(data, filename, max_pixels, _DOCUMENT_EDGE)
        mime, extension = "image/jpeg", "jpg"
    else:
        raise Invalid("Only .pdf, .jpg, .jpeg and .png files are accepted")
    return CheckedDocument(data, mime, extension, hashlib.sha256(data).hexdigest())


async def own_agent(session: AsyncSession, user: User, *, lock: bool = False) -> Agent:
    statement = select(Agent).where(Agent.user_id == user.id)
    if lock:
        # "No key update": inserting a listing that refers to this agent is not blocked.
        statement = statement.with_for_update(key_share=True).execution_options(
            populate_existing=True
        )
    agent = (await session.scalars(statement)).one_or_none()
    if agent is None:
        raise Forbidden("Only owners and agents have verification")
    return agent


@dataclass
class Subject:
    """What a verification is about: the provider, or one listing for authority."""

    agent: Agent
    kind: Kind
    listing: Listing | None

    @property
    def status(self) -> str:
        if self.listing is not None:
            return self.listing.authority_status
        if self.kind == Kind.IDENTITY:
            return self.agent.identity_status
        return self.agent.business_status

    def apply(self, step: Step) -> None:
        value = advance(self.status, step)
        if self.listing is not None:
            self.listing.authority_status = value
        elif self.kind == Kind.IDENTITY:
            self.agent.identity_status = value
        else:
            self.agent.business_status = value

    @property
    def entity(self) -> tuple[str, uuid.UUID]:
        if self.listing is not None:
            return "listing", self.listing.id
        return "agent", self.agent.id

    def documents(self) -> tuple[ColumnElement[bool], ...]:
        """WHERE clauses selecting this subject's live documents."""
        return (
            AgentDocument.agent_id == self.agent.id,
            AgentDocument.kind == self.kind.value,
            AgentDocument.listing_id == (self.listing.id if self.listing else None),
            AgentDocument.ready.is_(True),
            AgentDocument.deleted_at.is_(None),
        )


async def own_subject(
    session: AsyncSession, user: User, kind: Kind, listing_id: uuid.UUID | None
) -> Subject:
    """Lock order everywhere: agent, then property, then listing."""
    if (kind == Kind.LISTING_AUTHORITY) != (listing_id is not None):
        raise Invalid("listing_id is required for listing_authority and only for it")
    agent = await own_agent(session, user, lock=True)
    listing = None
    if listing_id is not None:
        listing = await listings.get_owned(session, user, listing_id, lock_row=True)
    return Subject(agent, kind, listing)


async def submit(
    session: AsyncSession, user: User, kind: Kind, listing_id: uuid.UUID | None
) -> str:
    subject = await own_subject(session, user, kind, listing_id)
    if kind == Kind.BUSINESS and not subject.agent.business_name:
        raise Conflict("Add your business name first")
    unreviewed = select(AgentDocument.id).where(
        *subject.documents(), AgentDocument.status == "submitted"
    )
    if await session.scalar(unreviewed.limit(1)) is None:
        raise Conflict("Upload a document to be reviewed first")
    subject.apply(Step.SUBMIT)
    await session.commit()
    return subject.status


async def withdraw(
    session: AsyncSession, user: User, kind: Kind, listing_id: uuid.UUID | None
) -> str:
    subject = await own_subject(session, user, kind, listing_id)
    subject.apply(Step.WITHDRAW)
    await session.commit()
    return subject.status


async def upload(
    session: AsyncSession,
    storage: ObjectStorage,
    user: User,
    kind: Kind,
    listing_id: uuid.UUID | None,
    checked: CheckedDocument,
    limit: int,
) -> AgentDocument:
    subject = await own_subject(session, user, kind, listing_id)
    # The set under review must not change while an administrator is looking at it.
    if subject.status == "pending":
        raise Conflict("This verification is being reviewed; withdraw it to change documents")
    if subject.status == "suspended":
        raise Conflict("This verification is suspended")
    used = await session.scalar(
        select(func.count()).where(
            AgentDocument.agent_id == subject.agent.id, AgentDocument.deleted_at.is_(None)
        )
    )
    if (used or 0) >= limit:
        raise Conflict(f"At most {limit} documents can be kept")
    document = AgentDocument(
        agent_id=subject.agent.id,
        listing_id=listing_id,
        kind=kind.value,
        storage_key=f"documents/{subject.agent.id}/{uuid.uuid4().hex}.{checked.extension}",
        mime=checked.mime,
        size_bytes=len(checked.data),
        sha256=checked.sha256,
    )
    session.add(document)
    await session.commit()  # recorded first, so an interrupted upload can be cleaned up
    document_id = document.id
    try:
        await storage.put(document.storage_key, checked.data, checked.mime)
        # Lock again: the review may have been submitted while the file was transferring.
        subject = await own_subject(session, user, kind, listing_id)
        if subject.status in ("pending", "suspended"):
            raise Conflict("The verification changed while the file was uploading")
        document.ready = True
        await session.commit()
    except Exception:
        await session.rollback()
        failed = await session.get_one(AgentDocument, document_id, populate_existing=True)
        failed.deleted_at = datetime.now(UTC)
        await session.commit()
        await purge(session, storage, failed)
        raise
    return document


async def list_for(session: AsyncSession, agent_id: uuid.UUID) -> Sequence[AgentDocument]:
    statement = (
        select(AgentDocument)
        .where(
            AgentDocument.agent_id == agent_id,
            AgentDocument.ready.is_(True),
            AgentDocument.deleted_at.is_(None),
        )
        .order_by(AgentDocument.created_at, AgentDocument.id)
    )
    return (await session.scalars(statement)).all()


async def _get_live(session: AsyncSession, user: User, document_id: uuid.UUID) -> AgentDocument:
    document = await session.get(AgentDocument, document_id)
    if document is None or not document.ready or document.deleted_at is not None:
        raise NotFound
    owner = await session.get_one(Agent, document.agent_id)
    require_owner(user, owner.user_id, admin_allowed=True)
    return document


async def content(
    session: AsyncSession, storage: ObjectStorage, user: User, document_id: uuid.UUID
) -> tuple[AgentDocument, bytes]:
    document = await _get_live(session, user, document_id)
    data = await storage.get(document.storage_key)
    if user.role == Role.ADMIN:  # who looked at somebody's identity document
        audit.record(
            session,
            actor_id=user.id,
            action="document.view",
            entity_type="document",
            entity_id=document.id,
        )
        await session.commit()
    return document, data


async def delete(
    session: AsyncSession, storage: ObjectStorage | None, user: User, document_id: uuid.UUID
) -> None:
    agent = await own_agent(session, user, lock=True)
    document = await session.get(AgentDocument, document_id, populate_existing=True)
    if (
        document is None
        or document.agent_id != agent.id
        or not document.ready
        or document.deleted_at is not None
    ):
        raise NotFound
    if document.status != "submitted":
        raise Conflict("Reviewed documents are kept as a record of the decision")
    listing = None
    if document.listing_id is not None:
        listing = await listings.get_owned(session, user, document.listing_id, lock_row=True)
    if Subject(agent, Kind(document.kind), listing).status == "pending":
        raise Conflict("This verification is being reviewed; withdraw it first")
    document.deleted_at = datetime.now(UTC)
    await session.commit()
    if storage:
        await purge(session, storage, document)


async def purge(session: AsyncSession, storage: ObjectStorage, document: AgentDocument) -> bool:
    document_id = document.id
    try:
        await storage.delete(document.storage_key)
    except ServiceUnavailable:
        logger.warning("could not remove document %s; will retry", document_id)
        return False
    document.purged_at = datetime.now(UTC)
    await session.commit()
    return True


async def purge_pending(session: AsyncSession, storage: ObjectStorage) -> tuple[int, int]:
    """Clean up deleted and abandoned uploads: (done, failed)."""
    abandoned_before = datetime.now(UTC) - timedelta(hours=1)
    statement = select(AgentDocument).where(
        AgentDocument.purged_at.is_(None),
        or_(
            AgentDocument.deleted_at.is_not(None),
            and_(AgentDocument.ready.is_(False), AgentDocument.created_at < abandoned_before),
        ),
    )
    documents = (await session.scalars(statement)).all()
    done = 0
    for document in documents:
        document.deleted_at = document.deleted_at or datetime.now(UTC)
        await session.commit()
        done += await purge(session, storage, document)
    return done, len(documents) - done
