import re
import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.modules.locations.schemas import LocationData
from app.modules.media.schemas import ImageOut

Category = Literal[
    "apartment",
    "duplex",
    "detached_house",
    "terraced_house",
    "land",
    "warehouse",
    "office",
    "commercial",
]
Furnishing = Literal["unfurnished", "semi_furnished", "furnished"]
Condition = Literal["new", "renovated", "good", "needs_renovation", "under_construction"]
Count = Annotated[int, Field(ge=0, le=100)]
_AMENITY = re.compile(r"^[a-z0-9][a-z0-9_]{1,39}$")


class PropertyData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    category: Category
    location: LocationData
    street_address: Annotated[str, StringConstraints(min_length=3, max_length=200)] | None = None
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)] | None = None
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] | None = None
    bedrooms: Count | None = None
    bathrooms: Count | None = None
    toilets: Count | None = None
    parking_spaces: Count | None = None
    furnishing: Furnishing | None = None
    condition: Condition | None = None
    amenities: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("amenities")
    @classmethod
    def _slugs(cls, values: list[str]) -> list[str]:
        slugs = [re.sub(r"[\s-]+", "_", v.strip().lower()) for v in values]
        if any(not _AMENITY.match(s) for s in slugs):
            raise ValueError("amenities are short words such as 'borehole' or '24h power'")
        return sorted(set(slugs))

    @model_validator(mode="after")
    def _consistent(self) -> "PropertyData":
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be given together")
        if self.category == "land" and any(
            v is not None for v in (self.bedrooms, self.bathrooms, self.toilets, self.furnishing)
        ):
            raise ValueError("land cannot have rooms or furnishing")
        return self


class PropertyPatch(BaseModel):
    """Only the fields sent are changed; the merged result is validated as PropertyData."""

    model_config = ConfigDict(extra="forbid")

    category: str | None = None
    location: dict[str, object] | None = None
    street_address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    bedrooms: int | None = None
    bathrooms: int | None = None
    toilets: int | None = None
    parking_spaces: int | None = None
    furnishing: str | None = None
    condition: str | None = None
    amenities: list[str] | None = None


class PropertyOut(PropertyData):
    model_config = ConfigDict(extra="ignore")

    id: uuid.UUID
    images: list[ImageOut]
    created_at: datetime
    updated_at: datetime
