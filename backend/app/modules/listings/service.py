import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, and_, func, not_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, Forbidden, NotFound
from app.core.validation import validate_merged
from app.modules.agents.documents_models import AgentDocument
from app.modules.agents.models import Agent, VerificationStatus
from app.modules.agents.verification import Step, advance
from app.modules.authentication.permissions import require_owner
from app.modules.listings.models import Listing
from app.modules.listings.schemas import ListingCreate, ListingData, ListingOut, ListingPatch
from app.modules.listings.state import CLOSED, Action, Status, transition
from app.modules.matching import outbox
from app.modules.properties import service as properties
from app.modules.properties.models import Property
from app.modules.users.models import User, UserStatus

_OPEN_CONFLICT = "This property already has a live listing of this type"


def is_expired(listing: Listing, now: datetime) -> bool:
    return (
        listing.status == Status.APPROVED
        and listing.expires_at is not None
        and listing.expires_at <= now
    )


def public_conditions() -> tuple[ColumnElement[bool], ...]:
    """`is_public` as a query filter; a test holds the two together.

    The query must join Listing.property, Listing.provider and the provider's User.
    """
    return (
        Listing.status == Status.APPROVED,
        Listing.paused_at.is_(None),
        or_(Listing.expires_at.is_(None), Listing.expires_at > func.now()),
        Agent.identity_status == VerificationStatus.VERIFIED,
        User.status == UserStatus.ACTIVE,
        Property.deleted_at.is_(None),
    )


def is_public(listing: Listing, provider_user: User, now: datetime) -> bool:
    """The single definition of "approved and available"."""
    return (
        listing.status == Status.APPROVED
        and listing.paused_at is None
        and not is_expired(listing, now)
        and listing.provider.identity_status == VerificationStatus.VERIFIED
        and provider_user.status == UserStatus.ACTIVE
        and listing.property.deleted_at is None
    )


async def to_out(session: AsyncSession, listing: Listing) -> ListingOut:
    now = datetime.now(UTC)
    owner = await session.get_one(User, listing.provider.user_id)
    return ListingOut(
        id=listing.id,
        property_id=listing.property_id,
        provider_id=listing.provider_id,
        authority_status=listing.authority_status,
        title=listing.title,
        description=listing.description,
        transaction_type=listing.transaction_type,
        price=listing.price,
        currency=listing.currency,
        payment_frequency=listing.payment_frequency,
        status=Status.EXPIRED if is_expired(listing, now) else listing.status,
        paused=listing.paused_at is not None,
        is_public=is_public(listing, owner, now),
        rejection_reason=listing.rejection_reason,
        version=listing.version,
        published_at=listing.published_at,
        expires_at=listing.expires_at,
        created_at=listing.created_at,
        updated_at=listing.updated_at,
    )


def apply(listing: Listing, action: Action) -> None:
    listing.status = transition(listing.status, action, listing.transaction_type)


def _expire_if_due(listing: Listing) -> None:
    if is_expired(listing, datetime.now(UTC)):
        apply(listing, Action.EXPIRE)


async def lock(session: AsyncSession, listing_id: uuid.UUID) -> Listing:
    """Lock for writing and apply any lapsed expiry.

    Every writer locks the property first, then listings, so they cannot deadlock.
    """
    await session.execute(
        select(Property.id)
        .where(
            Property.id
            == select(Listing.property_id).where(Listing.id == listing_id).scalar_subquery()
        )
        .with_for_update()
    )
    listing = await session.get(
        Listing, listing_id, with_for_update={"of": Listing}, populate_existing=True
    )
    if listing is None:
        raise NotFound
    _expire_if_due(listing)
    return listing


async def get_owned(
    session: AsyncSession,
    user: User,
    listing_id: uuid.UUID,
    *,
    lock_row: bool = False,
    admin_read: bool = False,
) -> Listing:
    # Ownership is checked before anything is locked.
    listing = await session.get(Listing, listing_id)
    if listing is None:
        raise NotFound
    require_owner(user, listing.provider.user_id, admin_allowed=admin_read)
    return await lock(session, listing_id) if lock_row else listing


async def refuse_if_suspended(session: AsyncSession, property_id: uuid.UUID) -> None:
    """Stops a suspension being sidestepped with another listing. Caller holds the lock."""
    suspended = select(Listing.id).where(
        Listing.property_id == property_id, Listing.status == Status.SUSPENDED
    )
    if await session.scalar(suspended.limit(1)) is not None:
        raise Conflict("This property has a suspended listing")


async def create(session: AsyncSession, user: User, data: ListingCreate) -> Listing:
    provider = (await session.scalars(select(Agent).where(Agent.user_id == user.id))).one_or_none()
    if provider is None:
        raise Forbidden("Only owners and agents can create listings")
    prop = await properties.get_owned(session, user, data.property_id, lock=True)
    listing = Listing(**data.model_dump(exclude={"property_id"}), property=prop, provider=provider)
    session.add(listing)
    await session.commit()
    return listing


async def _expire_lapsed(session: AsyncSession, property_id: uuid.UUID) -> None:
    """A lapsed listing must not keep blocking the property. Caller holds the property lock."""
    lapsed = await session.scalars(
        select(Listing)
        .where(Listing.property_id == property_id, Listing.expires_at <= datetime.now(UTC))
        .with_for_update(of=Listing)
    )
    for old in lapsed.unique():
        _expire_if_due(old)
    await session.flush()


