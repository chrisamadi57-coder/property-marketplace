import io
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from PIL import Image
from sqlalchemy import select, update

from app.modules.agents.models import Agent
from app.modules.listings.models import Listing
from app.modules.users.models import User
from tests.integration.conftest import Api

PROPERTY: dict[str, Any] = {
    "category": "apartment",
    "location": {"state": "Lagos", "lga": "Eti-Osa", "city": "Lekki", "neighbourhood": "Phase 1"},
    "street_address": "12 Secret Close",
    "latitude": 6.447812,
    "longitude": 3.472345,
    "bedrooms": 2,
    "bathrooms": 2,
    "amenities": ["Borehole", "24h power"],
}
LISTING: dict[str, Any] = {
    "title": "Two bedroom flat in Lekki",
    "description": "A bright two bedroom apartment close to the main road.",
    "transaction_type": "rent",
    "price": "3500000.00",
    "payment_frequency": "annual",
}


async def verify_identity(api: Api, email: str, status: str = "verified") -> None:
    """Stands in for the Section 4 review workflow."""
    async with api.db() as db:
        user_id = select(User.id).where(User.email == email).scalar_subquery()
        await db.execute(
            update(Agent).where(Agent.user_id == user_id).values(identity_status=status)
        )
        await db.commit()


async def approve(api: Api, listing_id: str, expires_in: timedelta = timedelta(days=30)) -> None:
    """Stands in for Section 4 moderation."""
    now = datetime.now(UTC)
    async with api.db() as db:
        await db.execute(
            update(Listing)
            .where(Listing.id == uuid.UUID(listing_id))
            .values(status="approved", published_at=now, expires_at=now + expires_in)
        )
        await db.commit()


async def provider(api: Api, email: str = "owner@example.com") -> httpx.AsyncClient:
    client = await api.user(email, "owner")
    await verify_identity(api, email)
    return client


async def new_property(client: httpx.AsyncClient, **changes: Any) -> str:
    response = await client.post("/api/v1/properties", json=PROPERTY | changes)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def new_listing(client: httpx.AsyncClient, property_id: str, **changes: Any) -> str:
    body = LISTING | {"property_id": property_id} | changes
    response = await client.post("/api/v1/listings", json=body)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def picture(fmt: str = "JPEG", size: tuple[int, int] = (64, 48), **save: Any) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (20, 120, 60)).save(out, fmt, **save)
    return out.getvalue()


async def upload(
    client: httpx.AsyncClient, property_id: str, data: bytes, name: str = "photo.jpg"
) -> httpx.Response:
    return await client.post(
        f"/api/v1/properties/{property_id}/images", files={"file": (name, data)}
    )
