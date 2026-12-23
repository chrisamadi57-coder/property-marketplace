import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, model_validator

from app.modules.users.schemas import UserOut

PASSWORD_MIN, PASSWORD_MAX = 12, 128


class RegisterRequest(BaseModel):
    # extra="forbid" stops callers from smuggling in status or a phone number.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    email: EmailStr = Field(max_length=254)
    password: SecretStr = Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)
    display_name: str = Field(min_length=2, max_length=100, pattern=r"^\S.*\S$")
    role: Literal["seeker", "owner", "agent"]  # administrators are created from the CLI only
    business_name: str | None = Field(default=None, min_length=2, max_length=150)

    @model_validator(mode="after")
    def _business_name_only_for_providers(self) -> "RegisterRequest":
        if self.business_name is not None and self.role == "seeker":
            raise ValueError("business_name is only for owners and agents")
        return self


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=PASSWORD_MAX)


class AuthResponse(BaseModel):
    user: UserOut
    csrf_token: str


class SessionOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool
