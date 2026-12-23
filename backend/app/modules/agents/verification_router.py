import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from starlette.datastructures import UploadFile

from app.core.config import Settings
from app.core.errors import Invalid, TooLarge
from app.core.http import UPLOAD_OPENAPI
from app.modules.agents import documents
from app.modules.agents.documents_schemas import DocumentOut, StatusOut
from app.modules.agents.verification import Kind
from app.modules.authentication import rate_limit
from app.modules.authentication.dependencies import CurrentUser, DbSession, require_roles
from app.modules.media import service as media
from app.modules.media.storage import ObjectStorage
from app.modules.users.models import PROVIDER_ROLES, User

router = APIRouter(prefix="/api/v1/verification", tags=["verification"])
Provider = Annotated[User, Depends(require_roles(*PROVIDER_ROLES))]


def _storage(request: Request) -> ObjectStorage | None:
    storage: ObjectStorage | None = request.app.state.document_storage
    return storage


@router.post("/documents", status_code=status.HTTP_201_CREATED, openapi_extra=UPLOAD_OPENAPI)
async def upload(
    kind: Kind,
    user: Provider,
    db: DbSession,
    request: Request,
    listing_id: uuid.UUID | None = None,
) -> DocumentOut:
    settings: Settings = request.app.state.settings
    # Refuse other people's listings before reading the body.
    await documents.own_subject(db, user, kind, listing_id)
    await db.commit()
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
    checked = await documents.check_file(data, filename, settings.max_image_pixels)
    document = await documents.upload(
        db, storage, user, kind, listing_id, checked, settings.max_documents_per_agent
    )
    return DocumentOut.model_validate(document)


@router.get("/documents")
async def mine(user: Provider, db: DbSession) -> list[DocumentOut]:
    agent = await documents.own_agent(db, user)
    return [DocumentOut.model_validate(d) for d in await documents.list_for(db, agent.id)]


@router.get("/documents/{document_id}/content", response_class=Response)
async def content(
    document_id: uuid.UUID, user: CurrentUser, db: DbSession, request: Request
) -> Response:
    storage = media.require_storage(_storage(request))
    document, data = await documents.content(db, storage, user, document_id)
    extension = document.storage_key.rsplit(".", 1)[-1]
    return Response(
        data,
        media_type=document.mime,
        headers={
            # Always downloaded, never rendered in the site's own origin.
            "Content-Disposition": f'attachment; filename="{document.id}.{extension}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "no-store",
        },
    )


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(document_id: uuid.UUID, user: Provider, db: DbSession, request: Request) -> None:
    await documents.delete(db, _storage(request), user, document_id)


@router.post("/{kind}/submit")
async def submit(
    kind: Kind, user: Provider, db: DbSession, listing_id: uuid.UUID | None = None
) -> StatusOut:
    return StatusOut(kind=kind, status=await documents.submit(db, user, kind, listing_id))


@router.post("/{kind}/withdraw")
async def withdraw(
    kind: Kind, user: Provider, db: DbSession, listing_id: uuid.UUID | None = None
) -> StatusOut:
    return StatusOut(kind=kind, status=await documents.withdraw(db, user, kind, listing_id))
