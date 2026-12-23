from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

Name = Annotated[str, StringConstraints(min_length=2, max_length=80, pattern=r"^[^|]+$")]


class LocationData(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    state: Annotated[str, StringConstraints(min_length=2, max_length=60, pattern=r"^[^|]+$")]
    lga: Name
    city: Name
    neighbourhood: (
        Annotated[str, StringConstraints(min_length=2, max_length=100, pattern=r"^[^|]+$")] | None
    ) = None

    @field_validator("state", "lga", "city", "neighbourhood", mode="before")
    @classmethod
    def _collapse_whitespace(cls, value: object) -> object:
        return " ".join(value.split()) if isinstance(value, str) else value
