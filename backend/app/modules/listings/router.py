import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.modules.agents.models import VerificationStatus
from app.modules.authentication.dependencies import CurrentUser, DbSession, require_roles
from app.modules.listings import service
from app.modules.listings.schemas import (
    ListingCreate,
    ListingOut,
    ListingPatch,
    PublicListingOut,
    PublicProvider,
)
from app.modules.listings.state import Status
from app.modules.locations.schemas import LocationData
from app.modules.media import service as media
from app.modules.users.models import PROVIDER_ROLES, User

router = APIRouter(prefix="/api/v1/listings", tags=["listings"])
public_router = APIRouter(prefix="/api/v1/public/listings", tags=["public"])
Provider = Annotated[User, Depends(require_roles(*PROVIDER_ROLES))]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(body: ListingCreate, user: Provider, db: DbSession) -> ListingOut:
    return await service.to_out(db, await service.create(db, user, body))


@router.get("")
async def mine(
    user: Provider,
    db: DbSession,
    listing_status: Annotated[Status | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[ListingOut]:
    rows = await service.list_own(db, user, listing_status, limit, offset)
    return [await service.to_out(db, row) for row in rows]


@router.get("/{listing_id}")
async def read(listing_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ListingOut:
    return await service.to_out(db, await service.get_visible(db, user, listing_id))


@router.patch("/{listing_id}")
async def update(
    listing_id: uuid.UUID, body: ListingPatch, user: Provider, db: DbSession
) -> ListingOut:
    return await service.to_out(db, await service.update(db, user, listing_id, body))


@router.delete("/{listing_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(listing_id: uuid.UUID, user: Provider, db: DbSession) -> None:
    await service.delete(db, user, listing_id)


@router.post("/{listing_id}/submit")
async def submit(listing_id: uuid.UUID, user: Provider, db: DbSession) -> ListingOut:
    return await service.to_out(db, await service.submit(db, user, listing_id))


@router.post("/{listing_id}/withdraw")
async def withdraw(listing_id: uuid.UUID, user: Provider, db: DbSession) -> ListingOut:
    return await service.to_out(db, await service.withdraw(db, user, listing_id))


@router.post("/{listing_id}/pause")
async def pause(listing_id: uuid.UUID, user: Provider, db: DbSession) -> ListingOut:
    return await service.to_out(db, await service.set_paused(db, user, listing_id, True))


@router.post("/{listing_id}/resume")
async def resume(listing_id: uuid.UUID, user: Provider, db: DbSession) -> ListingOut:
    return await service.to_out(db, await service.set_paused(db, user, listing_id, False))


@router.post("/{listing_id}/close")
async def close(listing_id: uuid.UUID, user: Provider, db: DbSession) -> ListingOut:
    return await service.to_out(db, await service.close(db, user, listing_id))


@public_router.get("/{listing_id}")
async def public_read(listing_id: uuid.UUID, db: DbSession, request: Request) -> PublicListingOut:
    listing, owner = await service.get_public(db, listing_id)
    prop = listing.property
    storage = request.app.state.storage
    images = await media.visible_images(db, prop.id)
    return PublicListingOut(
        id=listing.id,
        title=listing.title,
        description=listing.description,
        transaction_type=listing.transaction_type,
        price=listing.price,
        currency=listing.currency,
        payment_frequency=listing.payment_frequency,
        published_at=listing.published_at,
        category=prop.category,
        location=LocationData.model_validate(prop.location),
        latitude=None if prop.latitude is None else round(prop.latitude, 3),
        longitude=None if prop.longitude is None else round(prop.longitude, 3),
        bedrooms=prop.bedrooms,
        bathrooms=prop.bathrooms,
        toilets=prop.toilets,
        parking_spaces=prop.parking_spaces,
        furnishing=prop.furnishing,
        condition=prop.condition,
        amenities=prop.amenities,
        images=[media.to_out(storage, image) for image in images],
        provider=PublicProvider(
            name=listing.provider.business_name or owner.display_name,
            type=owner.role,
            identity_verified=True,  # get_public only returns verified providers
            business_verified=listing.provider.business_status == VerificationStatus.VERIFIED,
        ),
        listing_authority_verified=listing.authority_status == VerificationStatus.VERIFIED,
    )
