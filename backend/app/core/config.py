"""Environment-based application settings. No secret has a default value."""

from functools import lru_cache
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_url: AnyHttpUrl = AnyHttpUrl("http://localhost:3000")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    database_url: SecretStr
    redis_url: SecretStr
    health_check_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    session_lifetime_hours: int = Field(default=12, ge=1, le=720)
    session_idle_minutes: int = Field(default=60, ge=5, le=1440)
    login_rate_limit_per_account: int = Field(default=10, ge=1)
    login_rate_limit_per_ip: int = Field(default=50, ge=1)
    login_rate_window_seconds: int = Field(default=900, ge=1)
    register_rate_limit_per_ip: int = Field(default=10, ge=1)
    register_rate_window_seconds: int = Field(default=3600, ge=1)
    redis_key_prefix: str = "pm"

    # Declared now so deployments can provide them; unused until Sections 3 and 6.
    whatsapp_access_token: SecretStr | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_business_account_id: str | None = None
    whatsapp_app_secret: SecretStr | None = None
    whatsapp_verify_token: SecretStr | None = None
    storage_endpoint: str | None = None
    storage_access_key: SecretStr | None = None
    storage_secret_key: SecretStr | None = None
    storage_bucket: str | None = None

    @field_validator("database_url")
    @classmethod
    def _require_psycopg(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must start with postgresql+psycopg://")
        return value

    @field_validator("redis_url")
    @classmethod
    def _require_redis_scheme(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(("redis://", "rediss://")):
            raise ValueError("REDIS_URL must start with redis:// or rediss://")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
