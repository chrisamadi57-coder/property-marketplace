import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.locations.schemas import LocationData
from app.modules.media.schemas import ImageOut

TransactionType = Literal["rent", "sale", "lease"]
Frequency = Literal["one_off", "monthly", "quarterly", "biannual", "annual"]
Price = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2, allow_inf_nan=False)]


class ListingData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: Annotated[str, StringConstraints(min_length=5, max_length=120)]
    description: Annotated[str, StringConstraints(min_length=20, max_length=5000)]
    transaction_type: TransactionType
    price: Price
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "NGN"
    payment_frequency: Frequency

    @model_validator(mode="after")
    def _frequency_fits(self) -> "ListingData":
        if self.transaction_type == "sale" and self.payment_frequency != "one_off":
            raise ValueError("a sale price is paid one_off")
        if self.transaction_type == "rent" and self.payment_frequency == "one_off":
            raise ValueError("rent needs a payment period")
        return self


class ListingCreate(ListingData):
    property_id: uuid.UUID


class ListingPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    description: str | None = None
    transaction_type: str | None = None
    price: Decimal | None = None
    currency: str | None = None
    payment_frequency: str | None = None


class ListingOut(BaseModel):
    """The provider's (and administrator's) view."""

    id: uuid.UUID
    property_id: uuid.UUID
    provider_id: uuid.UUID
    authority_status: str
    title: str
    description: str
    transaction_type: str
    price: Decimal
    currency: str
    payment_frequency: str
    status: str
    paused: bool
    is_public: bool
    rejection_reason: str | None
    version: int
    published_at: datetime | None
    expires_at: datetime | None
    created_at: datetime
    updated_at: datetime


class PublicProvider(BaseModel):
    name: str
    type: str
    identity_verified: bool
    business_verified: bool


class PublicListingOut(BaseModel):
    """What anyone may see: no street address, coordinates rounded to about 100 m."""

    id: uuid.UUID
    title: str
    description: str
    transaction_type: str
    price: Decimal
    currency: str
    payment_frequency: str
    published_at: datetime | None
    category: str
    location: LocationData
    latitude: float | None
    longitude: float | None
    bedrooms: int | None
    bathrooms: int | None
    toilets: int | None
    parking_spaces: int | None
    furnishing: str | None
    condition: str | None
    amenities: list[str]
    images: list[ImageOut]
    provider: PublicProvider
    # The provider's right to offer this property was checked.
    listing_authority_verified: bool
    # A verified provider does not mean anyone inspected this property.
    property_inspected: bool = False
