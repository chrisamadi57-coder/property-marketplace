"""Environment-based application settings. No secret has a default value."""

from functools import lru_cache
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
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
    # Comma-separated Host values accepted by the API ("*" allows any). Production sets the
    # public domain; loopback and the internal service names are always allowed.
    trusted_hosts: str = "*"
    # Error reporting. Empty DSN (the default) disables Sentry entirely.
    sentry_dsn: SecretStr | None = None
    sentry_release: str | None = None
    sentry_traces_sample_rate: float = Field(default=0.0, ge=0, le=1)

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

    # WhatsApp. The webhook needs the secret and verify token; replying also needs the other two.
    whatsapp_access_token: SecretStr | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_business_account_id: str | None = None
    whatsapp_app_secret: SecretStr | None = None
    whatsapp_verify_token: SecretStr | None = None
    whatsapp_api_base: AnyHttpUrl = AnyHttpUrl("https://graph.facebook.com")
    whatsapp_api_version: str = Field(default="v27.0", pattern=r"^v[0-9]{1,3}\.[0-9]$")
    whatsapp_worker_enabled: bool = True
    whatsapp_rate_limit_per_sender: int = Field(default=30, ge=1)  # per minute
    # An approved template with one body variable (the number of new matches). Without it,
    # alerts only reach people who wrote in the last 24 hours.
    whatsapp_alert_template: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,512}$")
    whatsapp_alert_template_language: str = Field(default="en", pattern=r"^[a-z]{2}(_[A-Z]{2})?$")
    alert_interval_seconds: int = Field(default=60, ge=10, le=3600)
    storage_endpoint: str | None = None
    storage_access_key: SecretStr | None = None
    storage_secret_key: SecretStr | None = None
    storage_bucket: str | None = None
    # Address clients use in presigned URLs, when it differs from the one the API uses.
    storage_public_endpoint: str | None = None
    # Identity documents are kept apart from photographs. Default: "<STORAGE_BUCKET>-documents".
    storage_documents_bucket: str | None = None
    storage_region: str = "auto"
    storage_url_ttl_seconds: int = Field(default=3600, ge=60, le=604800)

    max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    max_image_pixels: int = Field(default=40_000_000, ge=10_000)
    max_images_per_property: int = Field(default=20, ge=1, le=100)
    upload_rate_limit_per_user: int = Field(default=100, ge=1)
    max_documents_per_agent: int = Field(default=30, ge=1, le=200)
    report_rate_limit_per_user: int = Field(default=20, ge=1)
    search_rate_limit_per_ip: int = Field(default=300, ge=1)  # per minute
    max_saved_searches_per_user: int = Field(default=10, ge=1, le=10)  # a chat list holds 10
    matching_worker_enabled: bool = True
    listing_lifetime_days: int = Field(default=90, ge=1, le=730)

    @model_validator(mode="after")
    def _production_only_over_https(self) -> "Settings":
        if self.app_env != "production":
            return self
        if self.whatsapp_api_base.scheme != "https":
            raise ValueError("WHATSAPP_API_BASE must use https in production")
        if self.app_url.scheme != "https":
            raise ValueError("APP_URL must use https in production")
        if self.storage_endpoint and not self.storage_endpoint.startswith("https://"):
            raise ValueError("STORAGE_ENDPOINT must use https in production")
        if self.log_level == "DEBUG":
            raise ValueError("LOG_LEVEL must not be DEBUG in production")
        return self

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
