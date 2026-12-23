import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from starlette.datastructures import UploadFile

from app.core.config import Settings
from app.core.errors import Invalid, TooLarge
from app.modules.authentication import rate_limit
from app.modules.authentication.dependencies import CurrentUser, DbSession, require_roles
from app.modules.media import service as media
from app.modules.media.schemas import ImageOut
from app.modules.media.storage import ObjectStorage
from app.modules.properties import service
from app.modules.properties.schemas import PropertyData, PropertyOut, PropertyPatch
from app.modules.users.models import PROVIDER_ROLES, User

router = APIRouter(prefix="/api/v1/properties", tags=["properties"])
Provider = Annotated[User, Depends(require_roles(*PROVIDER_ROLES))]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]


def _storage(request: Request) -> ObjectStorage | None:
    storage: ObjectStorage | None = request.app.state.storage
    return storage


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(
    body: PropertyData, user: Provider, db: DbSession, request: Request
) -> PropertyOut:
    prop = await service.create(db, user, body)
    return await service.to_out(db, _storage(request), prop)


@router.get("")
async def mine(
    user: Provider, db: DbSession, request: Request, limit: Limit = 20, offset: Offset = 0
) -> list[PropertyOut]:
    rows = await service.list_own(db, user, limit, offset)
    return [await service.to_out(db, _storage(request), p) for p in rows]


@router.get("/{property_id}")
async def read(
    property_id: uuid.UUID, user: CurrentUser, db: DbSession, request: Request
) -> PropertyOut:
    prop = await service.get_owned(db, user, property_id, admin_read=True)
    return await service.to_out(db, _storage(request), prop)


@router.patch("/{property_id}")
async def update(
    property_id: uuid.UUID, body: PropertyPatch, user: Provider, db: DbSession, request: Request
) -> PropertyOut:
    prop = await service.update(db, user, property_id, body)
    return await service.to_out(db, _storage(request), prop)


@router.delete("/{property_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(property_id: uuid.UUID, user: Provider, db: DbSession, request: Request) -> None:
    await service.delete(db, _storage(request), user, property_id)


_UPLOAD_DOC = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


@router.post(
    "/{property_id}/images", status_code=status.HTTP_201_CREATED, openapi_extra=_UPLOAD_DOC
)
async def upload_image(
    property_id: uuid.UUID, user: Provider, db: DbSession, request: Request
) -> ImageOut:
    # The form is read here, not as a parameter, so nothing is parsed before authorisation.
    settings: Settings = request.app.state.settings
    await service.get_owned(db, user, property_id)
    storage = media.require_storage(_storage(request))
    await rate_limit.hit(
        request.app.state.redis,
        prefix=settings.redis_key_prefix,
        scope="upload",
        subject=str(user.id),
        limit=settings.upload_rate_limit_per_user,
        window=3600,
    )
    async with request.form(max_files=1, max_fields=0) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise Invalid("Send one file in the 'file' field")
        if file.size is None or file.size > settings.max_upload_bytes:
            raise TooLarge("The file is too large")
        data = await file.read()
        filename = file.filename or ""
    await db.commit()  # do not hold a transaction open while decoding
    processed = await media.process_upload(data, filename, settings.max_image_pixels)
    return await service.add_image(
        db, storage, user, property_id, processed, settings.max_images_per_property
    )


@router.put("/{property_id}/images/order", status_code=status.HTTP_204_NO_CONTENT)
async def order_images(
    property_id: uuid.UUID, body: list[uuid.UUID], user: Provider, db: DbSession
) -> None:
    await service.reorder_images(db, user, property_id, body)


@router.delete("/{property_id}/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_image(
    property_id: uuid.UUID,
    image_id: uuid.UUID,
    user: Provider,
    db: DbSession,
    request: Request,
) -> None:
    await service.delete_image(db, _storage(request), user, property_id, image_id)
