"""Search criteria and results. Saved searches and WhatsApp reuse these in later sections."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.listings.schemas import TransactionType
from app.modules.locations.schemas import LocationData
from app.modules.properties.schemas import Category, Condition, Furnishing

DEFAULT_RADIUS_KM = 5.0
DEFAULT_CURRENCY = "NGN"

Place = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
Amount = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2, allow_inf_nan=False)]
Minimum = Annotated[int, Field(ge=0, le=100)]
Sort = Literal["newest", "price_asc", "price_desc", "distance"]


class SearchCriteria(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_type: TransactionType | None = None
    category: list[Category] = Field(default_factory=list, max_length=8)
    state: Place | None = None
    lga: Place | None = None
    city: Place | None = None
    neighbourhood: Place | None = None

    # Rent is compared per year: monthly x 12, quarterly x 4, biannual x 2.
    min_price: Amount | None = None
    max_price: Amount | None = None
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None

    min_bedrooms: Minimum | None = None
    min_bathrooms: Minimum | None = None
    min_parking: Minimum | None = None
    furnishing: Furnishing | None = None
    condition: Condition | None = None
    amenity: list[Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_]{1,39}$")]] = Field(
        default_factory=list, max_length=10
    )
    authority_verified: bool = False

    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)] | None = None
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] | None = None
    radius_km: Annotated[float, Field(ge=0.5, le=50, allow_inf_nan=False)] | None = None

    sort: Sort = "newest"
    page: int = Field(default=1, ge=1, le=500)
    page_size: int = Field(default=20, ge=1, le=50)

    @property
    def uses_price(self) -> bool:
        return (
            self.min_price is not None
            or self.max_price is not None
            or self.sort in ("price_asc", "price_desc")
        )

    @model_validator(mode="after")
    def _consistent(self) -> "SearchCriteria":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be given together")
        if self.latitude is None and (self.radius_km is not None or self.sort == "distance"):
            raise ValueError("distance needs latitude and longitude")
        # A sale price and a yearly rent are not comparable.
        if self.uses_price and self.transaction_type is None:
            raise ValueError("choose a transaction_type to filter or sort by price")
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price > self.max_price
        ):
            raise ValueError("min_price cannot exceed max_price")
        return self


class SearchResult(BaseModel):
    id: uuid.UUID
    title: str
    transaction_type: str
    price: Decimal
    currency: str
    payment_frequency: str
    annual_price: Decimal
    category: str
    location: LocationData
    bedrooms: int | None
    bathrooms: int | None
    cover_url: str | None
    published_at: datetime | None
    listing_authority_verified: bool
    # Approximate: measured to the rounded public position. Only for searches by coordinates.
    distance_km: float | None


class SearchPage(BaseModel):
    items: list[SearchResult]
    total: int
    page: int
    page_size: int
    pages: int