async def get_visible(session: AsyncSession, user: User, listing_id: uuid.UUID) -> Listing:
    return await get_owned(session, user, listing_id, admin_read=True)


async def list_own(
    session: AsyncSession, user: User, status: Status | None, limit: int, offset: int
) -> Sequence[Listing]:
    statement = select(Listing).join(Listing.provider).where(Agent.user_id == user.id)
    if status:
        # Lapsed listings may still be stored as approved; filter by what they really are.
        lapsed = and_(
            Listing.status == Status.APPROVED,
            Listing.expires_at.is_not(None),
            Listing.expires_at <= datetime.now(UTC),
        )
        matches = Listing.status == status
        if status == Status.APPROVED:
            matches = and_(matches, not_(lapsed))
        elif status == Status.EXPIRED:
            matches = or_(matches, lapsed)
        statement = statement.where(matches)
    statement = statement.order_by(Listing.created_at.desc(), Listing.id)
    return (await session.scalars(statement.limit(limit).offset(offset))).unique().all()


async def update(
    session: AsyncSession, user: User, listing_id: uuid.UUID, patch: ListingPatch
) -> Listing:
    listing = await get_owned(session, user, listing_id, lock_row=True)
    if listing.status in (*CLOSED, Status.SUSPENDED):
        raise Conflict(f"A {listing.status} listing cannot be edited")
    current = {name: getattr(listing, name) for name in ListingData.model_fields}
    merged = validate_merged(ListingData, current, patch.model_dump(exclude_unset=True))
    changes = {k: v for k, v in merged.model_dump().items() if v != current[k]}
    if changes:
        for name, value in changes.items():
            setattr(listing, name, value)
        if "transaction_type" in changes:  # a mandate to let is not a mandate to sell
            reset_authority(listing)
        mark_content_changed(listing)
    await _commit(session)
    return listing


def mark_content_changed(listing: Listing) -> None:
    """Anything already reviewed must be reviewed again."""
    apply(listing, Action.REVISE)
    listing.version += 1
    listing.rejection_reason = None


def reset_authority(listing: Listing) -> None:
    listing.authority_status = advance(listing.authority_status, Step.RESET)


async def list_all(
    session: AsyncSession, status: Status, limit: int, offset: int
) -> Sequence[Listing]:
    """Administrator queues, oldest first."""
    statement = (
        select(Listing)
        .where(Listing.status == status)
        .order_by(Listing.updated_at, Listing.id)
        .limit(limit)
        .offset(offset)
    )
    return (await session.scalars(statement)).unique().all()


async def _commit(session: AsyncSession) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if "uq_listings_one_open_per_property" in str(exc.orig):
            raise Conflict(_OPEN_CONFLICT) from exc
        raise


async def submit(session: AsyncSession, user: User, listing_id: uuid.UUID) -> Listing:
    listing = await get_owned(session, user, listing_id, lock_row=True)
    if listing.provider.identity_status != VerificationStatus.VERIFIED:
        raise Forbidden("Your identity must be verified before a listing can be submitted")
    if listing.property.deleted_at is not None:
        raise Conflict("The property has been removed")
    await _expire_lapsed(session, listing.property_id)
    await refuse_if_suspended(session, listing.property_id)
    apply(listing, Action.SUBMIT)
    await _commit(session)
    return listing


async def withdraw(session: AsyncSession, user: User, listing_id: uuid.UUID) -> Listing:
    listing = await get_owned(session, user, listing_id, lock_row=True)
    apply(listing, Action.WITHDRAW)
    listing.paused_at = None
    await session.commit()
    return listing


async def set_paused(
    session: AsyncSession, user: User, listing_id: uuid.UUID, paused: bool
) -> Listing:
    listing = await get_owned(session, user, listing_id, lock_row=True)
    if listing.status != Status.APPROVED:
        raise Conflict("Only an approved listing can be paused or resumed")
    if paused == (listing.paused_at is not None):
        raise Conflict("The listing is already paused" if paused else "The listing is not paused")
    listing.paused_at = datetime.now(UTC) if paused else None
    if not paused:
        outbox.listing_published(session, listing.id)
    await session.commit()
    return listing


async def close(session: AsyncSession, user: User, listing_id: uuid.UUID) -> Listing:
    """Mark as rented, sold or leased, according to the transaction type."""
    listing = await get_owned(session, user, listing_id, lock_row=True)
    apply(listing, Action.CLOSE)
    listing.paused_at = None
    await session.commit()
    return listing


async def delete(session: AsyncSession, user: User, listing_id: uuid.UUID) -> None:
    listing = await get_owned(session, user, listing_id, lock_row=True)
    if listing.status != Status.DRAFT or listing.published_at is not None:
        raise Conflict("Only a draft that was never published can be deleted")
    # Unreviewed evidence goes with the draft; reviewed documents stay, detached, as a record.
    unreviewed = await session.scalars(
        select(AgentDocument).where(
            AgentDocument.listing_id == listing.id,
            AgentDocument.status == "submitted",
            AgentDocument.deleted_at.is_(None),
        )
    )
    for document in unreviewed:
        document.deleted_at = datetime.now(UTC)
    await session.delete(listing)
    await session.commit()


async def get_public(session: AsyncSession, listing_id: uuid.UUID) -> tuple[Listing, User]:
    listing = await session.get(Listing, listing_id)
    if listing is None:
        raise NotFound
    owner = await session.get_one(User, listing.provider.user_id)
    if not is_public(listing, owner, datetime.now(UTC)):
        raise NotFound
    return listing, owner
