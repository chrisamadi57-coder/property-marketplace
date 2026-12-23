"""Made-up listings for trying the terminal chat. The caller rolls them back."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.agents.models import Agent, VerificationStatus
from app.modules.listings.models import Listing
from app.modules.locations import service as locations
from app.modules.locations.schemas import LocationData
from app.modules.properties.models import Property
from app.modules.users.models import Role, User

# state, lga, city, latitude, longitude, category, bedrooms, type, price, frequency
SAMPLES = [
    ("Lagos", "Eti-Osa", "Lekki", 6.448, 3.472, "apartment", 2, "rent", 2_500_000, "annual"),
    ("Lagos", "Eti-Osa", "Lekki", 6.441, 3.485, "duplex", 4, "rent", 5_500_000, "annual"),
    ("Lagos", "Ikeja", "Ikeja", 6.601, 3.351, "apartment", 1, "rent", 65_000, "monthly"),
    ("Lagos", "Surulere", "Surulere", 6.500, 3.354, "apartment", 3, "rent", 1_800_000, "annual"),
    ("FCT", "AMAC", "Abuja", 9.078, 7.470, "apartment", 3, "rent", 4_000_000, "annual"),
    ("Lagos", "Eti-Osa", "Lekki", 6.452, 3.478, "duplex", 4, "sale", 85_000_000, "one_off"),
    ("Lagos", "Ikeja", "Ikeja", 6.598, 3.342, "office", None, "lease", 3_000_000, "annual"),
]


async def add_samples(session: AsyncSession) -> None:
    owner = User(
        whatsapp_user_id=f"ZZ.demo{uuid.uuid4().hex}", display_name="Sample", role=Role.OWNER
    )
    session.add(owner)
    await session.flush()
    agent = Agent(user_id=owner.id, identity_status=VerificationStatus.VERIFIED)
    session.add(agent)
    await session.flush()
    now = datetime.now(UTC)
    for state, lga, city, latitude, longitude, category, beds, kind, price, frequency in SAMPLES:
        place = await locations.get_or_create(
            session, LocationData(state=state, lga=lga, city=city)
        )
        home = Property(
            created_by=owner.id,
            location_id=place.id,
            category=category,
            latitude=latitude,
            longitude=longitude,
            bedrooms=beds,
        )
        session.add(home)
        await session.flush()
        size = f"{beds} bedroom " if beds else ""
        session.add(
            Listing(
                property_id=home.id,
                provider_id=agent.id,
                title=f"SAMPLE: {size}{category} in {city}",
                description="A made-up listing for trying the chat.",
                transaction_type=kind,
                price=Decimal(price),
                currency="NGN",
                payment_frequency=frequency,
                status="approved",
                published_at=now,
                expires_at=now + timedelta(days=1),
            )
        )
    await session.flush()
